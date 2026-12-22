# Quản trị VMware ESXi trên TIG Cloud

Người dùng đăng ký và xem thiết bị qua HTTPS như trước. Mỗi tài khoản có mục **ESXi của tôi** để [ghép host riêng](portal/CONNECTOR.md) qua kết nối HTTPS đi ra từ mạng sở hữu ESXi. Mỗi mã ghép có hiệu lực 5 phút, chỉ dùng một lần. Không có cấp phát máy từ host chung. Chỉ tài khoản có tên `admin` **và** ID trùng cấu hình phía máy chủ mới thấy khu vực Private Cloud. Sau khi đăng nhập Portal, quản trị viên chọn **Đăng nhập ESXi** và dùng tài khoản riêng của ESXi Standalone. Nên phân quyền tối thiểu cho tài khoản này. Giữ collector ở quyền chỉ đọc.

## Cấu hình lab

Dùng Docker Compose từ 2.24 trở lên để hỗ trợ tệp môi trường tùy chọn. Không cấu hình ID thì chức năng quản trị bị tắt. Xác minh tài khoản admin đã thuộc người quản trị trước khi cấp quyền. Đặt tệp `private-cloud.env` cạnh `docker-compose.yml` với quyền 600. Không đưa tệp này vào Git.

```dotenv
TIG_ADMIN_ID=<ID SQLite đã kiểm tra>
TIG_HOST_SHA256=<64 ký tự hex thường của chứng chỉ ESXi, không dấu hai chấm>
TIG_FUNNEL_HOST=<tên máy đầy đủ .ts.net, không gồm giao thức>
```

Đối chiếu chứng chỉ qua kênh quản trị tin cậy. Host, datastore và mạng trong `portal/cloud.py` tương ứng lab ESXi 192.168.1.54, TIG-VMFS-Data và VM Network. Nếu thay chứng chỉ, cập nhật dấu vân tay đã xác minh trước khi tạo lại container. Không đặt mật khẩu ESXi vào tệp cấu hình.

## Triển khai và kiểm tra

- Compose cơ bản chạy Portal, Nginx, Grafana và InfluxDB. Tệp bổ sung `docker-compose.funnel.yml` dành cho lab đã có volume ngoài `tig_tailscale_data` và thiết bị Tailscale đã được cấp phép Funnel.
- Kiểm tra cấu hình bằng `docker compose -f docker-compose.yml -f docker-compose.funnel.yml config -q`. Chỉ để một tiến trình Tailscale dùng volume này. Khi chuyển từ container thủ công, dừng và đổi tên container cũ trước khi khởi động dịch vụ Compose.
- Tailscale dùng chung mạng với Portal. Khi thay container Portal cần tạo lại cả dịch vụ Tailscale với đúng volume. Không xóa volume. Kiểm tra bằng `docker exec tig-tailscale tailscale funnel status`, sau đó mở lại URL cũ và kiểm tra đăng nhập.
- Kiểm thử cô lập từ thư mục dự án bằng `PYTHONPATH=portal python3 tests/cloud_smoke.py` với các gói trong `portal/requirements.txt`. Chạy thêm `PYTHONPATH=portal python3 tests/host_smoke.py` để kiểm tra cô lập host riêng, quyền điều khiển và thu hồi kết nối. Bài thử dùng SQLite tạm, mô phỏng lệnh ghi ESXi và kiểm tra tài khoản thường, CSRF, phiên SOAP, đăng xuất và điều kiện xóa.
- Phiên quản trị dùng mã SOAP do SDK cung cấp, lưu tạm 15 phút trong bộ nhớ container. Mật khẩu không được lưu. Phân biệt lỗi ESXi từ chối đăng nhập ban đầu với phiên hết hạn. Không thử liên tục khi nhận InvalidLogin.

## Giới hạn

Bảng cập nhật mỗi 15 giây các VM mà tài khoản ESXi được xem. VM mới là máy trống cho Ubuntu 64-bit với EFI, ổ thin và VM Network. Cài hệ điều hành và Telegraf riêng. Thao tác ghi cần quyền và giấy phép phù hợp. Xóa sẽ mất dữ liệu. Portal yêu cầu nhập đúng tên, đối chiếu UUID đã đăng ký khi tạo, trạng thái tắt, ổ đĩa và snapshot. Máy đã tồn tại trước khi triển khai được bảo vệ.
