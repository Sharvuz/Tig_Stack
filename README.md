# TIG Cloud

**Self-Service Multi-Tenant Device Monitoring & Outbound Private Cloud VMware ESXi Management**

[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Flask](https://img.shields.io/badge/Flask-3.1-000000?logo=flask&logoColor=white)](https://flask.palletsprojects.com/)
[![InfluxDB](https://img.shields.io/badge/InfluxDB-1.8-22ADF6?logo=influxdb&logoColor=white)](https://www.influxdata.com/)
[![Grafana](https://img.shields.io/badge/Grafana-OSS%2013-F46800?logo=grafana&logoColor=white)](https://grafana.com/)
[![Telegraf](https://img.shields.io/badge/Telegraf-1.41-22ADF6?logo=influxdata&logoColor=white)](https://www.influxdata.com/time-series-platform/telegraf/)
[![VMware ESXi](https://img.shields.io/badge/VMware%20ESXi-7.0%2B-607078?logo=vmware&logoColor=white)](https://www.vmware.com/)
[![Docker Compose](https://img.shields.io/badge/Docker%20Compose-v2.24%2B-2496ED?logo=docker&logoColor=white)](https://docs.docker.com/compose/)
[![Tailscale Funnel](https://img.shields.io/badge/Ingress-Tailscale%20Funnel-111111?logo=tailscale&logoColor=white)](https://tailscale.com/)

TIG Cloud combines a lightweight **Monitoring-as-a-Service (MaaS)** portal built on the TIG stack (Telegraf, InfluxDB, Grafana) with **standalone VMware ESXi private cloud** visibility and lifecycle management. Users self-register, onboard Windows or Ubuntu hosts with a single command, adjust collection settings remotely, and monitor isolated time-series metrics. Administrators observe all devices and hypervisor health centrally in Grafana with Discord alerting, while each user can securely connect and manage **their own ESXi host across separate LANs** over an outbound-only HTTPS connector.

[Private Cloud Admin Guide](PRIVATE-CLOUD.md) · [Cross-LAN ESXi Connector Guide](portal/CONNECTOR.md) · [Features](#key-features) · [Architecture](#architecture--data-flow) · [Deployment](#deployment-ubuntu-server-2404) · [Onboarding](#onboarding-monitored-devices) · [ESXi Integration](#vmware-esxi-private-cloud-integration) · [Grafana & Alerts](#grafana-dashboards--discord-alerting) · [Security](#security-model--hardening-notes) · [Testing](#testing--verification) · [Troubleshooting](#troubleshooting)

> [!WARNING]
> **Lab Scope & Network Exposure:** The default Compose configuration disables InfluxDB HTTP authentication (`INFLUXDB_HTTP_AUTH_ENABLED=false`) and publishes ports `8086`, `3000`, and `443` on the host. Restrict InfluxDB (`8086`), Grafana (`3000`), and ESXi (`443`) to your trusted management LAN or firewall rules. Expose **only** the Portal HTTPS endpoint (via Tailscale Funnel or reverse proxy) to external users.

---

## Key Features

- **Self-Service Multi-Tenant Portal:** Users register independent accounts, receive isolated per-account tokens, configure hostnames, device types (`external_client` / `esxi_vm`), polling intervals (`2`, `5`, `10`, or `30` s), and toggle CPU, RAM, Disk, and Network collectors from the browser.
- **Zero-Touch Remote Configuration:** Agents poll the Portal every ~5 seconds for `config_version` updates, download generated `telegraf.conf` files, validate allowed sections, perform atomic replacement with automatic rollback on restart failure, and require no inbound SSH or WinRM access.
- **Strict Backend Data Isolation:** All external telemetry flows through `POST /influx/write` where the Portal verifies the account token and inspects every Influx Line Protocol record (`owned_points()`) to reject spoofed `owner`, `host`, or `device_type` tags with `HTTP 403`. Dashboard queries (`GET /api/metrics`) always bind to the authenticated SQLite session.
- **Per-Drive Disk Monitoring (Noise-Free):** Windows virtual optical drives (`CDFS` / `UDF`) always report `100%` usage. Portal APIs, Grafana dashboards, and alert queries consistently filter them out and report real partitions (`C:`, `D:`, or Linux mount points) individually.
- **Standalone VMware ESXi Integration (No vCenter Required):**
  - **Read-Only Collector (`esxi-collector/`):** Polls host CPU, RAM, and datastore capacity every 30 seconds via `pyVmomi` using a least-privilege read-only ESXi account and SHA-256 certificate pinning.
  - **Admin Lab Lifecycle Control (`portal/cloud.py`):** Dual-gated (`username == "admin"` **and** `id == TIG_ADMIN_ID`) panel using ephemeral 15-minute SOAP session tickets stored in `/dev/shm`. Pre-existing VMs are strictly protected from deletion.
- **Cross-LAN Outbound ESXi Connector (`portal/connector.py` & `portal/tenants.py`):** Each user can attach and manage their own ESXi host behind NAT without opening router ports, exposing ESXi APIs, or sending ESXi passwords to the TIG server. Includes a **one-line PowerShell / Bash installer** serving a deterministic pure-Python wheel with `#sha256=` verification and one-time 5-minute pairing codes (plus a manual ZIP fallback).
- **Centralized Observability & Discord Alerting:** Grafana OSS dashboards track both guest OS metrics and hypervisor resources, paired with Discord webhook alerts for High CPU, High RAM, per-drive High Disk, and Host Down conditions.

---

## Architecture & Data Flow

In the reference lab, **`Ubuntu_Server` and `TIG ESXi Lab` are peer virtual machines** running side by side on VMware Workstation (using a dedicated NAT subnet such as `VMnet8` `192.168.1.32/27` to keep static IPs stable across Wi-Fi changes). The monitored VM `TIG-Ubuntu-2404` runs inside ESXi. Separating the monitoring control plane from the hypervisor ensures visibility persists even during ESXi maintenance or outages.

```mermaid
flowchart TB
    Browser["User Browser"]
    ExtClient["External Windows / Ubuntu Client (Telegraf)"]
    Admin["Administrator"]
    Discord["Discord Alerts Webhook"]

    subgraph Funnel["Public HTTPS Ingress"]
        TS["Tailscale Funnel (Persistent .ts.net URL)"]
    end

    subgraph LANB["Remote User Network (LAN B)"]
        RemoteESXi["User ESXi Host (e.g. 192.168.220.141)"]
        Conn["TIG ESXi Connector (Outbound HTTPS Poll)"]
        Conn -->|"pyVmomi :443 + SHA-256 Pin"| RemoteESXi
    end

    subgraph WS["Physical Host (VMware Workstation)"]
        subgraph Ubuntu["Ubuntu_Server · 192.168.1.44 (Docker Compose)"]
            Nginx["Nginx TLS (:443, Optional LAN HTTPS)"]
            Portal["Web Portal · Flask + Gunicorn (:5000)"]
            SQLite[("SQLite WAL · portal.db")]
            Influx[("InfluxDB 1.8 · db=telegraf (:8086)")]
            Grafana["Grafana OSS 13 (:3000)"]
            Collector["ESXi Collector · pyVmomi (30s)"]
        end

        subgraph ESXiLab["TIG ESXi Lab · 192.168.1.54 (Standalone ESXi 7.0)"]
            HostAPI["vSphere Host Client & API (:443)"]
            GuestVM["TIG-Ubuntu-2404 (Telegraf · esxi_vm)"]
            VMFS[("TIG-VMFS-Data · VMFS6")]
            GuestVM --- VMFS
        end
    end

    Browser -->|"HTTPS (External)"| TS
    ExtClient -->|"HTTPS (External)"| TS
    Conn -->|"Outbound HTTPS (claim / poll)"| TS
    TS -->|"Proxy http://127.0.0.1:5000"| Portal

    Browser -->|"LAN HTTPS"| Nginx
    ExtClient -->|"LAN HTTPS"| Nginx
    Nginx --> Portal

    GuestVM -->|"Config Sync & Metric Write"| Portal
    Portal <--> SQLite
    Portal -->|"Validated Write & Scoped Query"| Influx

    Collector -->|"Read-Only pyVmomi"| HostAPI
    Collector -->|"esxi_host / esxi_datastore"| Influx
    Portal -.->|"Admin SOAP Ticket (15m TTL)"| HostAPI

    Admin --> Grafana
    Admin --> HostAPI
    Grafana -->|"InfluxQL"| Influx
    Grafana -->|"Alert Rules (team=tig)"| Discord
```

### Remote Config Sync & Telemetry Sequence

```mermaid
sequenceDiagram
    actor U as User
    participant P as TIG Portal (Flask)
    participant A as Sync Worker (5s Loop)
    participant T as Telegraf Service
    participant I as InfluxDB 1.8

    U->>P: POST /api/settings (authenticated + CSRF)
    P->>P: Persist to SQLite WAL & increment config_version
    loop Every 5 seconds
        A->>P: GET /api/agent/version?token=...
        P-->>A: version & hostname
        opt Version changed
            A->>P: GET /api/agent/config?token=...&base=...
            P-->>A: Generated telegraf.conf
            A->>A: Validate allowed sections & save rollback.conf
            A->>T: Atomic replace & restart (rollback on failure)
        end
    end
    T->>P: POST /influx/write?db=telegraf (Basic Auth + optional gzip)
    P->>P: Verify token & owned_points() tags
    P->>I: Forward validated Line Protocol
    U->>P: GET /api/metrics (session-bound)
    P->>I: Query filtered by owner & host from SQLite
    I-->>P: Time-series results
    P-->>U: Online status, uptime & Chart.js series
```

### Services & Resource Limits

| Container | Image / Stack | Port / Network | Memory Limit | Persistent Volume / Role |
|---|---|---|---:|---|
| `monitoring-portal` | Python 3.11-slim, Flask 3.1, Gunicorn (`2w × 4t`), `pyvmomi` | `5000:5000` | `256 MiB` | `portal_data` (`/app/data/portal.db`, SQLite WAL), API, UI, `/influx` proxy |
| `influxdb` | `influxdb:1.8` (`telegraf` DB) | `8086:8086` (LAN) | `512 MiB` | `tig-cloud_influxdb_data` (external) — time-series storage |
| `grafana` | `grafana/grafana-oss:latest` (v13.x) | `3000:3000` (LAN) | `512 MiB` | `tig-cloud_grafana_data` (external) — dashboards & Discord alerting |
| `tig-portal-https` | `nginx:alpine` (TLS 1.2 / 1.3) | `443:443` (LAN) | `48 MiB` | `./tls` (read-only) — optional LAN HTTPS preserving `Content-Encoding` |
| `tig-tailscale` | `tailscale/tailscale:stable` (`TS_USERSPACE=true`) | `network_mode: service:portal` | Shared NS | `tig_tailscale_data` (external) — persistent public HTTPS Funnel URL |
| `tig-esxi-esxi-collector-1` | Python + `pyvmomi` (30s interval) | `tig-cloud_default` | `96 MiB` | Optional read-only ESXi host & datastore metrics collector |

> **Note:** `tig-portal-tunnel` (Cloudflare Quick Tunnel via `start-https-tunnel.sh`) is also included as an optional temporary HTTPS ingress for ad-hoc testing. For persistent agent endpoints, use **Tailscale Funnel** (`docker-compose.funnel.yml`).

---

## Repository Structure

```text
Tig_Stack/
├── docker-compose.yml            # Core stack: InfluxDB, Grafana, Portal, Nginx
├── docker-compose.funnel.yml     # Persistent Tailscale Funnel sidecar overlay
├── nginx-portal.conf             # LAN HTTPS reverse proxy config (TLS 1.2/1.3)
├── setup-https.sh                # Local CA + self-signed LAN TLS generator
├── start-https-tunnel.sh         # Optional temporary Cloudflare Quick Tunnel helper
├── check-external.py             # Live E2E verification & automatic cleanup script
├── PRIVATE-CLOUD.md              # Admin ESXi lab management & Funnel operations guide
├── portal/
│   ├── Dockerfile
│   ├── requirements.txt          # Flask, requests, gunicorn, pyvmomi, six
│   ├── app.py                    # Auth, settings, agent endpoints, /influx proxy, /api/metrics
│   ├── cloud.py                  # Admin standalone ESXi SOAP session & VM lifecycle API
│   ├── tenants.py                # Multi-tenant private_hosts API, wheel builder & pairing
│   ├── connector.py              # Outbound-only cross-LAN ESXi Connector CLI
│   ├── CONNECTOR.md              # End-user guide for one-line & manual ZIP pairing
│   ├── static/
│   │   ├── chart.js              # Bundled Chart.js for lightweight offline rendering
│   │   ├── cloud.css             # Shared responsive Portal styling
│   │   ├── cloud.js              # Admin ESXi VM control frontend
│   │   ├── hosts.js              # User "My ESXi" dashboard frontend
│   │   └── quick.js              # One-line PowerShell / Bash connector command builder
│   └── templates/
│       ├── auth.html             # Login / registration view
│       ├── dashboard.html        # Self-service telemetry & agent onboarding UI
│       ├── cloud.html            # Admin ESXi lab panel partial
│       ├── spaces.html           # User ESXi pairing & remote VM management partial
│       ├── agent.ps1             # Windows Telegraf installer + C# TigSync.exe worker
│       └── agent.sh              # Ubuntu Telegraf installer + systemd 5s timer
├── esxi-collector/
│   ├── Dockerfile
│   ├── compose.yaml              # Standalone collector Compose file (external net)
│   ├── esxi_host.py              # Read-only pyVmomi poller (esxi_host, esxi_datastore)
│   └── requirements.txt
├── grafana/
│   ├── grafana-esxi.json         # Device monitoring dashboard (windows-client-tig-stack)
│   ├── esxi-host.json            # Hypervisor dashboard (TIG · ESXi Host)
│   └── disk-alert.influxql       # Per-partition alert query excluding CDFS/UDF
└── tests/
    ├── cloud_smoke.py            # Admin ESXi auth, CSRF, SOAP & VM deletion guard tests
    ├── host_smoke.py             # Multi-tenant connector isolation & power allowlist tests
    └── quick_pair.py             # Wheel SHA-256, auto-pairing, expiry & replay tests
```

---

## Deployment (Ubuntu Server 24.04)

### 1. Prerequisites

Ensure the Docker host has Internet access, synchronized system time (NTP), Git, Docker Engine, and Docker Compose **v2.24+** (required for optional `env_file` support in `docker-compose.yml`).

```bash
sudo apt update
sudo apt install -y git curl openssl python3 python3-requests docker.io docker-compose-v2
sudo systemctl enable --now docker
docker compose version
```

### 2. Fresh Installation vs. Existing Deployment

**Fresh server:** Naming the directory `tig-cloud` aligns the default Docker network (`tig-cloud_default`) with `esxi-collector/compose.yaml`. Create the declared external volumes before first startup:

```bash
git clone https://github.com/Sharvuz/Tig_Stack.git "$HOME/tig-cloud"
cd "$HOME/tig-cloud"
docker volume create tig-cloud_influxdb_data
docker volume create tig-cloud_grafana_data
```

**Existing server (preserve all data):** Inspect running containers, volume bindings, and the Compose project name before making any changes. Back up `portal.db`, InfluxDB, Grafana, and `.env` files first.

```bash
cd "$HOME/tig-cloud"
docker ps
docker compose ps
docker volume ls
docker inspect influxdb grafana monitoring-portal \
  --format '{{.Name}} {{range .Mounts}}{{.Name}} -> {{.Destination}} {{end}}'
docker inspect monitoring-portal \
  --format '{{index .Config.Labels "com.docker.compose.project"}}'
```

> [!CAUTION]
> **Never** run `docker compose down -v`, `docker volume prune`, or `docker system prune --volumes` on an active host. Creating an empty replacement volume will hide existing accounts, dashboards, time-series history, and Tailscale Funnel identity.

### 3. Environment Configuration

Create `~/tig-cloud/.env` (adjust URLs to match your LAN):

```dotenv
COMPOSE_PROJECT_NAME=tig-cloud
INFLUXDB_VOLUME=tig-cloud_influxdb_data
GRAFANA_VOLUME=tig-cloud_grafana_data
GRAFANA_URL=http://192.168.1.44:3000
ESXI_URL=https://192.168.1.54
```

*(Optional — required only for the Admin ESXi Lab panel)* Create `~/tig-cloud/private-cloud.env` with strict permissions (`chmod 600 private-cloud.env`, never commit to Git):

```dotenv
TIG_ADMIN_ID=<verified-sqlite-user-id>
TIG_HOST_SHA256=<64-lowercase-hex-esxi-cert-sha256>
TIG_FUNNEL_HOST=<your-funnel-hostname.ts.net>
```

See [PRIVATE-CLOUD.md](PRIVATE-CLOUD.md) for full configuration details.

### 4. Start Services & Verify Health

```bash
cd "$HOME/tig-cloud"
docker compose config --quiet
docker compose up -d --build influxdb grafana portal
docker compose ps
curl -fsS --retry 5 --retry-connrefused -o /dev/null -w 'Portal /login: %{http_code}\n' http://127.0.0.1:5000/login
curl -fsS -o /dev/null -w 'Proxy /influx/ping: %{http_code}\n' http://127.0.0.1:5000/influx/ping
curl -fsS http://127.0.0.1:3000/api/health
docker exec influxdb influx -execute 'SHOW DATABASES'
```

Expected output: `/login` returns `200`, `/influx/ping` returns `204`, Grafana reports `"database": "ok"`, and InfluxDB lists `telegraf`.

When updating **only** the Portal application code on an existing deployment:

```bash
docker compose up -d --build --no-deps portal
```

### 5. Choose Your HTTPS Access Mode

| Scenario | Setup |
|---|---|
| **Persistent public HTTPS (Recommended)** | Add `-f docker-compose.funnel.yml` with an existing `tig_tailscale_data` volume (see below). |
| **LAN HTTPS (Self-signed CA)** | Update host IP in `setup-https.sh`, `nginx-portal.conf`, and `check-external.py`, then run `bash setup-https.sh`. Trust **only** `.local-ca/ca.crt` on client machines. |
| **Temporary public HTTPS (Ad-hoc demo)** | Run `bash start-https-tunnel.sh` to spin up `tig-portal-tunnel` (`*.trycloudflare.com`). Note: URL changes when restarted. |

With **Tailscale Funnel** (reusing an existing `tig_tailscale_data` volume):

```bash
cd "$HOME/tig-cloud"
docker compose -f docker-compose.yml -f docker-compose.funnel.yml config -q
docker compose -f docker-compose.yml -f docker-compose.funnel.yml up -d portal tailscale
docker exec tig-tailscale tailscale funnel status
```

Because `tig-tailscale` shares `monitoring-portal`'s network namespace (`network_mode: service:portal`), always recreate both services together when replacing the Portal container so the Funnel route stays attached. To restore the Funnel rule if needed:

```bash
docker exec tig-tailscale tailscale funnel --bg http://127.0.0.1:5000
```

---

## Onboarding Monitored Devices

1. Open the Portal via the exact HTTPS address that the client machine will continue to reach (the dashboard dynamically derives URLs from `window.location.origin` — no hardcoded IPs).
2. Click **Register** (`username`: 1–48 ASCII chars `[a-z0-9][a-z0-9_-]*`; `password`: 8–256 chars).
3. Set a unique **hostname**, choose the **device type** (`external_client` or `esxi_vm`), select collection interval and enabled metrics, then click **Save Configuration**.
4. Switch to the **Windows** or **Linux (Bash)** tab, copy the generated one-line install command, and run it on the target device.
5. Wait for the status badge on the Portal to switch to **Online** (Network throughput requires at least two samples to compute derivatives).

| Setting | Valid Values / Default |
|---|---|
| `hostname` | Default `<username>-pc`; 1–63 chars (`[a-zA-Z0-9][a-zA-Z0-9._-]*`), unique across accounts |
| `interval_sec` | `2`, `5` (default), `10`, or `30` seconds |
| `cpu`, `mem`, `disk` | Enabled by default; toggleable independently (`cpu` uses `totalcpu = true`) |
| `net` | Disabled by default; enable to plot RX/TX throughput (`non_negative_derivative`) |
| `system` | Always enabled (provides heartbeat `uptime` for Online/Offline detection) |
| Offline threshold | `max(20, 3 × interval_sec + 5)` seconds since last `uptime` sample |

### Verify Agent Status

**Windows** (run installer in *PowerShell as Administrator*; `agent.ps1` verifies the Telegraf `1.41.0` SHA-256 checksum, locks `TIG` ACLs via `icacls`, compiles `TigSync.exe`, and registers the `TIG Portal Sync` scheduled task):

```powershell
Get-Service -Name telegraf
Get-ScheduledTask -TaskName 'TIG Portal Sync' | Select-Object TaskName, State
Get-Item "$env:ProgramFiles\InfluxData\telegraf\telegraf.conf" | Select-Object LastWriteTime
```

**Ubuntu / Linux** (`agent.sh` verifies the official InfluxData GPG fingerprint `24C975CBA61A024EE1B631787C3D57159FC2F927`, sets `0700`/`0640` permissions, and activates `tig-telegraf-update.timer`):

```bash
systemctl is-active telegraf tig-telegraf-update.timer
systemctl list-timers tig-telegraf-update.timer
sudo journalctl -u tig-telegraf-update.service -u telegraf -n 20 --no-pager
```

> [!IMPORTANT]
> Generated one-line commands, script download URLs, and `telegraf.conf` files contain your account's private bearer token. Avoid displaying them unredacted during live demos, screenshots, chat messages, or public logs.

---

## VMware ESXi Private Cloud Integration

TIG Cloud cleanly separates **host telemetry**, **admin lab management**, and **per-user cross-LAN ESXi management** — all operating against standalone ESXi without requiring vCenter.

### 1. Read-Only Host & Datastore Collector (`esxi-collector/`)

Create a local ESXi user (e.g., `tig_monitor`) with the **Read-only** role propagated to child objects, retrieve and verify the host certificate SHA-256 fingerprint, then create `esxi-collector/.env` (`chmod 600`):

```bash
openssl s_client -connect 192.168.1.54:443 </dev/null 2>/dev/null |
  openssl x509 -noout -fingerprint -sha256 | cut -d= -f2 | tr -d ':'
```

```dotenv
ESXI_HOST=192.168.1.54
ESXI_PORT=443
ESXI_USER=tig_monitor
ESXI_PASS='<read-only-password>'
ESXI_THUMBPRINT=<64-hex-chars-without-colons>
```

Launch the collector and confirm samples after one 30-second cycle:

```bash
cd "$HOME/tig-cloud/esxi-collector"
docker compose -p tig-esxi up -d --build
docker compose -p tig-esxi logs --tail=20
docker exec influxdb influx -database telegraf -precision rfc3339 \
  -execute 'SELECT "cpu_percent","ram_percent" FROM "esxi_host" ORDER BY time DESC LIMIT 3'
docker exec influxdb influx -database telegraf -precision rfc3339 \
  -execute 'SELECT "datastore","used_percent","free_bytes","capacity_bytes" FROM "esxi_datastore" ORDER BY time DESC LIMIT 3'
```

### 2. Admin Lab VM Management (`portal/cloud.py`)

When `private-cloud.env` is configured, only the account matching **both** `username == "admin"` and `id == TIG_ADMIN_ID` sees the **Virtual Machine Infrastructure** panel. It authenticates directly against ESXi using `pyVmomi` with certificate pinning, stores only the `vmware_soap_session` cookie (`si._stub.GetSessionId()`) in `/dev/shm` for 15 minutes (never storing ESXi passwords), and enforces strict lifecycle guards:
- New VMs are blank `ubuntu64Guest` shells (`efi`, `LsiLogicSAS`, thin disk on `TIG-VMFS-Data`, `VMXNET3` on `VM Network`).
- Graceful shutdown requires VMware Tools (no forced power-off action).
- Deletion is permitted **only** for VMs registered in `cloud_vms`, matching UUID & name, powered off, snapshot-free, non-template, and backed by a single disk inside `[TIG-VMFS-Data] <name>/`.

### 3. Cross-LAN User ESXi Connector (`portal/connector.py` & `portal/tenants.py`)

Every user can manage **their own ESXi host on a separate LAN** from the **My ESXi** section on the Portal:

1. **Outbound-only architecture:** Runs on any Windows or Ubuntu machine (Python `3.10+`) inside the remote LAN that can reach ESXi internally and the Portal over HTTPS. No router port forwarding, public IP, VPN, or Tailscale install is needed on the remote network.
2. **One-line installer (Wheel + SHA-256):** Clicking *Create connection command* calls `POST /api/space/pair` and returns a 32-character single-use pairing code (5-minute TTL, CSRF-protected) plus a deterministic wheel URL (`/api/connector/tig_esxi-1.0.0-py3-none-any.whl#sha256=...`) built in memory without secrets. The PowerShell/Bash command creates an isolated `~/.tig-connector/venv`, verifies the wheel checksum with `pip`, auto-pairs the account, and clears `TIG_PAIR_CODE` from the environment immediately afterward. *(A manual `TIG-Connector.zip` fallback remains available in the UI.)*
3. **Zero-password server storage:** ESXi credentials are entered locally via `getpass`, never transmitted to the TIG server, and never written to `~/.tig-connector/`.
4. **Certificate verification & least privilege:** Prints the full ESXi SHA-256 certificate fingerprint and requires matching the last 12 hex characters against Host Client before connecting. Sessions default to **read-only**; typing `YES` enables VM management for that session with an explicit power-control allowlist for existing VMs. **Pre-existing VMs can never be deleted.**

To re-launch an already-paired connector without generating a new pairing code:

```powershell
# Windows PowerShell
& "$HOME\.tig-connector\venv\Scripts\python.exe" -I -m tig_esxi.connector
```

```bash
# Ubuntu Bash
~/.tig-connector/venv/bin/python -I -m tig_esxi.connector
```

See [portal/CONNECTOR.md](portal/CONNECTOR.md) for the complete pairing and manual ZIP instructions.

---

## Grafana Dashboards & Discord Alerting

Open Grafana at `http://192.168.1.44:3000` (default credentials on a fresh volume are `admin` / `admin` — change immediately). Both dashboard JSON files reference datasource UID `dg7yome7y6i9sf`. To create the datasource via API (prompts for Grafana password):

```bash
curl -fsS -u admin -H 'Content-Type: application/json' \
  http://127.0.0.1:3000/api/datasources \
  --data '{"name":"TIG InfluxDB","uid":"dg7yome7y6i9sf","type":"influxdb","access":"proxy","url":"http://influxdb:8086","jsonData":{"dbName":"telegraf","version":"InfluxQL","httpMode":"POST"}}'
```

Import both dashboards under **Dashboards → New → Import**:

| File | Dashboard | Purpose |
|---|---|---|
| [grafana/grafana-esxi.json](grafana/grafana-esxi.json) | `windows-client-tig-stack` | Multi-device OS view filtered by `device_type` and `host` |
| [grafana/esxi-host.json](grafana/esxi-host.json) | `TIG · ESXi Host` | Hypervisor CPU, RAM, datastore utilization, and free bytes |

### Recommended Discord Alert Rules

Create a **Discord** contact point in Grafana Alerting (keep the webhook URL strictly outside Git) and route rules matching label `team=tig`.

| Rule | InfluxQL Expression / Source | Condition |
|---|---|---|
| **High CPU** | `100 - mean("usage_idle")` (`cpu = 'cpu-total'`) | `> 85%` (for `1m`) |
| **High RAM** | `mean("used_percent")` (`mem`) | `> 90%` (for `1m`) |
| **High Disk** | [grafana/disk-alert.influxql](grafana/disk-alert.influxql) (excludes `CDFS`/`UDF`, groups by `host, device, path`) | `> 90%` (for `1m`) |
| **Host Down** | `SELECT count("uptime") AS "value" FROM "system" WHERE $timeFilter GROUP BY time(1m), "host" fill(0) ORDER BY time DESC LIMIT 1 OFFSET 1` | `< 1` + handle `No Data` |

---

## Security Model & Hardening Notes

| Control Area | Implementation |
|---|---|
| **Authentication & Sessions** | `werkzeug.security` password hashing, random per-user 32-byte tokens, server-side SQLite sessions, `SameSite=Lax` cookies, constant-time `X-CSRF-Token` validation |
| **HTTP Response Hardening** | `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Cache-Control: no-store`, `Referrer-Policy: no-referrer` |
| **Telemetry Write Guard** | Basic Auth (`telegraf:<token>`), safe gzip decompression capped at `8 MiB`, strict `owned_points()` Line Protocol tag enforcement (`HTTP 403` on mismatch) |
| **Agent Supply Chain** | SHA-256 checksum verification for Windows Telegraf archive and ESXi Connector wheel; official GPG fingerprint check for Ubuntu APT installs; whitelist regex validation before atomic config swap |
| **ESXi Credential Safety** | Pinned 64-hex SHA-256 TLS fingerprints; no ESXi passwords persisted anywhere; SHA-256 hashed pairing codes & connector tokens in `private_hosts`; 15-minute ephemeral SOAP session cookies in `/dev/shm` |

**Production Hardening Checklist (beyond lab scope):**
- Enable InfluxDB HTTP authentication and separate read-only vs. write credentials.
- Block external host access to ports `8086` and `3000` via host firewall rules.
- Add registration controls / rate limiting and automated off-host backups for `portal.db`, InfluxDB, and Grafana volumes.
- Rotate any webhook URL or token immediately if accidentally exposed in screenshots or logs.

---

## Testing & Verification

### Syntax & Automated Smoke Tests

From the repository root (with `portal/requirements.txt` installed):

```bash
python3 -m py_compile portal/app.py portal/cloud.py portal/connector.py portal/tenants.py esxi-collector/esxi_host.py
node --check portal/static/quick.js
node --check portal/static/hosts.js

PYTHONPATH=portal python3 tests/cloud_smoke.py
PYTHONPATH=portal python3 tests/host_smoke.py
PYTHONPATH=portal python3 tests/quick_pair.py
```

- `tests/cloud_smoke.py`: Verifies admin-only access, CSRF checks, SOAP session reuse/logout, and pre-existing VM deletion protection using disposable SQLite & mocked ESXi calls.
- `tests/host_smoke.py`: Verifies cross-account isolation, pairing, job delivery, power allowlist enforcement, denying deletion of existing VMs, and unpairing revocation.
- `tests/quick_pair.py`: Verifies HTTPS-enforced wheel serving, SHA-256 integrity, automatic account binding, local-only ESXi password handling, first poll, code expiry, and replay rejection.

### Live End-to-End Test (Ubuntu Docker Host)

Run [check-external.py](check-external.py) **only** against URLs pointing to the local Docker deployment (cleanup deletes the synthetic `e2e_*` user from SQLite and InfluxDB):

```bash
cd "$HOME/tig-cloud"
python3 check-external.py http://192.168.1.44:5000
# Optional: also verify LAN HTTPS and public HTTPS
python3 check-external.py https://192.168.1.44 https://<your-portal-host>
```

Expected: each target prints `PASS` and `Cleanup OK` with zero `FAIL` entries.

### Manual Multi-Tenant Acceptance Matrix

| Check | Expected Result |
|---|---|
| Two browser sessions (User A on Windows, User B on Ubuntu) | Each sees only its own hostname, uptime, and metric series |
| Request `/api/metrics?owner=<other_user>` | Still returns only the logged-in user's data; logged-out returns `401` |
| Disable Disk for User A while keeping it enabled for User B | User A displays **Disabled**; User B continues receiving Disk samples |
| Filter `device_type` and `host` in Grafana | Administrator views both devices cleanly tagged |
| Inspect `TIG · ESXi Host` dashboard | Displays live hypervisor CPU, RAM, and datastore samples |

---

## Troubleshooting

| Symptom | What to Check First |
|---|---|
| `monitoring-portal` keeps restarting | `docker logs --tail 80 monitoring-portal`, verify `/app/data` write permissions and volume mount |
| No `host` tag appears in InfluxDB | Verify agent service/timer is running, `/influx/ping` returns `204`, host clocks are synced, and hostname matches |
| `/influx/write` returns `401`, `403`, or `400` | Confirm account token, exact `owner`/`host`/`device_type` tags, and valid `Content-Encoding` |
| Portal is Online, Grafana shows *No data* | Check datasource UID (`dg7yome7y6i9sf`), time range, `device_type`/`host` variables, and enabled plugins |
| Config saved, agent keeps old metrics | Check `TIG Portal Sync` task or `tig-telegraf-update.timer`, CA trust, and HTTPS tunnel URL |
| Nginx fails to start | Confirm port `443` is free, `./tls/portal.crt` & `portal.key` exist, and inspect `docker compose logs nginx` |
| ESXi collector writes no samples | Verify `tig-cloud_default` network, port `443` reachability, inherited Read-only role, and `ESXI_THUMBPRINT` (collector backs off 15 minutes after `InvalidLogin`) |
| Tailscale Funnel stops responding | Recreate both `portal` and `tailscale` together; verify `docker exec tig-tailscale tailscale funnel status` |

---

## Authors & Academic Context

Developed for **Cloud Computing — Project 20: Cloud-Based Device Management and Monitoring System**.

| Name | Student ID |
|---|---|
| **Huỳnh Quang Vũ** | `2351010247` |
| **Cao Văn Trường Vũ** | `2351050201` |
| **Lương Chí Vỹ** | `2351010254` |
