# Kết nối ESXi riêng

## Cài bằng một lệnh

Trên máy truy cập được ESXi và có Internet, mở Portal qua HTTPS. Cần Python 3.10 trở lên. Trên Windows, kiểm tra bằng `py -3 --version`. Trên Ubuntu, nếu thiếu venv, chạy `sudo apt install python3-venv` sau khi cập nhật danh mục gói. Không chạy connector với quyền root.

1. Chọn **ESXi của tôi → Kết nối ESXi**. Nhập tên hiển thị rồi chọn **Tạo lệnh kết nối**.
2. Chọn PowerShell hoặc Bash và sao chép lệnh. Chỉ dùng lệnh từ chính tài khoản của bạn. Mã có hiệu lực 5 phút và chỉ dùng một lần. Lệnh có thể nằm trong lịch sử terminal. Không chia sẻ lệnh, ảnh chụp hoặc mã.
3. Dán lệnh vào terminal của máy cùng mạng ESXi. Lệnh tạo môi trường Python riêng ở `~/.tig-connector/venv`, cài gói từ Portal qua HTTPS và kiểm tra SHA-256 bằng pip. Cần truy cập PyPI để cài thư viện.
4. Nhập IPv4 ESXi, kiểm tra đầy đủ SHA-256 với chứng chỉ tin cậy rồi nhập 12 ký tự cuối. Nếu không khớp, dừng. Connector tự ghép tài khoản. Kiểm tra đúng tên tài khoản Portal trước khi nhập thông tin đăng nhập ESXi tại máy này.
5. Mặc định chỉ đọc. Để cho phép quản lý VM, gõ YES, chọn VM được bật/tắt mềm, datastore và mạng. Giữ terminal mở để đồng bộ. Ctrl+C để dừng. Không mở cổng 443 của ESXi ra Internet.

### Chạy lại sau khi đã ghép

Windows PowerShell

```powershell
& "$HOME\.tig-connector\venv\Scripts\python.exe" -I -m tig_esxi.connector
```

Ubuntu Bash

```bash
~/.tig-connector/venv/bin/python -I -m tig_esxi.connector
```

Nhập URL Portal, IP, kiểm tra chứng chỉ và chọn dùng lại kết nối cũ. Không cần cài lại hoặc lấy mã mới. Mật khẩu ESXi không được lưu.

## Cài thủ công dự phòng

Chạy trên máy Windows hoặc Ubuntu có Python 3.11 và truy cập được ESXi trong mạng của bạn. Máy này cần kết nối Internet HTTPS. Không chuyển tiếp cổng quản trị ESXi ra ngoài.

1. Đăng nhập Portal qua HTTPS. Trong mục ESXi của tôi tạo lệnh, mở Cài thủ công để tải và giải nén bộ connector.
2. Mở terminal trong thư mục giải nén và tạo môi trường Python riêng.
3. Chạy trên Windows PowerShell

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe connector.py
```

Trên Ubuntu

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python connector.py
```

4. Nhập địa chỉ Portal HTTPS, IPv4 ESXi của bạn và đối chiếu đầy đủ SHA-256 với chứng chỉ trên Host Client. Dừng nếu không khớp. Dùng tài khoản ESXi ít quyền nhất cần thiết.
5. Khi chương trình hỏi mã, dùng mã ở mục Cài thủ công của chính tài khoản của bạn. Nếu đã hết hạn, tạo lệnh mới. Mã dùng một lần trong 5 phút. Không dùng mã người khác gửi. Chọn chế độ chỉ đọc hoặc bật quyền quản lý và chọn đúng tên datastore, port group. Trong chế độ quản lý, Portal có thể tạo máy, bật, tắt mềm và xóa VM do kết nối này tạo. Để cho phép bật và tắt mềm một số VM đã có, nhập số thứ tự của chúng khi được hỏi. Nhấn Enter để giữ quyền chỉ xem với mọi VM có sẵn. Không cấp quyền xóa VM có sẵn. Chỉ dùng với Portal tin cậy.
6. Giữ cửa sổ chạy. Ctrl+C kết thúc phiên. Khi chạy lại, chọn dùng lại kết nối. Thông tin ghép và danh sách VM được tạo lưu trong thư mục cá nhân .tig-connector, không chứa mật khẩu ESXi. Bảo vệ thư mục này. Khi ngắt ghép trên Portal, VM vẫn tồn tại trên ESXi và không chuyển quyền sang kết nối mới.

Mỗi host dùng một tiến trình. Để quản lý nhiều host trùng IP từ cùng một máy, dùng các mạng tách biệt. Chọn tài nguyên trên dashboard khi tạo VM. VM mới là máy trống. Tắt mềm yêu cầu VMware Tools. Không có nút tắt cưỡng bức.
