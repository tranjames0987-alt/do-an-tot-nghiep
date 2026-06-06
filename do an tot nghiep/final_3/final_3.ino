#include <Arduino.h>
#include <U8g2lib.h>
#include <SPI.h>
#include <Wire.h>
#include "Adafruit_SHT31.h"
#include <EEPROM.h>

Adafruit_SHT31 sht30 = Adafruit_SHT31();

float temperature = 0;
float humidity = 0;

// EEPROM
const int POS_ADDR = 0;

int room = 1;

// Thời gian cập nhật
#define LCD_INTERVAL  1000
#define SEND_INTERVAL 5000
#define ETH_TIMEOUT   20000

// LED cảnh báo (LOW = bật)
#define FAN_TEMP    A3   // Quạt bật khi nhiệt độ vượt ngưỡng TEMP_HIGH
#define LED_HUM     A2   // Đèn báo độ ẩm vượt ngưỡng (thấp hoặc cao)
#define BUZZER_HUM  A1   // Còi báo khi độ ẩm THẤP dưới ngưỡng HUM_LOW

// Ngưỡng cảnh báo
#define TEMP_LOW  22.0
#define TEMP_HIGH 28.0
#define HUM_LOW   40.0
#define HUM_HIGH  80.0

unsigned long lastSend = 0;
unsigned long lastResponse = 0;

bool ethOk = false;

// LCD ST7920
U8G2_ST7920_128X64_F_HW_SPI u8g2(U8G2_R0, /* CS=*/18, /* reset=*/10);

// Buffer
char posBuf[4];
char dataBuf[48];

// ======================================================
// Format POS thành 3 số
// ======================================================
void formatPos() {
  snprintf(posBuf, sizeof(posBuf), "%03d", room);
}

// ======================================================
// Lưu POS vào EEPROM
// ======================================================
void savePos() {
  EEPROM.write(POS_ADDR, (room >> 8) & 0xFF);
  EEPROM.write(POS_ADDR + 1, room & 0xFF);
}

// ======================================================
// Đọc POS từ EEPROM
// ======================================================
void loadPos() {
  int hi = EEPROM.read(POS_ADDR);
  int lo = EEPROM.read(POS_ADDR + 1);

  int val = (hi << 8) | lo;

  if (val <= 0 || val > 999) {
    room = 1;
    savePos();
  } else {
    room = val;
  }

  formatPos();
}

// ======================================================
// Parse lệnh pos=xxx
// Ví dụ nhập Serial Monitor: pos=005
// ======================================================
bool parsePosCommand(char *buf) {
  if (strncmp(buf, "pos=", 4) == 0) {
    int val = atoi(buf + 4);

    if (val > 0 && val <= 999) {
      room = val;

      savePos();
      formatPos();

      Serial.print(F("POS updated: "));
      Serial.println(posBuf);
    }

    return true;
  }

  return false;
}

// ======================================================
// Đọc phản hồi từ EP20 / Server
// Server Python gửi về: OK
// ======================================================
void checkSerial1Command() {
  static char buf[32];
  static uint8_t idx = 0;

  while (Serial1.available()) {
    char c = Serial1.read();

    if (c == '\n' || c == '\r') {
      if (idx > 0) {
        buf[idx] = '\0';

        lastResponse = millis();
        ethOk = true;

        if (!parsePosCommand(buf)) {
          Serial.print(F("SVR: "));
          Serial.println(buf);
        }
      }

      idx = 0;
    }

    else if (idx < sizeof(buf) - 1) {
      buf[idx++] = c;
    }
  }
}

// ======================================================
// Đọc lệnh từ Serial Monitor USB
// ======================================================
void checkSerialCommand() {
  static char buf[32];
  static uint8_t idx = 0;

  while (Serial.available()) {
    char c = Serial.read();

    if (c == '\n' || c == '\r') {
      if (idx > 0) {
        buf[idx] = '\0';
        parsePosCommand(buf);
      }

      idx = 0;
    }

    else if (idx < sizeof(buf) - 1) {
      buf[idx++] = c;
    }
  }
}

// ======================================================
// SETUP
// ======================================================
void setup(void) {
  delay(2000);

  u8g2.begin();

  // Serial debug USB
  Serial.begin(9600);

  // Serial1 nối Eport Pro-EP20
  // EP20 cũng phải cấu hình UART 115200, 8N1
  Serial1.begin(115200);

  // SHT30
  sht30.begin(0x44);

  // Quạt + LED + Còi
  pinMode(FAN_TEMP,   OUTPUT);
  pinMode(LED_HUM,    OUTPUT);
  pinMode(BUZZER_HUM, OUTPUT);

  digitalWrite(FAN_TEMP,   HIGH); // Tắt quạt khi khởi động
  digitalWrite(LED_HUM,    HIGH);
  digitalWrite(BUZZER_HUM, HIGH); // Tắt còi khi khởi động

  // EEPROM
  loadPos();

  Serial.print(F("POS: "));
  Serial.println(posBuf);
}

// ======================================================
// LOOP
// ======================================================
void loop(void) {
  checkSerial1Command();
  checkSerialCommand();

  if (ethOk && millis() - lastResponse > ETH_TIMEOUT) {
    ethOk = false;
  }

  // Đọc cảm biến
  float t = sht30.readTemperature();
  float h = sht30.readHumidity();

  temperature = isnan(t) ? 0 : t;
  humidity = isnan(h) ? 0 : h;

  int tempInt = (int)(temperature * 10);
  int humInt = (int)(humidity * 10);

  // ======================================================
  // LED cảnh báo
  // ======================================================

  // Quạt A1: chỉ bật khi nhiệt độ vượt ngưỡng TEMP_HIGH
  digitalWrite(
    FAN_TEMP,
    (temperature > TEMP_HIGH)
      ? LOW   // Bật quạt
      : HIGH  // Tắt quạt
  );

  // LED độ ẩm: bật khi ngoài khoảng [HUM_LOW, HUM_HIGH]
  digitalWrite(
    LED_HUM,
    (humidity < HUM_LOW || humidity > HUM_HIGH)
      ? LOW
      : HIGH
  );

  // Còi A3: chỉ bật khi độ ẩm THẤP hơn ngưỡng HUM_LOW
  digitalWrite(
    BUZZER_HUM,
    (humidity > HUM_LOW)
      ? LOW   // Bật còi (kích mức LOW)
      : HIGH  // Tắt còi
  );

  // ======================================================
  // Gửi dữ liệu qua EP20 bằng Serial1
  // ======================================================

  if (millis() - lastSend >= SEND_INTERVAL) {
    lastSend = millis();

    if (temperature > 0) {
      snprintf(
        dataBuf,
        sizeof(dataBuf),
        "P%s,%d.%d,%d.%d,00:00,2025-01-01",
        posBuf,
        tempInt / 10,
        abs(tempInt % 10),
        humInt / 10,
        abs(humInt % 10)
      );

      // Gửi thật sang EP20
      Serial1.println(dataBuf);

      // In ra Serial Monitor để kiểm tra
      Serial.println(dataBuf);
    }

    else {
      Serial.println(F("Skip: temp<0"));
    }
  }

  // ======================================================
  // LCD
  // ======================================================

  u8g2.clearBuffer();

  // Khung ngoài
  u8g2.drawFrame(0, 0, 128, 64);

  // Line dọc
  u8g2.drawLine(44, 0, 44, 64);

  // Line ngang trái
  u8g2.drawLine(0, 28, 44, 28);

  // Line ngang phải
  u8g2.drawLine(44, 32, 128, 32);

  // ======================================================
  // Nhiệt độ - Độ ẩm
  // ======================================================

  u8g2.setFont(u8g2_font_osb21_tn);

  u8g2.setCursor(46, 26);
  u8g2.print(temperature, 1);

  u8g2.setCursor(46, 58);
  u8g2.print(humidity, 1);

  // ======================================================
  // Temp Hum
  // ======================================================

  u8g2.setFont(u8g2_font_finderskeepers_tf);

  u8g2.setCursor(103, 13);
  u8g2.print("Temp");

  u8g2.setCursor(110, 24);
  u8g2.print("o");

  u8g2.setCursor(115, 27);
  u8g2.print("C");

  u8g2.setCursor(105, 45);
  u8g2.print("Hum");

  u8g2.setCursor(111, 59);
  u8g2.print("%");

  // ======================================================
  // POS
  // ======================================================

  u8g2.setCursor(12, 11);
  u8g2.print("POS");

  u8g2.setFont(u8g2_font_7x13B_tf);

  u8g2.setCursor(11, 24);
  u8g2.print(posBuf);

  // Gạch chân
  u8g2.drawLine(105, 16, 122, 16);
  u8g2.drawLine(105, 48, 122, 48);

  // ======================================================
  // Server Status
  // ======================================================

  u8g2.setFont(u8g2_font_finderskeepers_tf);

  u8g2.setCursor(5, 43);

  u8g2.print(
    ethOk
      ? "SVR: OK"
      : "SVR: NG"
  );

  // ======================================================
  // Hiển thị LCD
  // ======================================================

  u8g2.sendBuffer();

  delay(LCD_INTERVAL);
}