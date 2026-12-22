# Kết nối ESXi riêng

Chạy trên máy Windows hoặc Ubuntu có Python 3.11 và truy cập được ESXi trong mạng của bạn. Máy này cần kết nối Internet HTTPS. Không chuyển tiếp cổng quản trị ESXi ra ngoài.

1. Đăng nhập Portal qua HTTPS. Trong mục ESXi riêng tải và giải nén bộ connector.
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
5. Khi chương trình hỏi mã, tạo mã ghép trên chính tài khoản Portal của bạn. Mã dùng một lần trong 5 phút. Không dùng mã người khác gửi. Chọn chế độ chỉ đọc hoặc bật quyền quản lý và chọn đúng tên datastore, port group. Trong chế độ quản lý, Portal có thể tạo máy, bật, tắt mềm và xóa VM do kết nối này tạo. Để cho phép bật và tắt mềm một số VM đã có, nhập số thứ tự của chúng khi được hỏi. Nhấn Enter để giữ quyền chỉ xem với mọi VM có sẵn. Không cấp quyền xóa VM có sẵn. Chỉ dùng với Portal tin cậy.
6. Giữ cửa sổ chạy. Ctrl+C kết thúc phiên. Khi chạy lại, chọn dùng lại kết nối. Thông tin ghép và danh sách VM được tạo lưu trong thư mục cá nhân .tig-connector, không chứa mật khẩu ESXi. Bảo vệ thư mục này. Khi ngắt ghép trên Portal, VM vẫn tồn tại trên ESXi và không chuyển quyền sang kết nối mới.

Mỗi host dùng một tiến trình. Để quản lý nhiều host trùng IP từ cùng một máy, dùng các mạng tách biệt. Chọn tài nguyên trên dashboard khi tạo VM. VM mới là máy trống. Tắt mềm yêu cầu VMware Tools. Không có nút tắt cưỡng bức.
