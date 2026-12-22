# Hai chế độ quản lý máy ảo

## Lab dùng chung

1. Admin đăng nhập Portal qua HTTPS, kết nối ESXi rồi mở **Lab dùng chung**. Nhập đúng tên một tài khoản Portal đã đăng ký và chọn **Cấp quyền**.
2. Bấm **Mở phiên chia sẻ**. Phiên dùng thời gian còn lại của phiên ESXi của admin, tối đa 15 phút. Đóng phiên, ngắt kết nối ESXi hoặc đăng xuất sẽ dừng quyền thao tác tạm thời. Cấp quyền tài khoản được lưu riêng với phiên.
3. Người dùng đã được duyệt mở lại trang và tạo máy. Portal gắn tiền tố theo ID tài khoản, giới hạn 1 VM mỗi tài khoản và 2 VM do người dùng cấp phát trong toàn lab. Các VM cũ và máy của admin không tính vào hạn mức này.
4. Mỗi VM mới có 1 vCPU, 1 GiB RAM và 8 GiB đĩa thin. Máy ở trạng thái tắt, không có card mạng và chưa có hệ điều hành. Quản trị viên phải chuẩn bị hệ điều hành và mạng cô lập trong vSphere nếu cần. Không nối máy khách vào mạng quản trị. Khi đã thêm card mạng, chỉ admin mới có thể bật máy trong vSphere.
5. Người dùng có thể yêu cầu bật, tắt mềm qua VMware Tools và xóa máy đã tắt khi nhập đúng tên. VM trống không có VMware Tools, vì vậy cần admin tắt trong Host Client nếu đã bật. Thu hồi quyền không xóa VM hoặc giải phóng hạn mức.
6. Chỉ dùng với nhóm tin cậy trong lab. Các lệnh được thực thi với phiên ESXi được admin chia sẻ qua bộ kiểm tra quyền của Portal. Ưu tiên tài khoản ESXi riêng có đủ quyền trên tài nguyên lab. Không cho người dùng mượn tài khoản admin.

## ESXi riêng

Xem [hướng dẫn connector](portal/CONNECTOR.md). Mỗi tài khoản có tối đa 5 kết nối kể cả mã đang chờ. Mỗi mã có hiệu lực 5 phút, đổi được một lần. Connector chỉ chủ động gửi HTTPS đi. Khi kết nối, chủ host được xem thông số tài nguyên và VM hiện có. Chỉ những máy tạo qua đúng connector mới có thao tác quản lý.

Khi ngắt ghép, lệnh đã chuyển tới connector có thể vẫn hoàn thành. Không gửi lại thao tác nếu mất mạng khi đang xử lý. Kiểm tra trực tiếp trên ESXi trước. Mỗi VM mới cần quyền ghi API phù hợp với giấy phép ESXi.

## Kiểm thử

Chạy trong môi trường Python 3.11 riêng đã cài gói ở portal/requirements.txt, từ thư mục gốc dự án trên Ubuntu.

```bash
python3 -m py_compile portal/app.py portal/cloud.py portal/tenants.py portal/connector.py
PYTHONPATH=portal python3 tests/cloud_smoke.py
PYTHONPATH=portal python3 tests/tenant_smoke.py
```

Bài thử dùng SQLite tạm, mô phỏng vSphere. Trước khi công khai, cần kiểm tra riêng trên Docker, thử ghép từ một mạng khác và xác minh phân quyền trên host thử nghiệm. Xem PRIVATE-CLOUD.md cho cấu hình và cách duy trì Funnel. Bảo toàn private-cloud.env và các volume hiện có. Không ghi đè dữ liệu Portal khi cập nhật.
