// Never interpolate a label, ESXi address or password into a shell command.
function connectorCommand(platform, origin, {code, sha256, wheel}) {
 if (!/^https:\/\/(?:[a-z0-9.-]+|\[[0-9a-f:]+\])(?::\d+)?$/i.test(origin) ||
     !/^[A-Za-z0-9_-]{32}$/.test(code) || !/^[0-9a-f]{64}$/.test(sha256) ||
     !/^tig_esxi-\d+\.\d+\.\d+-py3-none-any\.whl$/.test(wheel))
   throw Error('Không tạo được lệnh. Hãy kiểm tra địa chỉ HTTPS và tải lại trang.');
 const pkg = origin + '/api/connector/' + wheel + '#sha256=' + sha256;
 const pip = "-I -m pip install --disable-pip-version-check --force-reinstall '" + pkg + "'";
 if (platform === 'bash') return [
   '(umask 077; d="$HOME/.tig-connector/venv";',
   'python3 -I -m venv "$d" && "$d/bin/python" ' + pip + ' &&',
   "TIG_PORTAL_ORIGIN='" + origin + "' TIG_PAIR_CODE='" + code + "'",
   '"$d/bin/python" -I -m tig_esxi.connector)'
 ].join(' ');
 return [
   '& { $d="$HOME\\.tig-connector\\venv";',
   'py -3 -I -m venv $d; if($LASTEXITCODE -ne 0){return};',
   '$p="$d\\Scripts\\python.exe"; & $p ' + pip + '; if($LASTEXITCODE -ne 0){return};',
   "try { $env:TIG_PORTAL_ORIGIN='" + origin + "'; $env:TIG_PAIR_CODE='" + code + "';",
   '& $p -I -m tig_esxi.connector } finally { $env:TIG_PAIR_CODE=$null; $env:TIG_PORTAL_ORIGIN=$null } }'
 ].join(' ');
}
