# Hệ thống cảnh báo tài xế ngủ gật

Nguyên mẫu chạy trên Raspberry Pi 4, dùng YOLOv8 để nhận diện mắt nhắm và ngáp. Hệ thống phát cảnh báo bằng còi, hiển thị trạng thái trên màn hình LCD I²C và truyền video trực tiếp cùng số liệu nhận diện lên bảng điều khiển web.

Đồ án môn học ngành Kỹ thuật Điện tử của **Nhóm 4, Trường Đại học Công nghiệp Thành phố Hồ Chí Minh (IUH)**.

## Nguyên lý hoạt động

```text
Camera Pi NoIR → Picamera2 → YOLOv8 và OpenCV → Cửa sổ trượt kết quả nhận diện
                                                 ├─ Còi GPIO và màn hình LCD I²C
                                                 ├─ Video qua Flask và bảng điều khiển qua Socket.IO
                                                 └─ Cảnh báo qua Telegram (tùy chọn)
```

Cứ khoảng 750 ms, hệ thống chạy mô hình nhận diện trên một khung hình. Với cấu hình mặc định, hệ thống đánh giá sáu kết quả gần nhất sau khi đã thu đủ mẫu. Hệ thống báo ngủ gật nếu phát hiện mắt nhắm trong ít nhất một nửa số kết quả. Nếu chưa đạt ngưỡng này mà ít nhất 30% số kết quả có ngáp, hệ thống báo ngáp.

Bảng điều khiển hiển thị số lượt nhận diện gần đây, cảnh báo hiện tại và lịch sử hoạt động trong phiên. Người dùng có thể chỉnh độ nhạy hoặc tạm dừng nhận diện trong 60 giây.

## Chạy trên Raspberry Pi 4

Dùng Raspberry Pi OS 64 bit, camera tương thích Picamera2, còi hoặc mạch điều khiển còi kích ở mức thấp nối với chân **BCM 17** và màn hình LCD dùng giao tiếp PCF8574 tương thích 3,3 V trên **bus I²C 1**. Địa chỉ LCD mặc định là **0x27**. [Tệp thiết kế Proteus](hardware/driver_system.pdsprj) và [vỏ 3D](hardware/enclosure.stl) là thiết kế gốc của nhóm.

1. Kết nối camera, rồi bật I²C trong `sudo raspi-config`. Kiểm tra camera bằng `rpicam-hello --list-cameras` và địa chỉ LCD bằng `i2cdetect -y 1`.
2. Mở cửa sổ dòng lệnh trong thư mục dự án và cài đặt các thư viện cần thiết.

   ```sh
   sudo apt update
   sudo apt install -y python3-picamera2 python3-rpi.gpio python3-venv i2c-tools
   python3 -m venv --system-site-packages .venv
   source .venv/bin/activate
   python -m pip install -r requirements.txt
   ```

   Picamera2 dùng giao diện Python của `libcamera` do Raspberry Pi OS cung cấp. [Tài liệu camera Raspberry Pi](https://www.raspberrypi.com/documentation/accessories/camera-software.html)

3. Nếu có quyền sử dụng tệp `best.pt` gốc của đồ án, đặt tệp tại `models/best.pt`. Bạn cũng có thể huấn luyện mô hình theo hướng dẫn bên dưới để tạo tệp trọng số. Sau đó chạy lệnh sau.

   ```sh
   python main.py
   ```

4. Trên Raspberry Pi, mở [bảng điều khiển cục bộ](http://127.0.0.1:5000). Trình duyệt tải thư viện Socket.IO từ cdnjs.

### Cấu hình

Đặt các biến môi trường sau trong cửa sổ dòng lệnh trước khi khởi động ứng dụng.

| Biến | Giá trị mặc định hoặc cách sử dụng |
| --- | --- |
| `DROWSINESS_MODEL` | `models/best.pt` trong thư mục dự án |
| `DROWSINESS_HOST` | `127.0.0.1`. Đặt `0.0.0.0` và cấu hình mật khẩu để truy cập từ mạng LAN tin cậy |
| `DROWSINESS_PORT` | `5000` |
| `DROWSINESS_DASHBOARD_USER` | `dashboard` |
| `DROWSINESS_DASHBOARD_PASSWORD` | Bắt buộc khi cho phép truy cập từ máy khác. Mật khẩu bảo vệ luồng video và các chức năng điều khiển |
| `DROWSINESS_BUZZER_BCM` | `17` |
| `DROWSINESS_LCD_ADDRESS` | `0x27` |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | Đặt cả hai biến nếu muốn nhận thông báo khi trạng thái nhận diện thay đổi |

Để truy cập từ bên ngoài mạng LAN tin cậy, dùng máy chủ proxy ngược qua HTTPS hoặc chuyển tiếp cổng qua SSH. Lưu thông tin xác thực trong môi trường khởi chạy ứng dụng.

## Huấn luyện mô hình

Sao chép [`training/data.example.yaml`](training/data.example.yaml) vào thư mục gốc của bộ dữ liệu định dạng YOLO và đổi tên thành `data.yaml`. Đặt ảnh vào `train/images` và `valid/images`, kèm các thư mục nhãn tương ứng. Giữ thứ tự lớp gốc `KoNgap`, `Mo`, `Ngap`, `Nham`. Hệ thống dùng hai lớp `Nham` (mắt nhắm) và `Ngap` (ngáp) để phát cảnh báo.

```sh
python training/train.py --data /path/to/dataset/data.yaml --device cpu
```

Dùng `--device 0` trên máy có cài đặt CUDA tương thích. Sao chép `runs/detect/drowsy_v1_safe/weights/best.pt` vào `models/best.pt` hoặc đặt `DROWSINESS_MODEL` trỏ tới tệp trọng số đó. Nhóm lưu riêng dữ liệu huấn luyện, tệp trọng số gốc và video ghi từ camera.

## Cấu trúc kho mã

| Đường dẫn | Nội dung |
| --- | --- |
| `main.py` | Thu hình từ camera, chạy nhận diện, phát cảnh báo và cung cấp dữ liệu qua Flask/Socket.IO |
| `templates/index.html` | Bảng điều khiển trực tiếp bằng tiếng Việt |
| `training/` | Mã huấn luyện và cấu hình mẫu cho bộ dữ liệu |
| `hardware/` | Thiết kế Proteus và mô hình vỏ định dạng STL |

Đây là nguyên mẫu của đồ án môn học. Hãy kiểm tra khả năng nhận diện với camera, điều kiện ánh sáng, vị trí lắp và phần cứng thực tế trước khi sử dụng ngoài phòng thí nghiệm.
