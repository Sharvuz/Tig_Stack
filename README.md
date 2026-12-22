# TIG Cloud · Giám sát thiết bị theo yêu cầu

**Đề tài 20 · Điện toán đám mây**
Xây dựng hệ thống quản lý và giám sát thiết bị trên nền tảng Cloud Computing.

Người dùng tự đăng ký, đặt tên thiết bị, chọn chỉ số rồi chạy một lệnh trên Windows hoặc Ubuntu. Portal hiển thị số liệu riêng của tài khoản và cho phép thay đổi cấu hình từ xa. Quản trị viên dùng Grafana để theo dõi nhiều thiết bị, nhận cảnh báo Discord và kiểm tra tài nguyên của máy chủ VMware ESXi.

[Kết nối ESXi riêng từ mạng khác](portal/CONNECTOR.md) · [Quản trị VM trên Portal và Tailscale Funnel](PRIVATE-CLOUD.md) · [Kiến trúc](#kien-truc) · [Cài đặt](#cai-dat) · [HTTPS](#https) · [Kết nối thiết bị](#agent) · [Grafana](#grafana) · [ESXi](#esxi) · [Kiểm thử](#test) · [Demo trước GVHD](#demo) · [Xử lý lỗi](#loi)

> **Phạm vi lab** — Mỗi tài khoản quản lý một cấu hình thiết bị hiện hành. InfluxDB trong Compose tắt xác thực và công bố cổng 8086. Hãy giới hạn cổng này ở mạng quản trị trước khi thử nghiệm. Chỉ chia sẻ địa chỉ HTTPS của Portal cho người dùng bên ngoài.

<a id="kien-truc"></a>
## 1. Kiến trúc và luồng dữ liệu

```mermaid
flowchart TB
    User["Người dùng · Trình duyệt"]
    Win["Windows hoặc Ubuntu bên ngoài · Telegraf"]
    CF["Cloudflare Quick Tunnel · HTTPS"]
    Admin["Quản trị viên"]
    Discord["Discord"]
    subgraph WS["VMware Workstation · Máy vật lý"]
        subgraph Ubuntu["Ubuntu_Server · Ubuntu 24.04 · Docker"]
            N["Nginx · 443"]
            P["Web Portal · Flask và Gunicorn · 5000"]
            S[("SQLite · portal.db")]
            I[("InfluxDB 1.8 · telegraf")]
            G["Grafana · 3000"]
            C["Collector · pyVmomi"]
        end
        subgraph Lab["TIG ESXi Lab · ESXi độc lập"]
            H["vSphere Host Client và API · 443"]
            V["TIG-Ubuntu-2404 · Telegraf"]
            D[("TIG-VMFS-Data · VMFS6")]
            V --- D
        end
    end
    User -->|HTTPS ngoài LAN| CF
    Win -->|HTTPS ngoài LAN| CF
    CF -->|cloudflared| P
    User -->|HTTPS trong LAN| N
    N --> P
    Win -->|Trong LAN| N
    V -->|Cấu hình và ghi số liệu| P
    P <--> S
    P -->|Ghi và truy vấn theo tài khoản| I
    Admin --> G
    Admin --> H
    C -->|Đọc qua API| H
    C -->|Ghi số liệu hạ tầng| I
    G -->|InfluxQL| I
    G -->|Cảnh báo đã cấu hình| Discord
```

Trong lab, **Ubuntu_Server và TIG ESXi Lab là hai máy ảo ngang cấp trên Workstation**. Máy khách `TIG-Ubuntu-2404` mới là VM chạy bên trong ESXi. Có thể triển khai Portal, Telegraf và Grafana độc lập trước khi bổ sung ESXi.

| Thành phần | Địa chỉ mẫu hoặc mạng nội bộ | Giới hạn RAM | Vai trò |
|---|---|---:|---|
| Portal | `http://192.168.1.44:5000` | 256 MiB | Flask, SQLite WAL, Chart.js, API và proxy ghi |
| InfluxDB | `http://influxdb:8086` trong Docker | 512 MiB | Lưu chuỗi thời gian |
| Grafana | `http://192.168.1.44:3000` | 512 MiB | Dashboard và cảnh báo của quản trị viên |
| Nginx | `https://192.168.1.44` | 48 MiB | HTTPS nội bộ, tùy chọn |
| cloudflared | `https://*.trycloudflare.com` | 128 MiB | Truy cập Portal từ Internet, tùy chọn |
| ESXi collector | `tig-cloud_default` | 96 MiB | Đọc số liệu từ `https://192.168.1.54`, tùy chọn |

### Từ nút Lưu đến biểu đồ

```mermaid
sequenceDiagram
    actor U as Người dùng
    participant P as Portal
    participant A as Bộ đồng bộ trên máy khách
    participant T as Telegraf
    participant I as InfluxDB
    U->>P: POST /api/settings với phiên đăng nhập
    P->>P: Lưu SQLite và tăng config_version
    loop Khoảng 5 giây một lần
        A->>P: GET /api/agent/version với token
        P-->>A: version và hostname
        opt Phiên bản thay đổi
            A->>P: GET /api/agent/config với token và base
            P-->>A: telegraf.conf
            A->>T: Cập nhật cấu hình và khởi động lại
        end
    end
    T->>P: POST /influx/write?db=telegraf
    P->>I: Kiểm tra token và nhãn rồi chuyển tiếp
    U->>P: GET /api/metrics
    P->>I: Lọc theo owner và host của phiên
    I-->>P: Các chuỗi số liệu
    P-->>U: Trạng thái, uptime và biểu đồ
```

- **Tự phục vụ** — Người dùng thay đổi chu kỳ và plugin trên web. Agent định kỳ kiểm tra phiên bản. Thời gian thấy điểm mới còn phụ thuộc lúc Telegraf thu thập, gửi dữ liệu và trình duyệt làm mới.
- **Cô lập tài khoản** — [Portal](portal/app.py) lấy `owner` và `host` từ tài khoản đang đăng nhập. Nếu yêu cầu có `device_type` khác cấu hình, API trả `403`. Grafana có quyền xem tập trung nên dành cho quản trị viên.
- **Phân loại nguồn** — `esxi_vm` dành cho VM trong ESXi, `external_client` dành cho thiết bị bên ngoài. Đây là nhãn người dùng khai báo. Dùng Host Client để chứng minh vị trí thực tế của VM.
- **Một địa chỉ cho agent** — [Dashboard](portal/templates/dashboard.html) lấy `window.location.origin` gồm giao thức, tên máy và cổng. Script dùng địa chỉ đó cho `/api/agent/*` và đầu ra `/influx`. Proxy hỗ trợ `ping` và `write`, kiểm tra Basic Auth với tên `telegraf` và token làm mật khẩu. Cấu hình sinh ra dùng `content_encoding = "identity"`. Proxy cũng xử lý gzip và giữ header khi chuyển tiếp.

<a id="cai-dat"></a>
## 2. Triển khai trên Ubuntu Server 24.04

### 2.1. Chuẩn bị

Dùng máy Ubuntu có Internet để tải gói và image, đồng bộ thời gian, có Git, Docker Engine và Docker Compose v2. Các lệnh Docker bên dưới giả định tài khoản có quyền thao tác với Docker. Nếu máy mới chưa có Docker, có thể dùng bộ gói Ubuntu sau.

```bash
sudo apt update
sudo apt install -y git curl openssl python3 python3-requests docker.io docker-compose-v2
sudo systemctl enable --now docker
docker compose version
docker ps
```

Nếu `docker ps` báo thiếu quyền, dùng tài khoản quản trị Docker được cấp quyền trên máy. Nếu đã cài Docker từ kho khác, giữ nguyên bộ Docker đang dùng.

### 2.2. Chọn đúng trường hợp triển khai

**Máy mới hoàn toàn** — Tên thư mục `tig-cloud` giúp Compose tạo đúng tên mạng cho collector. [Compose](docker-compose.yml) khai báo hai volume ngoài nên cần tạo trước lần chạy đầu.

```bash
git clone https://github.com/Sharvuz/Tig_Stack.git "$HOME/tig-cloud"
cd "$HOME/tig-cloud"
docker volume create tig-cloud_influxdb_data
docker volume create tig-cloud_grafana_data
```

**Máy đã chạy TIG** — Kiểm tra trước khi cập nhật. Sao lưu cấu hình, SQLite và dữ liệu InfluxDB/Grafana bằng quy trình sao lưu hiện có. Giữ nguyên thư mục đang chạy và kiểm tra cả volume Portal.

```bash
cd "$HOME/tig-cloud"
docker ps
docker compose ps
docker volume ls
docker inspect influxdb grafana monitoring-portal \
  --format '{{.Name}} {{range .Mounts}}{{.Name}} -> {{.Destination}} {{end}}'
docker inspect monitoring-portal --format '{{index .Config.Labels "com.docker.compose.project"}}'
```

Giữ đúng tên project cũ để dùng lại `portal_data`. Nếu tên volume thực tế khác mặc định, điền tên đã kiểm tra vào `.env`. Nếu thiếu volume dự kiến, dừng để xác minh. Tạo một volume trống có thể khiến đồ thị và tài khoản cũ biến mất khỏi giao diện. Tránh `docker compose down -v` và các lệnh dọn volume.

### 2.3. Cấu hình và khởi động

Ví dụ `~/tig-cloud/.env` cho lab. Chỉnh từng giá trị trong tệp hiện có, giữ các thiết lập khác. Hai URL phục vụ nút quản trị trên Portal.

```dotenv
COMPOSE_PROJECT_NAME=tig-cloud
INFLUXDB_VOLUME=tig-cloud_influxdb_data
GRAFANA_VOLUME=tig-cloud_grafana_data
GRAFANA_URL=http://192.168.1.44:3000
ESXI_URL=https://192.168.1.54
```

Khởi động ba dịch vụ chính trước khi tạo chứng chỉ Nginx.

```bash
cd "$HOME/tig-cloud"
docker compose config --quiet
docker compose up -d --build influxdb grafana portal
docker compose ps
docker compose logs --tail=30 portal
curl -fsS --retry 5 --retry-connrefused -o /dev/null -w '%{http_code}\n' http://127.0.0.1:5000/login
curl -fsS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:5000/influx/ping
curl -fsS http://127.0.0.1:3000/api/health
docker exec influxdb influx -execute 'SHOW DATABASES'
```

Kỳ vọng `/login` trả `200`, `/influx/ping` trả `204`, Grafana báo database `ok` và InfluxDB có `telegraf`. Nếu cài mới thiếu database sau khi InfluxDB sẵn sàng, chạy `docker exec influxdb influx -execute 'CREATE DATABASE telegraf'`. Với hệ thống cũ, hãy xác nhận lại volume trước.

Nếu chỉ cập nhật mã Portal sau khi đã đối chiếu bản mới, dùng `docker compose up -d --build --no-deps portal`. Tài khoản và cấu hình lưu tại `/app/data/portal.db` trong volume Portal.

<a id="https"></a>
## 3. Chọn địa chỉ truy cập

| Tình huống | Cách dùng |
|---|---|
| Kiểm tra nhanh trong LAN cô lập | Mở `http://192.168.1.44:5000/login`. HTTP truyền thông tin đăng nhập và token ở dạng không mã hóa. |
| LAN có HTTPS | Chạy [setup-https.sh](setup-https.sh) và cài CA công khai trên thiết bị khách. |
| Người thử nghiệm ngoài LAN | Chạy [start-https-tunnel.sh](start-https-tunnel.sh), chỉ gửi URL HTTPS mà script in ra. |

**HTTPS nội bộ** — Thay IP mẫu trong [script tạo chứng chỉ](setup-https.sh), [Nginx](nginx-portal.conf) và [bài kiểm thử](check-external.py) trước lần tạo chứng chỉ đầu tiên nếu máy chủ dùng địa chỉ khác.

```bash
cd "$HOME/tig-cloud"
bash setup-https.sh
curl --cacert .local-ca/ca.crt -I https://192.168.1.44/login
```

Xác minh nguồn CA rồi nhập **chỉ** `.local-ca/ca.crt` vào kho chứng chỉ tin cậy cấp máy của Windows hoặc Ubuntu. Trên Ubuntu, đặt tệp có đuôi `.crt` trong `/usr/local/share/ca-certificates/` rồi chạy `sudo update-ca-certificates`. Giữ kín khóa riêng trong `.local-ca` và `tls`.

**HTTPS công khai tạm thời** — Với Portal đang chạy, dùng lệnh sau trên máy Docker.

```bash
cd "$HOME/tig-cloud"
bash start-https-tunnel.sh
```

Script tạo hoặc dùng lại container `tig-portal-tunnel`, trỏ đến `http://portal:5000` và thử trang đăng nhập. Chạy lại script để lấy URL hiện hành. Dừng chia sẻ bằng `docker stop tig-portal-tunnel`. Khi URL thay đổi, mở địa chỉ mới và chạy lại lệnh kết nối trên những máy dùng URL cũ. Đổi chỉ số hoặc chu kỳ trên cùng địa chỉ thì agent tự đồng bộ.

<a id="agent"></a>
## 4. Hướng dẫn người dùng mới

1. Trên chính thiết bị cần giám sát, mở Portal bằng địa chỉ mà máy có thể tiếp tục truy cập sau khi khởi động lại.
2. Chọn **Đăng ký**. Dùng tên dài 1–48 ký tự, bắt đầu bằng chữ thường hoặc số, có thể thêm `-` và `_`. Mật khẩu dài 8–256 ký tự.
3. Đặt hostname dễ phân biệt, ví dụ `laptop-windows-client` hoặc `tig-esxi-ubuntu`. Chọn loại thiết bị và các chỉ số, bấm **Lưu cấu hình**.
4. Chọn **Windows** hoặc **Linux (Bash)**, bấm **Sao chép**, kiểm tra nguồn script và chạy đúng một dòng lệnh trên thiết bị. Sao lưu cấu hình Telegraf hiện có trước khi cho Portal quản lý máy.
5. Quay lại Portal, chờ trạng thái **Online** và các điểm đầu tiên. Network cần ít nhất hai mẫu để tính tốc độ thay đổi bộ đếm.

| Thiết lập | Giá trị |
|---|---|
| Hostname | Mặc định `<username>-pc`, tối đa 63 ký tự, bắt đầu bằng chữ hoặc số, cho phép thêm `. - _` |
| Chu kỳ thu thập | 2, 5, 10 hoặc 30 giây, mặc định 5 |
| CPU, RAM, Disk | Mặc định bật, có thể tắt độc lập |
| Network | Mặc định tắt, cần bật để demo bốn biểu đồ |
| System | Luôn thu thập uptime để nhận biết trạng thái |

### Windows

Mở **Windows PowerShell bằng Run as administrator**. [Script Windows](portal/templates/agent.ps1) dùng thư mục `C:\Program Files\InfluxData\telegraf`, tải và kiểm tra checksum gói Telegraf nếu thiếu, thiết lập dịch vụ và tác vụ `TIG Portal Sync`. Nếu dịch vụ cũ dùng đường dẫn cấu hình khác, script sẽ dừng để tránh xung đột.

```powershell
Get-Service -Name telegraf
Get-ScheduledTask -TaskName 'TIG Portal Sync' | Select-Object TaskName, State
Get-Item "$env:ProgramFiles\InfluxData\telegraf\telegraf.conf" | Select-Object LastWriteTime
```

### Ubuntu Server trên ESXi hoặc máy bên ngoài

Dùng Ubuntu có `systemd`, `curl`, `sudo` và quyền tải gói. [Script Bash](portal/templates/agent.sh) cài Telegraf khi cần và tạo timer đồng bộ. Nếu máy chưa có curl, chạy `sudo apt install -y curl` trước khi dán lệnh từ Portal.

```bash
systemctl is-active telegraf tig-telegraf-update.timer
systemctl list-timers tig-telegraf-update.timer
sudo journalctl -u tig-telegraf-update.service -u telegraf -n 20 --no-pager
sudo stat /etc/telegraf/telegraf.conf
```

### Kiểm tra đồng bộ

Đổi chu kỳ từ 5 sang 2 giây, tắt RAM và lưu. Kiểm tra thời điểm sửa tệp trên máy khách sau khoảng 5 giây. Biểu đồ RAM hiện **Đã tắt**. Bật lại để nhận mẫu mới. Dữ liệu lịch sử vẫn tồn tại. Nếu đổi hostname, Portal chuyển sang truy vấn tên mới.

Trình duyệt làm mới khoảng 5 giây một lần. Ngưỡng Offline tính từ mẫu uptime cuối theo `max(20, 3 × interval_sec + 5)` giây. Với chu kỳ 5 giây, ngưỡng là 20 giây. Với chu kỳ 30 giây, ngưỡng là 95 giây.

> Lệnh cài đặt, URL tải script và tệp cấu hình chứa token riêng. Chỉ chạy script từ Portal tin cậy. Tránh chiếu lệnh nguyên văn khi bảo vệ, gửi qua nhóm chat hoặc đăng log chưa che thông tin xác thực.

<a id="grafana"></a>
## 5. Grafana cho quản trị viên

### 5.1. Nguồn dữ liệu và dashboard

Mở `http://192.168.1.44:3000`. Với volume mới, đăng nhập `admin` / `admin` rồi đổi mật khẩu ngay. Với volume cũ, dùng tài khoản hiện có. Kiểm tra **Connections → Data sources** trước khi tạo nguồn mới.

Hai dashboard tham chiếu UID `dg7yome7y6i9sf`. Nếu chưa có nguồn dữ liệu, chạy trên Ubuntu_Server và nhập mật khẩu Grafana khi curl hỏi.

```bash
curl -fsS -u admin -H 'Content-Type: application/json' \
  http://127.0.0.1:3000/api/datasources \
  --data '{"name":"TIG InfluxDB","uid":"dg7yome7y6i9sf","type":"influxdb","access":"proxy","url":"http://influxdb:8086","jsonData":{"dbName":"telegraf","version":"InfluxQL","httpMode":"POST"}}'
```

Kiểm tra **InfluxQL**, database `telegraf`, URL `http://influxdb:8086` rồi **Save & test**. Trong container Grafana, `localhost` trỏ về chính Grafana. Nếu đã có nguồn đúng với UID khác, thay UID trong bản sao của hai tệp JSON trước khi nhập.

Trong **Dashboards → New → Import**, tải từng tệp cần dùng. Kiểm tra UID dashboard trước khi ghi đè phiên bản đã tùy chỉnh.

| Tệp | Màn hình | Cách kiểm tra |
|---|---|---|
| [grafana-esxi.json](grafana/grafana-esxi.json) | `windows-client-tig-stack` | Chọn `device_type` rồi `host`, xem CPU, Network, Disk và RAM của Windows hoặc Linux |
| [esxi-host.json](grafana/esxi-host.json) | `TIG · ESXi Host` | Xem CPU, RAM, tỷ lệ sử dụng và dung lượng còn trống của datastore sau khi chạy collector |

Chọn **Last 5 minutes**, refresh **5s**. Tên máy nên duy nhất trong lab để bộ lọc Grafana phân biệt được thiết bị của các tài khoản. Kiểm tra nhãn và độ mới của dữ liệu tại Ubuntu_Server.

```bash
docker exec influxdb influx -database telegraf -execute 'SHOW TAG VALUES WITH KEY = "host"'
docker exec influxdb influx -database telegraf -execute 'SHOW TAG VALUES WITH KEY = "device_type"'
docker exec influxdb influx -database telegraf -precision rfc3339 \
  -execute 'SELECT last("uptime") FROM "system" WHERE time > now() - 5m GROUP BY "owner","host","device_type"'
```

Danh sách tag có thể chứa máy đã ngừng gửi dữ liệu. Dùng dấu thời gian của `uptime` để xác nhận máy đang hoạt động.

### 5.2. Cảnh báo Discord

Các tệp JSON trong repo chỉ chứa dashboard. Khi triển khai mới, tạo riêng **Alerting → Contact points → Discord**, nhập webhook trong Grafana, lưu và kiểm tra kênh nhận. Tạo notification policy khớp nhãn `team=tig` và gắn nhãn này vào các rule. Giữ webhook ngoài Git.

Ví dụ ngưỡng cho buổi demo, đánh giá mỗi phút. Dùng truy vấn từng host, **Reduce → Last** rồi **Threshold**, đặt thời gian chờ 1 phút cho ba cảnh báo tài nguyên. Tránh dùng biến dashboard trong rule.

| Rule | Biểu thức InfluxQL trong SELECT | Measurement | Điều kiện |
|---|---|---|---|
| CPU cao | `100 - mean("usage_idle")` | `cpu`, thêm `AND "cpu" = 'cpu-total'` | > 85% |
| RAM cao | `mean("used_percent")` | `mem` | > 90% |
| Disk cao | `max("used_percent")` | `disk` | > 90% |

```sql
SELECT 100 - mean("usage_idle") AS "value"
FROM "cpu"
WHERE $timeFilter AND "cpu" = 'cpu-total'
GROUP BY time(1m), "host" fill(none)
```

Với **Disk**, dùng [truy vấn theo từng ổ](grafana/disk-alert.influxql) cho truy vấn A, Reduce Last cho B và ngưỡng B > 90 cho C. Portal, dashboard và rule loại CDFS/UDF khi đọc nên vẫn giữ dữ liệu gốc. Portal vẽ riêng mỗi ổ. Grafana nhóm theo host, thiết bị và đường dẫn gắn kết. Đặt Summary cho thông báo Discord như sau.

~~~text
{{ $labels.host }} · Disk {{ $labels.device }} ({{ $labels.path }}) · {{ printf "%.1f" $values.B.Value }}%
~~~

Với **Host Down**, chọn cửa sổ truy vấn đủ dài để còn nhận diện host, ví dụ 24 giờ. Đếm heartbeat của phút hoàn chỉnh gần nhất, cảnh báo khi giá trị dưới 1. Cấu hình xử lý **No Data** và thử dừng một agent để xác nhận hành vi khi mất toàn bộ mẫu. Máy đã biến mất khỏi cửa sổ truy vấn cần được theo dõi riêng nếu muốn cảnh báo dài hạn.

```sql
SELECT count("uptime") AS "value" FROM "system"
WHERE $timeFilter GROUP BY time(1m), "host" fill(0)
ORDER BY time DESC LIMIT 1 OFFSET 1
```

<a id="esxi"></a>
## 6. Giám sát hạ tầng ESXi độc lập

### 6.1. Mô hình tham chiếu

- Workstation bật ảo hóa lồng nhau cho **TIG ESXi Lab**. Lab dùng ESXi 7.0 U3f, 4 vCPU, 5 GiB RAM và hai ổ ảo 40 GiB. Đây là cấu hình minh họa của lab.
- Ổ hệ thống chứa ESXi. Datastore **TIG-VMFS-Data** dùng VMFS6 trên ổ dữ liệu riêng. Nếu datastore đã có, chọn lại khi tạo VM. Chỉ khởi tạo VMFS trên ổ trống đã xác minh vì thao tác định dạng sẽ xóa dữ liệu.
- Trong Host Client, tạo VM **TIG-Ubuntu-2404** trên datastore, ví dụ 2 vCPU, 2560 MiB RAM, đĩa thin 18 GiB, nối **VM Network** qua `vSwitch0`. Cài Ubuntu Server 24.04, kiểm tra `ip -br a` và khả năng truy cập Portal.
- Thực hiện [bước kết nối](#agent) bên trong VM với `device_type=esxi_vm`. Số liệu của hệ điều hành khách và số liệu tổng của hypervisor được thu thập riêng.

### 6.2. Collector chỉ đọc

Trong Host Client, tạo user cục bộ `tig_monitor`, gán vai trò **Read-only** tại host và cho phép kế thừa xuống đối tượng con. Kiểm tra user nhìn thấy datastore. Collector dùng [pyVmomi](esxi-collector/esxi_host.py) kết nối trực tiếp ESXi qua HTTPS, không cần vCenter.

Từ Ubuntu_Server, lấy dấu vân tay SHA-256 của chứng chỉ và đối chiếu qua kênh quản trị tin cậy trước khi sử dụng.

```bash
openssl s_client -connect 192.168.1.54:443 </dev/null 2>/dev/null |
  openssl x509 -noout -fingerprint -sha256 | cut -d= -f2 | tr -d ':'
cd "$HOME/tig-cloud/esxi-collector"
docker network inspect tig-cloud_default --format '{{.Name}}'
umask 077
touch .env
chmod 600 .env
nano .env
```

Nội dung mẫu của `esxi-collector/.env`, thay hai giá trị trong dấu ngoặc nhọn trước khi chạy.

```dotenv
ESXI_HOST=192.168.1.54
ESXI_PORT=443
ESXI_USER=tig_monitor
ESXI_PASS='<mat-khau-tai-khoan-chi-doc>'
ESXI_THUMBPRINT=<64-ky-tu-hex-khong-co-dau-hai-cham>
```

```bash
cd "$HOME/tig-cloud/esxi-collector"
docker compose -p tig-esxi up -d --build
docker compose -p tig-esxi logs --tail=20
docker exec influxdb influx -database telegraf -precision rfc3339 \
  -execute 'SELECT "cpu_percent","ram_percent" FROM "esxi_host" ORDER BY time DESC LIMIT 3'
docker exec influxdb influx -database telegraf -precision rfc3339 \
  -execute 'SELECT "datastore","used_percent","free_bytes","capacity_bytes" FROM "esxi_datastore" ORDER BY time DESC LIMIT 3'
```

Collector lấy mẫu khoảng 30 giây một lần. Chờ ít nhất một chu kỳ, chạy lại hai truy vấn và đối chiếu dashboard **TIG · ESXi Host** với Host Client. Nếu tên project chính khác, sửa tên mạng ngoài trong [compose.yaml](esxi-collector/compose.yaml) cho khớp. Đổi `ESXI_URL` ở Portal chỉ thay nút điều hướng, địa chỉ thu thập nằm trong `ESXI_HOST`.

<a id="test"></a>
## 7. Kiểm thử và tiêu chí nghiệm thu

### Test tự động trên Ubuntu_Server

Chạy [check-external.py](check-external.py) từ thư mục dự án, trên đúng máy chứa Portal và InfluxDB. Script cần Python, `requests`, Bash, quyền Docker và truy cập `127.0.0.1:8086`. Chỉ truyền URL trỏ về chính hệ thống này vì phần dọn dữ liệu thao tác trên máy cục bộ.

```bash
cd "$HOME/tig-cloud"
python3 check-external.py http://192.168.1.44:5000
```

Khi đã có HTTPS LAN và muốn thử thêm đường truyền công khai, chạy tiếp.

```bash
cd "$HOME/tig-cloud"
PUBLIC_URL="$(bash start-https-tunnel.sh)" && python3 check-external.py https://192.168.1.44 "$PUBLIC_URL"
```

Với mỗi địa chỉ, script tạo tài khoản ngẫu nhiên `e2e_…`, lưu cấu hình, kiểm tra URL trong hai script và `telegraf.conf`, gửi dữ liệu giả lập qua proxy, kiểm tra bốn chuỗi số liệu, đăng xuất và đăng nhập lại. Phần dọn dẹp xóa user thử trong SQLite và các series thuộc đúng owner thử trong InfluxDB.

**Đạt khi mỗi URL có cả `PASS` và `Cleanup OK`, không có `FAIL`.** Script bắt ngoại lệ từng URL nên cần đọc kết quả in ra. Bài test này chưa xác nhận dịch vụ Windows, timer Linux hay việc hiển thị thực tế trên Grafana.

### Test với hai tài khoản thật

| Thao tác | Kết quả cần quan sát |
|---|---|
| Mở hai hồ sơ trình duyệt độc lập, A quản lý Windows, B quản lý Ubuntu | Mỗi Portal chỉ hiện hostname và số liệu của tài khoản tương ứng |
| Mở `/api/metrics` trong từng phiên, sau đó thêm `?owner=ten_tai_khoan_khac` | Dữ liệu vẫn thuộc người đăng nhập. Gọi khi đã đăng xuất trả `401` |
| Tắt Disk ở A, giữ Disk ở B | A hiện **Đã tắt**, mẫu Disk mới của A ngừng sau đồng bộ, B tiếp tục có mẫu |
| Bật lại Disk và bật Network | Cả bốn panel có điểm mới sau các chu kỳ thu thập |
| Chọn lần lượt từng host trong Grafana | Quản trị viên thấy cả hai máy và đúng loại thiết bị |
| Kiểm tra dashboard ESXi | Có mẫu mới cho CPU, RAM và datastore, phân biệt được với Disk của VM |

<a id="demo"></a>
## 8. Kịch bản bảo vệ trước GVHD · 8 phút

**Chuẩn bị trước buổi demo** — Mở sẵn Host Client, Grafana, một phiên Portal đã kết nối với Ubuntu trong ESXi và một cửa sổ riêng tư cho tài khoản mới. Chuẩn bị máy Windows có quyền quản trị, xác nhận Internet, URL HTTPS, đồng hồ các máy và kênh Discord. Dùng dữ liệu thật trong khoảng 5 phút gần nhất. Che token và mật khẩu khi chuyển cửa sổ.

| Thời gian | Trình diễn | Điểm cần chứng minh |
|---|---|---|
| 0–1 phút | Mở Host Client, chỉ ra VM, vSwitch0 và TIG-VMFS-Data. Chuyển sang dashboard ESXi | IaaS cung cấp CPU, RAM, lưu trữ và mạng. Phân biệt tài nguyên host với tài nguyên VM |
| 1–3 phút | Đăng ký tài khoản mới, chọn `external_client`, đặt hostname, bật cả bốn chỉ số. Chạy lệnh PowerShell đã sao chép | Người dùng tự cấp cấu hình và kết nối máy mà không cần tài khoản quản trị máy chủ |
| 3–4 phút | Chỉ vào Online, uptime và bốn biểu đồ. Mở song song phiên Ubuntu | Hai người dùng nhìn thấy dữ liệu riêng |
| 4–5 phút | Đổi chu kỳ 5 → 2 giây, tắt RAM, lưu. Kiểm tra thời điểm sửa cấu hình rồi bật lại | Agent tự nhận phiên bản mới. Phân biệt vòng kiểm tra 5 giây và chu kỳ lấy mẫu |
| 5–6 phút | Chuyển sang Grafana, lọc lần lượt `external_client` và `esxi_vm` | Quản trị tập trung, host mới xuất hiện qua tag |
| 6–8 phút | Trình diễn một cảnh báo đã chuẩn bị, xem trạng thái Grafana và thông báo Discord, sau đó khôi phục | Hệ thống phát hiện sự cố và theo dõi phục hồi |

**Phương án demo Host Down** — Chỉ dùng VM khách thử nghiệm đã chọn. Đặt chu kỳ 5 giây. Chạy `sudo systemctl stop telegraf` trên VM đó, chờ Portal chuyển Offline và theo dõi rule. Chạy `sudo systemctl start telegraf` để phục hồi, xác nhận uptime có mẫu mới. Thời gian cảnh báo phụ thuộc cửa sổ truy vấn, lịch đánh giá và thời gian chờ. Nếu rule cần lâu hơn hai phút, bắt đầu thử sớm hoặc dành thêm thời gian. Nút Test của Discord chỉ kiểm tra đường gửi thông báo.

**Câu kết gợi ý** — “Một người dùng có thể tự đăng ký, kết nối máy và thay đổi cách thu thập từ trình duyệt. Quản trị viên quan sát cả máy khách lẫn tài nguyên ESXi trên Grafana, đồng thời theo dõi sự cố qua Discord.”

<a id="loi"></a>
## 9. Xử lý lỗi thường gặp

| Triệu chứng | Kiểm tra theo thứ tự |
|---|---|
| Portal liên tục Restarting | Xem `docker logs --tail 80 monitoring-portal`, kiểm tra cú pháp `python3 -m py_compile portal/app.py`, quyền ghi `/app/data` và trạng thái volume rồi build lại riêng Portal |
| Không có tag host | Kiểm tra agent, đường đến `/influx/ping`, thời gian hệ thống và hostname đang lưu. Đăng ký tài khoản chưa tạo ra mẫu đo |
| Ghi qua proxy trả 401, 403 hoặc 400 | Kiểm tra token, tag owner/host/device_type và Content-Encoding. Lấy lại lệnh từ đúng tài khoản, tránh chỉnh tay cấu hình sinh tự động |
| Portal Online nhưng Grafana No data | Kiểm tra UID nguồn, database, thời gian, biến device_type/host và plugin đang bật. Đợi thêm hai mẫu cho Network |
| Đổi cấu hình nhưng máy vẫn gửi số liệu cũ | Kiểm tra timer hoặc Scheduled Task, quyền dịch vụ, CA và URL tunnel. Xác nhận agent đang dùng cùng tài khoản vừa lưu |
| Nginx không khởi động | Kiểm tra cổng 443, chứng chỉ trong `tls` và `docker compose logs --tail=30 nginx` |
| Collector không ghi được dữ liệu | Kiểm tra mạng `tig-cloud_default`, kết nối 443, quyền kế thừa và fingerprint. Collector chờ 15 phút sau lỗi đăng nhập. Sửa thông tin rồi chạy lại Compose của collector |
| Dashboard ESXi thiếu datastore | Kiểm tra datastore đã gắn, truy cập được, có dung lượng và tài khoản chỉ đọc nhìn thấy nó |

## 10. Phạm vi sử dụng và bảo vệ dữ liệu

- Kho mã chứa [ứng dụng](portal/), [cấu hình triển khai](docker-compose.yml), [dashboard](grafana/) và [collector](esxi-collector/). Dữ liệu hoạt động nằm trên máy chủ. Clone Git không khôi phục được người dùng, metric, mật khẩu hoặc rule cảnh báo.
- Giữ kín `.env`, khóa TLS, webhook, URL có token và bản sao SQLite. Khi chia sẻ ảnh hoặc log, che cả tham số truy vấn. Thay thông tin xác thực đã bị lộ.
- Cô lập tại Portal phụ thuộc vào việc người dùng không thể truy cập trực tiếp InfluxDB. Giới hạn truy cập vào 8086, Grafana, ESXi và cổng HTTP nội bộ. Khi đưa ra môi trường vận hành lâu dài, cần bổ sung xác thực cơ sở dữ liệu, kiểm soát đăng ký, HTTPS ổn định và quy trình sao lưu, phục hồi định kỳ.
