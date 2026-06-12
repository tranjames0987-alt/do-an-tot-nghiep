from flask import Flask, render_template, request, jsonify
from datetime import datetime
import socket
import threading
import requests as http_requests
import time

from history_logger import (
    init_history_file,
    save_history_if_needed,
    get_history_records,
    get_history_count
)

from excel_exporter import export_history_to_excel

app = Flask(__name__)

# ======================================================
# CẤU HÌNH TELEGRAM
# ======================================================
TELEGRAM_BOT_TOKEN = "8821278551:AAH9H7rvA3l8rV0swFOld2FLx3Ng6q6LRew"
TELEGRAM_CHAT_ID   = "8282154801"
# Ngưỡng cảnh báo
TEMP_HIGH = 28.0
TEMP_LOW  = 22.0
HUM_HIGH  = 60.0
HUM_LOW   = 40.0

# Chống spam: mỗi loại cảnh báo chỉ gửi 1 lần / 5 phút
ALERT_COOLDOWN = 300  # giây
_last_alert_time = {
    "temp_high":    0,
    "temp_low":     0,
    "hum_high":     0,
    "hum_low":      0,
    "disconnected": 0,
}


def send_telegram(message: str):
    """Gửi tin nhắn Telegram, chạy trên thread riêng để không block server."""
    def _send():
        try:
            url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
            http_requests.post(url, json={
                "chat_id": TELEGRAM_CHAT_ID,
                "text": message,
                "parse_mode": "HTML"
            }, timeout=10)
            print(f"[TELEGRAM] Đã gửi: {message[:60]}...")
        except Exception as e:
            print(f"[TELEGRAM] Lỗi gửi: {e}")

    threading.Thread(target=_send, daemon=True).start()


def check_and_alert(data: dict):
    """Kiểm tra ngưỡng và gửi cảnh báo Telegram nếu cần."""
    now = time.time()

    try:
        temp = float(data.get("temperature", 0))
        hum  = float(data.get("humidity",    0))
        pos  = data.get("pos", "---")
    except ValueError:
        return

    # Nhiệt độ cao
    if temp > TEMP_HIGH and now - _last_alert_time["temp_high"] > ALERT_COOLDOWN:
        _last_alert_time["temp_high"] = now
        send_telegram(
            f"🌡️ <b>CẢNH BÁO NHIỆT ĐỘ CAO</b>\n"
            f"📍 POS: {pos}\n"
            f"🔴 Nhiệt độ: <b>{temp}°C</b> (ngưỡng {TEMP_HIGH}°C)\n"
            f"💧 Độ ẩm: {hum}%\n"
            f"🕐 {datetime.now().strftime('%H:%M:%S %d/%m/%Y')}"
        )

    # Nhiệt độ thấp
    if temp < TEMP_LOW and temp > 0 and now - _last_alert_time["temp_low"] > ALERT_COOLDOWN:
        _last_alert_time["temp_low"] = now
        send_telegram(
            f"🌡️ <b>CẢNH BÁO NHIỆT ĐỘ THẤP</b>\n"
            f"📍 POS: {pos}\n"
            f"🔵 Nhiệt độ: <b>{temp}°C</b> (ngưỡng {TEMP_LOW}°C)\n"
            f"💧 Độ ẩm: {hum}%\n"
            f"🕐 {datetime.now().strftime('%H:%M:%S %d/%m/%Y')}"
        )

    # Độ ẩm cao
    if hum > HUM_HIGH and now - _last_alert_time["hum_high"] > ALERT_COOLDOWN:
        _last_alert_time["hum_high"] = now
        send_telegram(
            f"💧 <b>CẢNH BÁO ĐỘ ẨM CAO</b>\n"
            f"📍 POS: {pos}\n"
            f"🔴 Độ ẩm: <b>{hum}%</b> (ngưỡng {HUM_HIGH}%)\n"
            f"🌡️ Nhiệt độ: {temp}°C\n"
            f"🕐 {datetime.now().strftime('%H:%M:%S %d/%m/%Y')}"
        )

    # Độ ẩm thấp
    if hum < HUM_LOW and hum > 0 and now - _last_alert_time["hum_low"] > ALERT_COOLDOWN:
        _last_alert_time["hum_low"] = now
        send_telegram(
            f"💧 <b>CẢNH BÁO ĐỘ ẨM THẤP</b>\n"
            f"📍 POS: {pos}\n"
            f"🔵 Độ ẩm: <b>{hum}%</b> (ngưỡng {HUM_LOW}%)\n"
            f"🌡️ Nhiệt độ: {temp}°C\n"
            f"🕐 {datetime.now().strftime('%H:%M:%S %d/%m/%Y')}"
        )


def alert_disconnected():
    """Gửi cảnh báo mất kết nối thiết bị."""
    now = time.time()
    if now - _last_alert_time["disconnected"] > ALERT_COOLDOWN:
        _last_alert_time["disconnected"] = now
        send_telegram(
            f"🔌 <b>THIẾT BỊ MẤT KẾT NỐI</b>\n"
            f"⚠️ EP20 đã ngắt kết nối khỏi server\n"
            f"🕐 {datetime.now().strftime('%H:%M:%S %d/%m/%Y')}"
        )


# ======================================================
# TCP SERVER NHẬN DỮ LIỆU TỪ EP20
# ======================================================
TCP_HOST = "0.0.0.0"
TCP_PORT = 9000

latest_data = {
    "pos": "---",
    "temperature": "--",
    "humidity": "--",
    "device_time": "--:--",
    "device_date": "----/--/--",
    "server_time": "--:--:--",
    "status": "NO DATA"
}

# ======================================================
# Trạng thái điều khiển quạt + còi
# mode: "auto" | "manual"
# fan:    True = bật, False = tắt  (hiệu lực khi mode == "manual")
# buzzer: True = bật, False = tắt  (hiệu lực khi mode == "manual")
# ======================================================
control_state = {
    "mode":   "auto",
    "fan":    False,
    "buzzer": False
}

# Socket client hiện tại (để gửi lệnh về Arduino)
current_client = None
client_lock = threading.Lock()


# ======================================================
# Gửi lệnh điều khiển tới Arduino qua socket hiện tại
# ======================================================
def send_command_to_arduino(cmd: str):
    """Gửi lệnh dạng chuỗi kết thúc bằng \\n tới Arduino."""
    global current_client
    with client_lock:
        if current_client is not None:
            try:
                current_client.sendall((cmd + "\n").encode("utf-8"))
                print(f"[CMD→Arduino] {cmd}")
                return True
            except OSError as e:
                print(f"[CMD→Arduino] Lỗi gửi lệnh: {e}")
    return False


# ======================================================
# Parse dữ liệu dạng:
# P001,30.4,86.5,00:00,2025-01-01
# ======================================================
def parse_sensor_data(raw_data):
    raw_data = raw_data.strip()

    if not raw_data.startswith("P"):
        return None

    parts = raw_data.split(",")

    if len(parts) < 3:
        return None

    pos_raw     = parts[0]
    temperature = parts[1]
    humidity    = parts[2]

    device_time = parts[3] if len(parts) >= 4 else "--:--"
    device_date = parts[4] if len(parts) >= 5 else "----/--/--"

    pos = pos_raw[1:] if pos_raw.startswith("P") else pos_raw

    return {
        "pos":         pos,
        "temperature": temperature,
        "humidity":    humidity,
        "device_time": device_time,
        "device_date": device_date,
        "server_time": datetime.now().strftime("%H:%M:%S"),
        "status":      "ONLINE"
    }


# ======================================================
# TCP server nhận dữ liệu từ EP20
# ======================================================
def tcp_server():
    global latest_data, current_client

    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind((TCP_HOST, TCP_PORT))
    server.listen(5)

    print(f"TCP server listening on port {TCP_PORT}")

    while True:
        client, addr = server.accept()
        print("EP20 connected:", addr)

        with client_lock:
            current_client = client

        buffer = ""

        try:
            while True:
                data = client.recv(1024)

                if not data:
                    print("EP20 disconnected:", addr)

                    if latest_data["status"] != "ONLINE":
                        latest_data["status"] = "DISCONNECTED"

                    break

                text = data.decode("utf-8", errors="ignore")
                buffer += text

                while "\n" in buffer:
                    line, buffer = buffer.split("\n", 1)
                    line = line.strip()

                    if line:
                        print("EP20 DATA:", line)

                        parsed = parse_sensor_data(line)

                        if parsed is not None:
                            latest_data = parsed
                            print("Updated:", latest_data)

                            # Lưu lịch sử mỗi 5 giây/lần
                            save_history_if_needed(latest_data)

                            # Kiểm tra và gửi cảnh báo Telegram
                            check_and_alert(latest_data)

                            # Phản hồi: gửi lệnh điều khiển xuống Arduino
                            try:
                                if control_state["mode"] == "manual":
                                    fan_cmd    = "fan=on"    if control_state["fan"]    else "fan=off"
                                    buzzer_cmd = "buzzer=on" if control_state["buzzer"] else "buzzer=off"
                                    client.sendall((fan_cmd    + "\n").encode("utf-8"))
                                    client.sendall((buzzer_cmd + "\n").encode("utf-8"))
                                else:
                                    client.sendall(b"mode=auto\n")
                            except OSError:
                                pass

        except ConnectionResetError:
            print("EP20 connection reset:", addr)
            latest_data["status"] = "DISCONNECTED"
            alert_disconnected()

        except Exception as e:
            print("TCP disconnected/error:", e)
            latest_data["status"] = "DISCONNECTED"
            alert_disconnected()

        finally:
            with client_lock:
                current_client = None
            client.close()


# ======================================================
# Web routes
# ======================================================
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/update", methods=["GET", "POST"])
def update_data():
    """
    Route test thủ công:
    http://192.168.1.6:5000/update?data=P001,30.5,85.5,00:00,2025-01-01
    """

    global latest_data

    if request.method == "GET":
        raw_data = request.args.get("data", "")
    else:
        raw_data = request.get_data(as_text=True)

    if not raw_data:
        return jsonify({
            "ok": False,
            "message": "No data received"
        }), 400

    parsed = parse_sensor_data(raw_data)

    if parsed is None:
        return jsonify({
            "ok": False,
            "message": "Invalid data format",
            "raw": raw_data
        }), 400

    latest_data = parsed

    save_history_if_needed(latest_data)

    print("HTTP Received:", latest_data)

    return jsonify({
        "ok": True,
        "data": latest_data
    })


@app.route("/api/latest")
def api_latest():
    response = jsonify(latest_data)
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"]        = "no-cache"
    response.headers["Expires"]       = "0"
    return response


@app.route("/api/history")
def api_history():
    """
    API trả về:
    - total: tổng số bản ghi lịch sử
    - records: 15 bản ghi mới nhất để vẽ biểu đồ
    """

    data = {
        "total":   get_history_count(),
        "records": get_history_records(limit=15)
    }

    response = jsonify(data)
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"]        = "no-cache"
    response.headers["Expires"]       = "0"

    return response


# ======================================================
# API điều khiển chế độ Auto / Manual
# ======================================================
@app.route("/api/control", methods=["GET"])
def api_control_get():
    """Trả về trạng thái điều khiển hiện tại."""
    return jsonify(control_state)


@app.route("/api/control/mode", methods=["POST"])
def api_control_mode():
    """
    Chuyển chế độ Auto / Manual.
    Body JSON: { "mode": "auto" } hoặc { "mode": "manual" }
    """
    data = request.get_json(silent=True) or {}
    mode = data.get("mode", "").lower()

    if mode not in ("auto", "manual"):
        return jsonify({"ok": False, "message": "mode phải là 'auto' hoặc 'manual'"}), 400

    control_state["mode"] = mode

    # Gửi lệnh ngay cho Arduino
    if mode == "auto":
        send_command_to_arduino("mode=auto")
    else:
        fan_cmd    = "fan=on"    if control_state["fan"]    else "fan=off"
        buzzer_cmd = "buzzer=on" if control_state["buzzer"] else "buzzer=off"
        send_command_to_arduino(fan_cmd)
        send_command_to_arduino(buzzer_cmd)

    print(f"[CONTROL] Mode → {mode}")
    return jsonify({"ok": True, "control": control_state})


@app.route("/api/control/fan", methods=["POST"])
def api_control_fan():
    """
    Bật / tắt quạt thủ công (chỉ có tác dụng khi mode == 'manual').
    Body JSON: { "fan": true } hoặc { "fan": false }
    """
    data = request.get_json(silent=True) or {}

    if "fan" not in data:
        return jsonify({"ok": False, "message": "Thiếu trường 'fan'"}), 400

    if control_state["mode"] != "manual":
        return jsonify({"ok": False, "message": "Chỉ có thể điều khiển quạt khi ở chế độ Manual"}), 400

    control_state["fan"] = bool(data["fan"])

    fan_cmd = "fan=on" if control_state["fan"] else "fan=off"
    send_command_to_arduino(fan_cmd)

    print(f"[CONTROL] Fan → {'ON' if control_state['fan'] else 'OFF'}")
    return jsonify({"ok": True, "control": control_state})


@app.route("/api/control/buzzer", methods=["POST"])
def api_control_buzzer():
    """
    Bật / tắt còi thủ công (chỉ có tác dụng khi mode == 'manual').
    Body JSON: { "buzzer": true } hoặc { "buzzer": false }
    """
    data = request.get_json(silent=True) or {}

    if "buzzer" not in data:
        return jsonify({"ok": False, "message": "Thiếu trường 'buzzer'"}), 400

    if control_state["mode"] != "manual":
        return jsonify({"ok": False, "message": "Chỉ có thể điều khiển còi khi ở chế độ Manual"}), 400

    control_state["buzzer"] = bool(data["buzzer"])

    buzzer_cmd = "buzzer=on" if control_state["buzzer"] else "buzzer=off"
    send_command_to_arduino(buzzer_cmd)

    print(f"[CONTROL] Buzzer → {'ON' if control_state['buzzer'] else 'OFF'}")
    return jsonify({"ok": True, "control": control_state})


@app.route("/export-excel")
def export_excel():
    return export_history_to_excel()


# ======================================================
# MAIN
# ======================================================
if __name__ == "__main__":
    init_history_file()

    tcp_thread = threading.Thread(target=tcp_server, daemon=True)
    tcp_thread.start()

    print("Flask server is starting...")
    app.run(host="0.0.0.0", port=5000, debug=True, use_reloader=False)
