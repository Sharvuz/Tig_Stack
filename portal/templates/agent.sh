#!/usr/bin/env bash
set -euo pipefail
if [[ $EUID -ne 0 ]]; then
    echo 'Run with sudo: sudo bash install-telegraf.sh' >&2
    exit 1
fi
umask 022
export DEBIAN_FRONTEND=noninteractive
if ! command -v telegraf || ! command -v curl || ! command -v python3; then
    apt-get update
    apt-get install -y ca-certificates curl gnupg python3
fi
if ! command -v telegraf >/dev/null; then
    key_dir=$(mktemp -d)
    trap 'rm -f -- "$key_dir/key" "$key_dir/key.gpg"; rmdir -- "$key_dir"' EXIT
    curl -fsSL --max-time 60 https://repos.influxdata.com/influxdata-archive.key -o "$key_dir/key"
    gpg --batch --show-keys --with-colons "$key_dir/key" |
        awk -F: '$1=="fpr" && $10=="24C975CBA61A024EE1B631787C3D57159FC2F927" {ok=1} END{exit !ok}'
    gpg --batch --dearmor -o "$key_dir/key.gpg" "$key_dir/key"
    install -D -m 0644 "$key_dir/key.gpg" /etc/apt/keyrings/influxdata-archive.gpg
    printf '%s\n' 'deb [signed-by=/etc/apt/keyrings/influxdata-archive.gpg] https://repos.influxdata.com/debian stable main' > /etc/apt/sources.list.d/influxdata.list
    apt-get update
    apt-get install -y telegraf
fi

umask 077
install -d -m 0700 /var/lib/tig-telegraf
cat > /var/lib/tig-telegraf/update <<'UPDATER'
#!/usr/bin/env bash
set -euo pipefail
umask 077
version_url='{{ version_url }}'
config_url='{{ config_url }}'
state=/var/lib/tig-telegraf/version
config=/etc/telegraf/telegraf.conf
version() {
    curl -fsS --max-time 15 "$version_url" |
        python3 -c 'import json,sys; v=json.load(sys.stdin)["version"]; assert type(v) is int and v > 0; print(v)'
}
current=$(version)
if [[ -s $state && -s $config && $(cat "$state") == "$current" && $(stat -c %Y "$config") -ge $(stat -c %Y "$0") ]]; then
    exit 0
fi
new=$(mktemp /etc/telegraf/.tig-config.XXXXXX)
previous=$(mktemp /etc/telegraf/.tig-previous.XXXXXX)
trap 'rm -f -- "$new" "$previous" "$state.next"' EXIT
curl -fsS --max-time 30 "$config_url" -o "$new"
[[ $(version) == "$current" ]] || exit 1
chown root:telegraf "$new"
chmod 0640 "$new"
if [[ -e $config ]]; then cp -p -- "$config" "$previous"; fi
mv -f -- "$new" "$config"
if ! systemctl restart telegraf; then
    if [[ -s $previous ]]; then
        mv -f -- "$previous" "$config"
        systemctl restart telegraf || true
    fi
    exit 1
fi
printf '%s\n' "$current" > "$state.next"
mv -f -- "$state.next" "$state"
UPDATER
chmod 0700 /var/lib/tig-telegraf/update
umask 022
cat > /etc/systemd/system/tig-telegraf-update.service <<'UNIT'
[Unit]
Description=Refresh TIG Telegraf configuration
Wants=network-online.target
After=network-online.target

[Service]
Type=oneshot
ExecStart=/var/lib/tig-telegraf/update
UNIT
cat > /etc/systemd/system/tig-telegraf-update.timer <<'UNIT'
[Unit]
Description=Check TIG Telegraf configuration version

[Timer]
OnBootSec=5s
AccuracySec=200ms
OnUnitActiveSec=5s
Unit=tig-telegraf-update.service

[Install]
WantedBy=timers.target
UNIT
systemctl daemon-reload
systemctl start tig-telegraf-update.service
systemctl enable telegraf.service
systemctl enable tig-telegraf-update.timer
systemctl restart tig-telegraf-update.timer
