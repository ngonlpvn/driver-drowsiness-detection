#!/usr/bin/env python3
"""Raspberry Pi dashboard and real-time drowsiness monitor (IUH, Group 4)."""

import os
import secrets
import threading
import time
from collections import deque
from pathlib import Path

import requests
from flask import Flask, Response, render_template, request, session
from flask_socketio import SocketIO

ROOT = Path(__file__).resolve().parent
MODEL_PATH = Path(os.getenv("DROWSINESS_MODEL", str(ROOT / "models" / "best.pt"))).expanduser()
HOST = os.getenv("DROWSINESS_HOST", "127.0.0.1")
PORT = int(os.getenv("DROWSINESS_PORT", "5000"))
BUZZER_PIN = int(os.getenv("DROWSINESS_BUZZER_BCM", "17"))
LCD_ADDRESS = int(os.getenv("DROWSINESS_LCD_ADDRESS", "0x27"), 0)
TELEGRAM_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()
DASHBOARD_USER = os.getenv("DROWSINESS_DASHBOARD_USER", "dashboard")
DASHBOARD_PASSWORD = os.getenv("DROWSINESS_DASHBOARD_PASSWORD", "")

app = Flask(__name__)
app.config["SECRET_KEY"] = secrets.token_hex(32)
socketio = SocketIO(app, async_mode="threading")

output_frame = None
frame_ready = threading.Condition()
stop_requested = threading.Event()
lcd = None


def credentials_match():
    auth = request.authorization
    return (
        auth is not None
        and auth.type == "basic"
        and secrets.compare_digest((auth.username or "").encode(), DASHBOARD_USER.encode())
        and secrets.compare_digest((auth.password or "").encode(), DASHBOARD_PASSWORD.encode())
    )


@app.before_request
def protect_dashboard():
    if DASHBOARD_PASSWORD:
        if not credentials_match():
            return Response(
                "Dashboard authentication required.",
                status=401,
                headers={"WWW-Authenticate": 'Basic realm="Driver Monitor", charset="UTF-8"'},
            )
        session["dashboard_authenticated"] = True


@socketio.on("connect")
def authorize_socket(auth=None):
    if DASHBOARD_PASSWORD and not (session.get("dashboard_authenticated") or credentials_match()):
        return False


def send_telegram_msg(text):
    try:
        response = requests.post(
            f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage",
            data={"chat_id": TELEGRAM_CHAT_ID, "text": text},
            timeout=5,
        )
        response.raise_for_status()
    except requests.RequestException:
        # Do not log exception URLs because Telegram embeds the token in the URL.
        print("Không gửi được cảnh báo Telegram.")


CLASS_YAWN    = "Ngap"
CLASS_EYE_CLS = "Nham"
CONF_TH  = 0.25
IOU_TH   = 0.5
MIN_AREA = 900
INFER_INTERVAL = 0.75

WIN        = 6
REQ_CLOSED = 0.5
REQ_YAWN   = 0.3
q_closed = deque(maxlen=WIN)
q_yawn   = deque(maxlen=WIN)

KEEP_PER_CLASS        = True
KEEP_SINGLE_PER_FRAME = False
CROSS_CLASS_IOU_SUPP  = 0.6

last_lcd_text = "AN TOAN"
last_infer_time = 0.0
last_alert = "An Toàn"
last_boxes = {}
prev_frame_time = time.monotonic()
SNOOZE_DURATION = 60.0
snooze_active = False
snooze_end_time = 0.0

# ===============================
# 🔧 HÀM PHỤ
# ===============================
def set_lcd(text: str):
    global last_lcd_text
    if lcd and text != last_lcd_text:
        lcd.clear()
        lcd.write_string(text)
        last_lcd_text = text

def iou_xyxy(a, b):
    ax1, ay1, ax2, ay2 = a; bx1, by1, bx2, by2 = b
    inter_x1, inter_y1 = max(ax1, bx1), max(ay1, by1)
    inter_x2, inter_y2 = min(ax2, bx2), min(ay2, by2)
    iw, ih = max(0, inter_x2 - inter_x1), max(0, inter_y2 - inter_y1)
    inter = iw * ih
    aa = max(0, ax2 - ax1) * max(0, ay2 - ay1)
    bb = max(0, bx2 - bx1) * max(0, by2 - by1)
    union = aa + bb - inter + 1e-12
    return inter / union

def select_compact_boxes(r0):
    boxes = r0.boxes
    if boxes is None or boxes.cls is None or boxes.cls.numel() == 0: return {}
    xyxy = boxes.xyxy.cpu().numpy(); cls = boxes.cls.cpu().numpy().astype(int); conf = boxes.conf.cpu().numpy()
    cand = []
    for (x1,y1,x2,y2), c, s in zip(xyxy, cls, conf):
        if s < CONF_TH: continue
        if (x2 - x1) * (y2 - y1) < MIN_AREA: continue
        cand.append((model.names[c], float(s), (int(x1), int(y1), int(x2), int(y2))))
    if not cand: return {}
    cand.sort(key=lambda x: x[1], reverse=True)
    if KEEP_SINGLE_PER_FRAME:
        n, s, b = cand[0]; return {n: (s, b)}
    items = cand
    if KEEP_PER_CLASS:
        best_per_class = {}
        for n, s, b in cand:
            if n not in best_per_class or s > best_per_class[n][0]:
                best_per_class[n] = (s, b)
        items = sorted([(n, sc, bx) for n, (sc, bx) in best_per_class.items()], key=lambda x: x[1], reverse=True)
    kept = []
    for n, s, b in items:
        ok = True
        for _, s2, b2 in kept:
            if iou_xyxy(b, b2) >= CROSS_CLASS_IOU_SUPP:
                ok = False; break
        if ok: kept.append((n, s, b))
    return {n: (s, b) for n, s, b in kept}

# ===============================
# 🚀 LUỒNG LOGIC (Background Thread)
# ===============================
def detection_thread():
    global last_infer_time, last_alert, last_boxes, prev_frame_time
    global q_closed, q_yawn, snooze_active, snooze_end_time, output_frame

    last_sent_status = "An Toàn"

    print("Dang warm-up model...")
    try:
        _dummy_rgb = picam2.capture_array()
        _ = model.predict(source=_dummy_rgb, imgsz=320, conf=CONF_TH, iou=IOU_TH, device="cpu", verbose=False)
        print("Warm-up xong!")
    except Exception as e:
        print(f"Lỗi Warm-up (có thể bỏ qua nếu chạy lần sau): {e}")

    # Set LCD ban đầu
    if lcd:
        lcd.clear(); lcd.write_string("HE THONG SAN SANG")
        time.sleep(1)
        lcd.clear(); lcd.write_string("AN TOAN")

    while not stop_requested.is_set():
        try:
            frame_rgb = picam2.capture_array()
            now = time.monotonic()
            time_diff = now - prev_frame_time
            fps = 1 / (time_diff + 1e-6)
            prev_frame_time = now

            vis = frame_rgb.copy()

            # Logic Snooze
            if snooze_active and now > snooze_end_time:
                snooze_active = False
                print("SNOOZE het han!")

            alert_text = "An Toàn"
            current_eye_count = 0
            current_mouth_count = 0

            if not snooze_active:
                if now - last_infer_time >= INFER_INTERVAL:
                    last_infer_time = now
                    results = model.predict(source=frame_rgb, imgsz=320, conf=CONF_TH, iou=IOU_TH, device="cpu", verbose=False)
                    r0 = results[0]
                    best = select_compact_boxes(r0)

                    q_closed.append(1 if CLASS_EYE_CLS in best else 0)
                    q_yawn.append(1   if CLASS_YAWN    in best else 0)

                    if len(q_closed) == WIN and (sum(q_closed) / WIN) >= REQ_CLOSED:
                        alert_text = "NguGat"
                    elif len(q_yawn) == WIN and (sum(q_yawn) / WIN) >= REQ_YAWN:
                        alert_text = "NGAP"

                    # --- LOGIC GỬI TELEGRAM ---
                    if alert_text != last_sent_status:
                        msg = None
                        if alert_text == "NguGat":
                            msg = "🚨 CẢNH BÁO ĐỎ: Tài xế đang NGỦ GẬT! 😴"
                        elif alert_text == "NGAP":
                            msg = "⚠️ CẢNH BÁO: Tài xế đang buồn ngủ (Ngáp) 🥱"
                        elif alert_text == "An Toàn" and last_sent_status != "An Toàn":
                            msg = "✅ Tình trạng đã ổn định (An Toàn)."

                        if msg:
                            print(f"ALERT: {msg}")
                            if TELEGRAM_TOKEN and TELEGRAM_CHAT_ID:
                                threading.Thread(
                                    target=send_telegram_msg, args=(msg,), daemon=True
                                ).start()

                        last_sent_status = alert_text

                    last_alert = alert_text
                    last_boxes = best

                alert_text = last_alert
                current_eye_count = sum(q_closed)
                current_mouth_count = sum(q_yawn)

                if alert_text != "An Toàn":
                    GPIO.output(BUZZER_PIN, GPIO.LOW)
                    set_lcd("CANH BAO: " + alert_text)
                    cv2.putText(vis, f"ALERT: {alert_text}", (16, 40), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0,0,255), 2)
                else:
                    GPIO.output(BUZZER_PIN, GPIO.HIGH)
                    set_lcd("AN TOAN")
                    cv2.putText(vis, "SAFE", (16, 40), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0,180,0), 2)

                for _, (x1, y1, x2, y2) in last_boxes.values():
                    cv2.rectangle(vis, (x1, y1), (x2, y2), (0, 255, 0), 2)
            else:
                alert_text = "Tam dung"
                GPIO.output(BUZZER_PIN, GPIO.HIGH)
                set_lcd("DA TAT BAO...")
                time_left = snooze_end_time - now
                cv2.putText(vis, f"SNOOZE: {time_left:.0f}s", (16, 80), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 255, 255), 2)

            cv2.putText(vis, f"FPS: {fps:.1f}", (500, 40), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 0, 0), 2)

            socketio.emit('update_stats', {
                'eyes': current_eye_count, 'mouth': current_mouth_count,
                'fps': fps, 'alert': alert_text
            })

            ok, encoded_image = cv2.imencode(".jpg", vis)
            if ok:
                with frame_ready:
                    output_frame = encoded_image.tobytes()
                    frame_ready.notify_all()

            socketio.sleep(0.01)

        except Exception as e:
            print(f"Lỗi trong vòng lặp chính: {e}")
            socketio.sleep(0.1)

# ===============================
# 🌐 WEB SERVER
# ===============================
@app.route('/')
def index():
    return render_template('index.html')

def generate_frames():
    previous = None
    while True:
        with frame_ready:
            frame_ready.wait_for(lambda: output_frame is not previous)
            previous = output_frame
        yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + previous + b"\r\n"


@app.route('/video_feed')
def video_feed():
    return Response(generate_frames(), mimetype='multipart/x-mixed-replace; boundary=frame')

# ===============================
# 🔌 SOCKET.IO
# ===============================
@socketio.on('snooze')
def handle_snooze():
    global snooze_active, snooze_end_time
    snooze_end_time = time.monotonic() + SNOOZE_DURATION
    snooze_active = True
    GPIO.output(BUZZER_PIN, GPIO.HIGH)
    print("WEB: Da nhan lenh SNOOZE")

@socketio.on('set_sensitivity')
def handle_sensitivity(level):
    global WIN, REQ_CLOSED, REQ_YAWN, q_closed, q_yawn
    if level not in ("1", "2", "3"):
        return
    if level == '1':
        WIN = 4; REQ_CLOSED = 0.5; REQ_YAWN = 0.5
    elif level == '3':
        WIN = 8; REQ_CLOSED = 0.5; REQ_YAWN = 0.5
    else:
        WIN = 6; REQ_CLOSED = 0.5; REQ_YAWN = 0.3
    q_closed = deque(maxlen=WIN)
    q_yawn = deque(maxlen=WIN)

def run():
    global cv2, GPIO, lcd, model, picam2

    if HOST not in ("127.0.0.1", "::1", "localhost") and not DASHBOARD_PASSWORD:
        raise SystemExit("Set DROWSINESS_DASHBOARD_PASSWORD before listening on the network.")
    if bool(TELEGRAM_TOKEN) != bool(TELEGRAM_CHAT_ID):
        raise SystemExit("Set both TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID, or leave both unset.")
    if not MODEL_PATH.is_file():
        raise SystemExit(f"Missing YOLO checkpoint at {MODEL_PATH}. See the README for model setup.")

    import cv2
    import RPi.GPIO as GPIO
    from picamera2 import Picamera2
    from RPLCD.i2c import CharLCD
    from ultralytics import YOLO

    model = YOLO(str(MODEL_PATH))
    required_labels = {CLASS_EYE_CLS, CLASS_YAWN}
    if not required_labels.issubset(model.names.values()):
        raise SystemExit("The checkpoint must recognize the Nham and Ngap classes.")

    GPIO.setmode(GPIO.BCM)
    GPIO.setup(BUZZER_PIN, GPIO.OUT, initial=GPIO.HIGH)
    picam2 = None
    worker = None
    try:
        try:
            lcd = CharLCD("PCF8574", LCD_ADDRESS)
            set_lcd("KHOI DONG...")
        except (OSError, ValueError) as error:
            print(f"LCD không khả dụng: {error}")
            lcd = None

        picam2 = Picamera2()
        picam2.configure(picam2.create_preview_configuration(
            main={"format": "RGB888", "size": (640, 480)}
        ))
        picam2.start()
        try:
            picam2.set_controls({"FrameDurationLimits": (33333, 33333)})
        except (RuntimeError, ValueError):
            pass
        time.sleep(1)

        stop_requested.clear()
        worker = socketio.start_background_task(detection_thread)
        socketio.run(app, host=HOST, port=PORT, debug=False, allow_unsafe_werkzeug=True)
    except KeyboardInterrupt:
        pass
    finally:
        stop_requested.set()
        if worker is not None:
            worker.join()
        GPIO.output(BUZZER_PIN, GPIO.HIGH)
        if picam2 is not None:
            picam2.close()
        if lcd is not None:
            lcd.close(clear=True)


if __name__ == "__main__":
    run()
