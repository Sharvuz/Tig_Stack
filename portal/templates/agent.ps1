#Requires -RunAsAdministrator
$ErrorActionPreference = 'Stop'
$root = Join-Path $env:ProgramFiles 'InfluxData\telegraf'
New-Item -ItemType Directory -Path $root -Force | Out-Null
$exe = Join-Path $root 'telegraf.exe'
$cfg = Join-Path $root 'telegraf.conf'
$service = Get-CimInstance Win32_Service -Filter "Name='telegraf'"
if ($service -and (-not $service.PathName.Contains($cfg))) {
    throw 'Existing Telegraf uses a different config path.'
}
if (-not (Test-Path $exe)) {
    $archive = Join-Path $root 'telegraf.zip'
    Invoke-WebRequest -UseBasicParsing -Uri 'https://dl.influxdata.com/telegraf/releases/telegraf-1.41.0_windows_amd64.zip' -OutFile $archive
    if ((Get-FileHash $archive).Hash -ne '600528319D754731998E665FFA2BA51D4E17A82E2F4824C3686DEE3533CA0C32') {
        throw 'Telegraf archive checksum mismatch'
    }
    $stage = Join-Path $root 'distribution'
    Expand-Archive $archive $stage -Force
    $binary = Get-ChildItem $stage -Recurse -Filter telegraf.exe | Select-Object -First 1
    Copy-Item -LiteralPath $binary.FullName -Destination $exe
}
$private = Join-Path $root 'TIG'
New-Item -ItemType Directory -Force $private | Out-Null
& icacls.exe $private /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Cannot protect agent settings' }
$name = 'TIG Portal Sync'
if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) {
    Stop-ScheduledTask -TaskName $name
    Start-Sleep -Seconds 1
}
if (Test-Path $cfg) {
    Copy-Item $cfg (Join-Path $private ('previous-'+(Get-Date -Format yyyyMMddHHmmss)+'.conf'))
}
$script = Join-Path $private 'sync.ps1'
@'
param([switch]$Once)
$ErrorActionPreference = 'Stop'
$versionUrl = '{{ version_url }}'
$configUrl = '{{ config_url }}'
$root = Split-Path $PSScriptRoot
$cfg = Join-Path $root 'telegraf.conf'
$next = Join-Path $PSScriptRoot 'next.conf'
$backup = Join-Path $PSScriptRoot 'rollback.conf'
$state = Join-Path $PSScriptRoot 'version'
function Update-TigAgent {
    $version = (Invoke-RestMethod -Uri $versionUrl -TimeoutSec 6).version
    if (!$version) { throw 'Invalid version' }
    if (!$Once -and (Test-Path $cfg) -and (Test-Path $state) -and
        ((Get-Content -Raw $state).Trim() -eq "$version")) { return }
    Invoke-WebRequest -UseBasicParsing -Uri $configUrl -OutFile $next -TimeoutSec 10
    if ((Invoke-RestMethod -Uri $versionUrl -TimeoutSec 6).version -ne $version) { throw 'Retrying new revision' }
    $body = Get-Content $next -Raw
    if ($body -notmatch '\[\[inputs.system\]\]' -or $body -match '(?m)^\s*\[(?!global_tags\]|agent\]|\[inputs\.(cpu|mem|disk|net|system)\]\]|\[outputs\.influxdb\]\])') {
        throw 'Unexpected configuration'
    }
    $exists = Test-Path $cfg
    if ($exists) { [IO.File]::Replace($next,$cfg,$backup) }
    else { [IO.File]::Move($next,$cfg) }
    try {
        if (!(Get-Service telegraf -ErrorAction SilentlyContinue)) {
            & (Join-Path $root 'telegraf.exe') --config $cfg service install
            if ($LASTEXITCODE -ne 0) { throw 'Service install failed' }
        }
        Restart-Service telegraf
        Start-Sleep -Milliseconds 500
        if ((Get-Service telegraf).Status -ne 'Running') { throw 'Restart failed' }
        Set-Content -Path $state -Value $version -Encoding ASCII
    } catch {
        if ($exists) {
            Copy-Item $backup $cfg -Force
            Restart-Service telegraf
        }
        throw
    }
}
do {
    try { Update-TigAgent }
    catch {
        if ($Once) { throw }
        Set-Content (Join-Path $PSScriptRoot 'last-error.txt') "$(Get-Date -Format o) $($_.Exception.GetType().Name)"
    }
    if (!$Once) { Start-Sleep -Seconds 5 }
} while (!$Once)
'@ | Set-Content $script -Encoding UTF8
& $script -Once
$worker=Join-Path $private 'TigSync.exe'
$source=Join-Path $private 'TigSync.cs'
@'
using System;
using System.IO;
using System.Net;
using System.Text;
using System.Text.RegularExpressions;
using System.ServiceProcess;
using System.Threading;

class TigSync {
    static string root = AppDomain.CurrentDomain.BaseDirectory;
    static string cfg = Path.GetFullPath(Path.Combine(root, @"..\telegraf.conf"));
    static string state = Path.Combine(root, "version");
    static string[] urls;
    static string Download(string url) {
        var req = (HttpWebRequest)WebRequest.Create(url);
        req.Timeout = 8000;
        req.ReadWriteTimeout = 8000;
        req.AllowAutoRedirect = false;
        req.Proxy = null;
        using (var res = (HttpWebResponse)req.GetResponse())
        using (var reader = new StreamReader(res.GetResponseStream())) {
            if (res.StatusCode != HttpStatusCode.OK) throw new InvalidDataException();
            return reader.ReadToEnd();
        }
    }
    static string Version() {
        var value = Regex.Match(Download(urls[0]), "\"version\"\\s*:\\s*([0-9]+)").Groups[1].Value;
        if (value.Length == 0) throw new InvalidDataException();
        return value;
    }
    static void Restart() {
        using (var svc = new ServiceController("telegraf")) {
            var timeout = TimeSpan.FromSeconds(20);
            if (svc.Status != ServiceControllerStatus.Stopped) {
                svc.Stop();
                svc.WaitForStatus(ServiceControllerStatus.Stopped, timeout);
            }
            svc.Start();
            svc.WaitForStatus(ServiceControllerStatus.Running, timeout);
            Thread.Sleep(500);
            svc.Refresh();
            if (svc.Status != ServiceControllerStatus.Running) throw new IOException();
        }
    }
    static void Update() {
        string version = Version();
        if (File.Exists(cfg) && File.Exists(state) && File.ReadAllText(state).Trim() == version) return;
        string data = Download(urls[1]);
        if (!data.Contains("[[inputs.system]]") || Version() != version) throw new InvalidDataException();
        foreach (string line in data.Split('\n')) {
            string row = line.Trim();
            if (row.Length == 0) continue;
            if (!Regex.IsMatch(row, @"^(\[(agent|global_tags)\]|\[\[(inputs\.(cpu|disk|mem|net|system)|outputs\.influxdb)\]\]|(owner|device_type|interval|flush_interval|hostname|percpu|totalcpu|urls|database|skip_database_creation|content_encoding|username|password) = [^\r\n]+)$"))
                throw new InvalidDataException();
        }
        string next = Path.Combine(root,"next.conf");
        string backup = Path.Combine(root,"rollback.conf");
        File.WriteAllText(next, data, new UTF8Encoding(false));
        File.Replace(next, cfg, backup);
        try {
            Restart();
            File.WriteAllText(state,version);
        } catch {
            File.Copy(backup,cfg,true);
            Restart();
            throw;
        }
    }
    static void Main() {
        ServicePointManager.SecurityProtocol = SecurityProtocolType.Tls12;
        urls = File.ReadAllLines(Path.Combine(root,"urls.txt"));
        while (true) {
            try { Update(); }
            catch (Exception e) {
                File.WriteAllText(Path.Combine(root,"last-error.txt"), DateTime.UtcNow.ToString("o")+" "+e.GetType().Name);
            }
            Thread.Sleep(5000);
        }
    }
}
'@ | Set-Content $source -Encoding UTF8
@('{{ version_url }}','{{ config_url }}') | Set-Content (Join-Path $private 'urls.txt') -Encoding ASCII
$compiler=Join-Path $env:SystemRoot 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
& $compiler /nologo /target:exe "/out:$worker" /reference:System.ServiceProcess.dll $source
if ($LASTEXITCODE -ne 0) { throw 'Unable to compile sync agent' }
$action=New-ScheduledTaskAction -Execute $worker

$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 10 -RestartInterval (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName $name -Action $action -Settings $settings -Trigger (New-ScheduledTaskTrigger -AtStartup) -User SYSTEM -RunLevel Highest -Force | Out-Null
Start-ScheduledTask -TaskName $name

