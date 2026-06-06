import csv
from io import BytesIO
from datetime import datetime

from flask import send_file
from openpyxl import Workbook
from openpyxl.styles import Font, Alignment, PatternFill, Border, Side

from history_logger import HISTORY_FILE, init_history_file


def export_history_to_excel():
    """
    Xuất toàn bộ lịch sử nhiệt độ - độ ẩm từ CSV ra file Excel.
    """

    init_history_file()

    wb = Workbook()
    ws = wb.active
    ws.title = "Lich su nhiet do"

    headers = [
        "STT",
        "Thời gian server",
        "POS",
        "Nhiệt độ (°C)",
        "Độ ẩm (%)",
        "Thời gian thiết bị",
        "Ngày thiết bị"
    ]

    ws.append(headers)

    with open(HISTORY_FILE, mode="r", newline="", encoding="utf-8") as file:
        reader = csv.DictReader(file)

        index = 1

        for row in reader:
            try:
                temperature = float(row.get("temperature", 0))
                humidity = float(row.get("humidity", 0))
            except ValueError:
                temperature = row.get("temperature", "")
                humidity = row.get("humidity", "")

            ws.append([
                index,
                row.get("server_datetime", ""),
                row.get("pos", ""),
                temperature,
                humidity,
                row.get("device_time", ""),
                row.get("device_date", "")
            ])

            index += 1

    header_fill = PatternFill(
        start_color="2563EB",
        end_color="2563EB",
        fill_type="solid"
    )

    header_font = Font(
        color="FFFFFF",
        bold=True
    )

    thin_border = Border(
        left=Side(style="thin"),
        right=Side(style="thin"),
        top=Side(style="thin"),
        bottom=Side(style="thin")
    )

    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = thin_border

    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.border = thin_border

    column_widths = {
        "A": 8,
        "B": 22,
        "C": 10,
        "D": 16,
        "E": 14,
        "F": 18,
        "G": 18
    }

    for col, width in column_widths.items():
        ws.column_dimensions[col].width = width

    ws.freeze_panes = "A2"

    output = BytesIO()
    wb.save(output)
    output.seek(0)

    filename = "lich_su_nhiet_do_do_am_{}.xlsx".format(
        datetime.now().strftime("%Y%m%d_%H%M%S")
    )

    return send_file(
        output,
        as_attachment=True,
        download_name=filename,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )