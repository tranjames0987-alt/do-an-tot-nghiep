import csv
import os
import threading
import time
from datetime import datetime

# ======================================================
# CẤU HÌNH LƯU LỊCH SỬ
# ======================================================
HISTORY_DIR = "history_data"
HISTORY_FILE = os.path.join(HISTORY_DIR, "temperature_history.csv")

# 5 giây lưu 1 lần
SAVE_INTERVAL_SECONDS = 30

CSV_HEADER = [
    "server_datetime",
    "pos",
    "temperature",
    "humidity",
    "device_time",
    "device_date"
]

_last_save_time = 0
_lock = threading.Lock()


def init_history_file():
    """
    Tạo thư mục và file CSV nếu chưa có.
    Nếu file CSV sai header thì tạo lại.
    """

    os.makedirs(HISTORY_DIR, exist_ok=True)

    need_create = False

    if not os.path.exists(HISTORY_FILE):
        need_create = True
    else:
        try:
            with open(HISTORY_FILE, mode="r", newline="", encoding="utf-8") as file:
                first_line = file.readline().strip()

            expected_header = ",".join(CSV_HEADER)

            if first_line != expected_header:
                need_create = True

        except Exception:
            need_create = True

    if need_create:
        with open(HISTORY_FILE, mode="w", newline="", encoding="utf-8") as file:
            writer = csv.writer(file)
            writer.writerow(CSV_HEADER)

        print("Created history file:", HISTORY_FILE)


def save_history_if_needed(data):
    """
    Lưu lịch sử mỗi 5 giây/lần khi dữ liệu ONLINE.
    """

    global _last_save_time

    if not data:
        return False

    if data.get("status") != "ONLINE":
        return False

    try:
        temperature = float(data.get("temperature", 0))
        humidity = float(data.get("humidity", 0))
    except ValueError:
        return False

    current_time = time.time()

    with _lock:
        if current_time - _last_save_time < SAVE_INTERVAL_SECONDS:
            return False

        init_history_file()

        with open(HISTORY_FILE, mode="a", newline="", encoding="utf-8") as file:
            writer = csv.writer(file)
            writer.writerow([
                datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                data.get("pos", "---"),
                temperature,
                humidity,
                data.get("device_time", "--:--"),
                data.get("device_date", "----/--/--")
            ])

        _last_save_time = current_time

        print("Saved history:", data)

        return True


def get_history_records(limit=15):
    """
    Đọc dữ liệu lịch sử từ CSV.
    Mặc định lấy 15 bản ghi mới nhất để hiển thị biểu đồ.
    """

    init_history_file()

    records = []

    with open(HISTORY_FILE, mode="r", newline="", encoding="utf-8") as file:
        reader = csv.DictReader(file)

        for row in reader:
            try:
                records.append({
                    "server_datetime": row["server_datetime"],
                    "pos": row["pos"],
                    "temperature": float(row["temperature"]),
                    "humidity": float(row["humidity"]),
                    "device_time": row["device_time"],
                    "device_date": row["device_date"]
                })
            except (ValueError, KeyError):
                continue

    return records[-limit:]


def get_history_count():
    """
    Đếm tổng số bản ghi lịch sử trong file CSV.
    """

    init_history_file()

    count = 0

    with open(HISTORY_FILE, mode="r", newline="", encoding="utf-8") as file:
        reader = csv.DictReader(file)

        for _ in reader:
            count += 1

    return count