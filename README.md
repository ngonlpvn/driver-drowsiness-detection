# Driver Drowsiness Detection

A Raspberry Pi 4 prototype that detects closed eyes and yawns with YOLOv8. It triggers a buzzer, displays warnings on an I²C LCD, and streams live video and detection statistics to a web dashboard.

Built by **Group 4, Industrial University of Ho Chi Minh City**, as an electronics engineering course project.

## How it works

```text
Pi NoIR camera → Picamera2 → YOLOv8 + OpenCV → rolling detection window
                                                ├─ GPIO buzzer + I²C LCD
                                                ├─ Flask video + Socket.IO dashboard
                                                └─ Optional Telegram alerts
```

The detector processes a frame about every 750 ms. The default window holds the six latest inference results. The monitor raises a drowsiness alert if at least half contain closed eyes, or a yawn alert if at least 30% contain yawns. The dashboard shows recent counts, the current alert and the session's activity history. It can adjust sensitivity and pause detection for 60 seconds.

## Run on a Raspberry Pi 4

Use 64-bit Raspberry Pi OS, a camera compatible with Picamera2, an active-low buzzer or buzzer driver connected to **BCM 17**, and a 3.3 V-compatible PCF8574 LCD interface on **I²C bus 1**. The program defaults to LCD address **0x27**. The supplied [Proteus project](hardware/driver_system.pdsprj) and [3D enclosure](hardware/enclosure.stl) are the group's original design files.

1. Connect the camera and enable I²C in `sudo raspi-config`. Confirm the camera with `rpicam-hello --list-cameras` and the LCD address with `i2cdetect -y 1`.
2. Open a terminal in the repository and install the dependencies.

   ```sh
   sudo apt update
   sudo apt install -y python3-picamera2 python3-rpi.gpio python3-venv i2c-tools
   python3 -m venv --system-site-packages .venv
   source .venv/bin/activate
   python -m pip install -r requirements.txt
   ```

   Picamera2 uses Raspberry Pi OS's system `libcamera` bindings. [Raspberry Pi camera documentation](https://www.raspberrypi.com/documentation/accessories/camera-software.html)

3. Place the original project `best.pt` at `models/best.pt` if you already have an authorized copy, or train a checkpoint using the recipe below. Then run:

   ```sh
   python main.py
   ```

4. Open [the local dashboard](http://127.0.0.1:5000) on the Pi. The browser loads the Socket.IO client from cdnjs.

### Configuration

Set these environment variables in the shell before launching the application.

| Variable | Default or behavior |
| --- | --- |
| `DROWSINESS_MODEL` | `models/best.pt` in this repository |
| `DROWSINESS_HOST` | `127.0.0.1`; use `0.0.0.0` for access on a trusted LAN and set a dashboard password |
| `DROWSINESS_PORT` | `5000` |
| `DROWSINESS_DASHBOARD_USER` | `dashboard` |
| `DROWSINESS_DASHBOARD_PASSWORD` | Required when listening beyond loopback; protects the video feed and dashboard controls |
| `DROWSINESS_BUZZER_BCM` | `17` |
| `DROWSINESS_LCD_ADDRESS` | `0x27` |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | Optional pair; enables detection-state notifications |

For access beyond a trusted LAN, use an HTTPS reverse proxy or an SSH port forward. Keep credentials in the launch environment.

## Train the detector

Copy [`training/data.example.yaml`](training/data.example.yaml) to the root of your YOLO-format dataset as `data.yaml`. The file expects `train/images` and `valid/images`, with matching label directories. Keep the original class order `KoNgap`, `Mo`, `Ngap`, `Nham`. Runtime alerts use `Nham` (closed eyes) and `Ngap` (yawn).

```sh
python training/train.py --data /path/to/dataset/data.yaml --device cpu
```

Use `--device 0` on a machine with a compatible CUDA installation. Copy `runs/detect/drowsy_v1_safe/weights/best.pt` to `models/best.pt` or set `DROWSINESS_MODEL` to that checkpoint. The training data, pretrained group checkpoint and original camera footage are maintained separately.

## Repository layout

| Path | Contents |
| --- | --- |
| `main.py` | Camera capture, inference, alerts and Flask/Socket.IO server |
| `templates/index.html` | Vietnamese-language live dashboard |
| `training/` | Training script and dataset layout |
| `hardware/` | Proteus design and STL enclosure |

The project is a coursework prototype. Assess the recognition behavior with your own camera, lighting, mounting position and hardware before using it outside a lab.
