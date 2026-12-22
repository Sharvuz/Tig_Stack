#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
mkdir -p tls .local-ca
if [[ ! -s .local-ca/ca.key ]]; then
  openssl req -x509 -newkey rsa:3072 -nodes -sha256 -days 1825 \
    -subj '/CN=TIG LAN CA' -addext 'basicConstraints=critical,CA:TRUE' \
    -addext 'keyUsage=critical,keyCertSign,cRLSign' \
    -keyout .local-ca/ca.key -out .local-ca/ca.crt 2>/dev/null
fi
if ! openssl x509 -in tls/portal.crt -checkend 604800 -noout 2>/dev/null; then
  openssl req -new -newkey rsa:2048 -nodes -subj '/CN=192.168.1.44' \
    -keyout tls/portal.key -out .local-ca/portal.csr 2>/dev/null
  openssl x509 -req -in .local-ca/portal.csr -CA .local-ca/ca.crt -CAkey .local-ca/ca.key \
    -CAcreateserial -out tls/portal.crt -days 365 -sha256 \
    -extfile <(printf '%s\n' 'subjectAltName=IP:192.168.1.44' 'extendedKeyUsage=serverAuth' 'basicConstraints=CA:FALSE')
fi
docker compose config --quiet
docker compose up -d --no-deps nginx
docker compose exec -T nginx nginx -t
docker compose exec -T nginx nginx -s reload
curl --retry 5 --retry-connrefused --cacert .local-ca/ca.crt -fsS -o /dev/null -w 'LAN TLS %{http_code}\n' https://192.168.1.44/login
