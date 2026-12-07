/*
 * Smart Assistance Wearable Belt untuk Tunanetra - ESP32 Main (Orkestrator)
 * =========================================================================
 * Mode Sensor (ubah USE_IR_OBSTACLE_SENSOR ke 1 hanya jika kembali ke Flying Fish IR):
 * - USE_IR_OBSTACLE_SENSOR = 0 (Default aktif: Ultrasonik HC-SR04 / JSN-SR04T):
 *   * TRIG = D18 (GPIO 18), ECHO = D19 (GPIO 19 via pembagi tegangan 1k + 2k ohm), interrupt 1 us.
 *   * Filter median/trimmed-mean 5 sampel, jarak deteksi 2.0 - 180.0 cm.
 * - USE_IR_OBSTACLE_SENSOR = 1 (Cadangan sensor halangan IR 2-LED di D18):
 *   * OUT = GPIO 18 (Active LOW).
 *
 * Alur Utama:
 * 1. Begitu sensor mendeteksi objek (2.0 - 180.0 cm), ESP32 Main SEGERA memicu ESP32-CAM via UART1 (TX1=26, RX1=27).
 * 2. Motor/buzzer pada D22 (GPIO 22, Active-HIGH) aktif penuh (3.3V) + ditahan 1.5 detik setelah hambatan
 *    hilang, HANYA jika HC-SR04 mendeteksi objek <= 180 cm DAN ESP32-CAM memverifikasi "obstacle" (conf >= 0.55).
 * 3. Serial Monitor diperbarui secara non-blocking setiap 500 ms.
 * 4. Telemetri dikirim ke EMQX tiap 3 detik (normal) dan otomatis instan saat objek terdeteksi.
 */

#include <Arduino.h>
#include <WiFi.h>
#include <WiFiClient.h>
#include <WiFiClientSecure.h>
#include <PubSubClient.h>
#include <ArduinoJson.h>
#include <TinyGPSPlus.h>
#include <esp_timer.h>
#include <driver/gpio.h>
#include "soc/soc.h"
#include "soc/rtc_cntl_reg.h"
#include <math.h>
#include <string.h>

#if __has_include("secrets.h")
  #include "secrets.h"
#else
  #include "secrets.example.h"
#endif

// Set 0 untuk sensor ultrasonik 4-pin HC-SR04 / JSN-SR04T di D18 (TRIG) & D19 (ECHO).
// Set 1 hanya jika memakai modul sensor halangan Flying Fish / FC-51 (OUT -> D18).
#define USE_IR_OBSTACLE_SENSOR 0

// Set 0 untuk Active HIGH (ON = HIGH / 3.3V mengeluarkan listrik di D22, OFF = LOW / 0V).
// Set 1 hanya jika memakai modul relay optocoupler Active LOW.
#define RELAY_ACTIVE_LOW 0

#if RELAY_ACTIVE_LOW
constexpr int RELAY_ON_LEVEL = LOW;
constexpr int RELAY_OFF_LEVEL = HIGH;
#else
constexpr int RELAY_ON_LEVEL = HIGH;
constexpr int RELAY_OFF_LEVEL = LOW;
#endif

// ---- Pinout Terkunci ESP32 Main ----
#if USE_IR_OBSTACLE_SENSOR
constexpr int IR_OUT_PIN = 18;  // Sambung ke pin OUT sensor 2-LED (Active LOW, VCC 3.3V)
#else
constexpr int TRIG_PIN = 18;    // Output trigger ultrasonik
constexpr int ECHO_PIN = 19;    // Input ECHO (wajib lewat pembagi tegangan 1k/2k ohm)
#endif

constexpr int GPS_RX_PIN = 16;  // Sambung ke TX NEO-6M
constexpr int GPS_TX_PIN = 17;  // Sambung ke RX NEO-6M
constexpr int CAM_TX_PIN = 26;  // Sambung ke RX (GPIO 13) ESP32-CAM
constexpr int CAM_RX_PIN = 27;  // Sambung ke TX (GPIO 14) ESP32-CAM
constexpr int VIB_PIN = 22;     // D22 (GPIO 22): Output penuh motor getar / IN1 relay
constexpr int ALWAYS_ON_PIN = 32;  // D32 (GPIO 32): Output always-on HIGH (GPIO 34-39 input-only di silikon ESP32)

// ---- Konstanta Fisik Sensor ----
#if USE_IR_OBSTACLE_SENSOR
constexpr float IR_DETECTED_DIST_CM = 30.0f;
constexpr float IR_CLEAR_DIST_CM = 400.0f;
constexpr unsigned long SENSOR_SAMPLE_INTERVAL_MS = 20UL;
#else
constexpr float AMBIENT_TEMP_C = 28.0f;
constexpr float SPEED_OF_SOUND_CM_PER_US = (331.3f + 0.606f * AMBIENT_TEMP_C) / 10000.0f;
constexpr float ULTRASONIC_MIN_CM = 2.0f;
constexpr float ULTRASONIC_MAX_CM = 400.0f;
constexpr float CLEAR_DIST_CM = 400.0f;
constexpr int64_t ULTRASONIC_MIN_PULSE_US = 115LL;
constexpr int64_t ULTRASONIC_MAX_PULSE_US = 23500LL;
constexpr int64_t ULTRASONIC_TIMEOUT_US = 26000LL;
constexpr unsigned long SENSOR_SAMPLE_INTERVAL_MS = 65UL;
#endif

// ---- Parameter Deteksi & Cadence ----
constexpr float DETECTION_MIN_CM = 2.0f;
constexpr float DETECTION_MAX_CM = 180.0f;
constexpr float CLOSE_RANGE_CM = 80.0f;
constexpr float CV_CONF_MIN = 0.55f;
constexpr unsigned long CAM_WARMUP_MS = 2500UL;
constexpr unsigned long EDGE_DEBOUNCE_MS = 250UL;
constexpr unsigned long EVENT_COOLDOWN_MS = 900UL;
constexpr unsigned long HEARTBEAT_INTERVAL_MS = 3000UL;
constexpr unsigned long CAM_UART_TIMEOUT_MS = 1200UL;
constexpr unsigned long CAM_RETRY_DELAY_MS = 120UL;
constexpr unsigned long SERIAL_MONITOR_INTERVAL_MS = 500UL;
constexpr unsigned long MQTT_RECONNECT_INTERVAL_MS = 10000UL;
constexpr unsigned long VIBRATE_AFTER_CLEAR_MS = 1500UL;

// ---- Driver Double Relay Module pada D22 (IN1) - Bebas Glitch Saat Boot ----
void setupHapticPwm() {
  // Tulis level OFF lebih dulu sebelum pinMode OUTPUT agar relay Active-LOW tidak klik saat boot
  digitalWrite(VIB_PIN, RELAY_OFF_LEVEL);
  pinMode(VIB_PIN, OUTPUT);
  gpio_set_drive_capability(static_cast<gpio_num_t>(VIB_PIN), GPIO_DRIVE_CAP_3);
  digitalWrite(VIB_PIN, RELAY_OFF_LEVEL);
}

void writeHapticFull(bool on) {
  digitalWrite(VIB_PIN, on ? RELAY_ON_LEVEL : RELAY_OFF_LEVEL);
}

// ---- Komunikasi Serial & Klien MQTT ----
HardwareSerial CamSerial(1);
HardwareSerial GpsSerial(2);
TinyGPSPlus gps;

#if EMQX_USE_TLS
WiFiClientSecure netClient;
#else
WiFiClient netClient;
#endif
PubSubClient mqttClient(netClient);

String topicTelemetry;
String topicStatus;

// ---- State Sensor ----
#if USE_IR_OBSTACLE_SENSOR
struct IrSensorFilter {
  static constexpr int WINDOW_SIZE = 3;
  int samples[WINDOW_SIZE] = {HIGH, HIGH, HIGH};
  int writeIdx = 0;
  int count = 0;
  int lastRawLevel = HIGH;
  bool detected = false;
  float smoothedCm = IR_CLEAR_DIST_CM;

  void pushSample(int level) {
    lastRawLevel = level;
    samples[writeIdx] = level;
    writeIdx = (writeIdx + 1) % WINDOW_SIZE;
    if (count < WINDOW_SIZE) {
      count++;
    }
    int lowCount = 0;
    for (int i = 0; i < count; i++) {
      if (samples[i] == LOW) {
        lowCount++;
      }
    }
    // Active LOW: LED kanan hijau menyala saat OUT == LOW (>= 2 dari 3 sampel)
    detected = (count >= 2 && lowCount >= 2);
    smoothedCm = detected ? IR_DETECTED_DIST_CM : IR_CLEAR_DIST_CM;
  }

  bool isReady() const {
    return count >= 2;
  }
} irFilter;
#else
portMUX_TYPE echoMux = portMUX_INITIALIZER_UNLOCKED;
volatile bool echoArmed = false;
volatile bool echoRiseSeen = false;
volatile bool echoDone = false;
volatile int64_t echoRiseUs = 0;
volatile int64_t echoPulseUs = 0;

void IRAM_ATTR onEchoChange() {
  int64_t nowUs = esp_timer_get_time();
  int level = gpio_get_level(static_cast<gpio_num_t>(ECHO_PIN));
  portENTER_CRITICAL_ISR(&echoMux);
  if (echoArmed && !echoDone) {
    if (level == 1) {
      echoRiseUs = nowUs;
      echoRiseSeen = true;
    } else if (echoRiseSeen && nowUs > echoRiseUs) {
      echoPulseUs = nowUs - echoRiseUs;
      echoDone = true;
    }
  }
  portEXIT_CRITICAL_ISR(&echoMux);
}

struct UltrasonicFilter {
  static constexpr int WINDOW_SIZE = 5;
  float samples[WINDOW_SIZE] = {0.0f};
  int writeIdx = 0;
  int count = 0;
  int consecutiveInvalid = 0;
  bool hasSmoothed = false;
  bool lastValid = false;
  float lastRawCm = CLEAR_DIST_CM;
  float smoothedCm = CLEAR_DIST_CM;

  void pushSample(float rawCm) {
    if (rawCm < 0.0f) {
      consecutiveInvalid++;
      if (consecutiveInvalid >= 3) {
        count = 0;
        writeIdx = 0;
        lastRawCm = CLEAR_DIST_CM;
        smoothedCm = CLEAR_DIST_CM;
        hasSmoothed = true;
        lastValid = false;
      }
      return;
    }

    consecutiveInvalid = 0;
    lastRawCm = rawCm;
    lastValid = true;
    samples[writeIdx] = rawCm;
    writeIdx = (writeIdx + 1) % WINDOW_SIZE;
    if (count < WINDOW_SIZE) {
      count++;
    }

    float sorted[WINDOW_SIZE];
    for (int i = 0; i < count; i++) {
      sorted[i] = samples[i];
    }
    for (int i = 1; i < count; i++) {
      float key = sorted[i];
      int j = i - 1;
      while (j >= 0 && sorted[j] > key) {
        sorted[j + 1] = sorted[j];
        j--;
      }
      sorted[j + 1] = key;
    }

    float median = (count % 2 == 0)
      ? 0.5f * (sorted[count / 2 - 1] + sorted[count / 2])
      : sorted[count / 2];
    float sumInliers = 0.0f;
    int inlierCount = 0;
    for (int i = 0; i < count; i++) {
      if (fabsf(sorted[i] - median) <= 20.0f) {
        sumInliers += sorted[i];
        inlierCount++;
      }
    }
    float trimmedMean = (inlierCount > 0) ? (sumInliers / static_cast<float>(inlierCount)) : median;

    if (!hasSmoothed || fabsf(trimmedMean - smoothedCm) >= 25.0f) {
      smoothedCm = trimmedMean;
    } else {
      smoothedCm = 0.65f * trimmedMean + 0.35f * smoothedCm;
    }
    hasSmoothed = true;
  }

  bool isReady() const {
    return hasSmoothed && (count >= 2 || consecutiveInvalid >= 3);
  }
} ultrasonicFilter;
#endif

// ---- State Global Non-Blocking ----
unsigned long seqCounter = 0;
unsigned long lastSampleMs = 0;
unsigned long lastSerialMonitorMs = 0;
unsigned long lastHeartbeatMs = 0;
unsigned long lastObjectEventMs = 0;
unsigned long lastEdgeTriggerMs = 0;
unsigned long lastMqttAttemptMs = 0;
bool prevObjectDetected = false;
int64_t latestEchoUs = -1;
String lastCvLabel = "init";
float lastCvConf = 0.0f;
bool lastCamOk = false;
String lastCamErr = "warmup";

struct HapticState {
  bool active = false;
  uint8_t targetDuty = 0;
  String pattern = "off";
  unsigned long onMs = 0;
  unsigned long offMs = 0;
  unsigned long lastToggleMs = 0;
  bool phaseOn = false;
  unsigned long holdUntilMs = 0;
} haptic;

// ---- Forward Declarations ----
void printSerialMonitorStatus(unsigned long now);

// ---- Helper Pump GPS & Haptic ----
void feedGps() {
  while (GpsSerial.available() > 0) {
    gps.encode(GpsSerial.read());
  }
}

void updateHapticLoop(unsigned long now) {
  if (!haptic.active) {
    writeHapticFull(false);
    return;
  }
  if (static_cast<long>(now - haptic.holdUntilMs) >= 0) {
    haptic.active = false;
    haptic.targetDuty = 0;
    haptic.pattern = "off";
    haptic.phaseOn = false;
    writeHapticFull(false);
    return;
  }
  // Getar penuh terus-menerus (100% HIGH) hingga 1,5 detik setelah hambatan hilang
  haptic.phaseOn = true;
  writeHapticFull(true);
}

void sampleFlyingFishIfDue(unsigned long now) {
#if USE_IR_OBSTACLE_SENSOR
  if (now - lastSampleMs >= SENSOR_SAMPLE_INTERVAL_MS) {
    lastSampleMs = now;
    irFilter.pushSample(digitalRead(IR_OUT_PIN));
  }
#else
  (void)now;
#endif
}

void pumpLiveTasks(unsigned long now) {
  feedGps();
  updateHapticLoop(now);
  sampleFlyingFishIfDue(now);
  if (now - lastSerialMonitorMs >= SERIAL_MONITOR_INTERVAL_MS) {
    lastSerialMonitorMs = now;
    printSerialMonitorStatus(now);
  }
}

void pumpBackground(unsigned long durationMs) {
  unsigned long startMs = millis();
  while (millis() - startMs < durationMs) {
    pumpLiveTasks(millis());
    delay(4);
  }
}

#if !USE_IR_OBSTACLE_SENSOR
float measureSingleUltrasonicCm(int64_t& outPulseUs) {
  outPulseUs = -1;

  unsigned long stuckStartMs = millis();
  while (gpio_get_level(static_cast<gpio_num_t>(ECHO_PIN)) == 1) {
    if (millis() - stuckStartMs >= 35UL) {
      outPulseUs = -2;  // ECHO macet HIGH (cek kabel ECHO / pembagi tegangan)
      return -1.0f;
    }
    feedGps();
    updateHapticLoop(millis());
    delayMicroseconds(200);
  }

  portENTER_CRITICAL(&echoMux);
  echoRiseSeen = false;
  echoDone = false;
  echoRiseUs = 0;
  echoPulseUs = 0;
  echoArmed = true;
  portEXIT_CRITICAL(&echoMux);

  digitalWrite(TRIG_PIN, LOW);
  delayMicroseconds(4);
  digitalWrite(TRIG_PIN, HIGH);
  delayMicroseconds(20);
  digitalWrite(TRIG_PIN, LOW);

  int64_t waitStartUs = esp_timer_get_time();
  bool done = false;
  int64_t pulseUs = 0;

  while ((esp_timer_get_time() - waitStartUs) < ULTRASONIC_TIMEOUT_US) {
    portENTER_CRITICAL(&echoMux);
    done = echoDone;
    pulseUs = echoPulseUs;
    portEXIT_CRITICAL(&echoMux);

    if (done) {
      break;
    }
    feedGps();
    updateHapticLoop(millis());
    delayMicroseconds(100);
  }

  portENTER_CRITICAL(&echoMux);
  echoArmed = false;
  done = echoDone;
  pulseUs = echoPulseUs;
  portEXIT_CRITICAL(&echoMux);

  if (!done || pulseUs < ULTRASONIC_MIN_PULSE_US || pulseUs > ULTRASONIC_MAX_PULSE_US) {
    return -1.0f;
  }

  float cm = static_cast<float>(pulseUs) * SPEED_OF_SOUND_CM_PER_US * 0.5f;
  if (cm < ULTRASONIC_MIN_CM || cm > ULTRASONIC_MAX_CM) {
    return -1.0f;
  }

  outPulseUs = pulseUs;
  return cm;
}
#endif

// ---- State Machine Motor Getar pada D22 (Penuh 100% + Tahan 1,5 Detik Setelah Hambatan Hilang) ----
void configureHapticFromPrediction(
  const String& label,
  float conf,
  float distCm,
  bool closeSensorActive,
  bool camOk,
  unsigned long now
) {
  if (closeSensorActive && camOk && label == "obstacle" && conf >= CV_CONF_MIN && distCm <= DETECTION_MAX_CM) {
    haptic.active = true;
    haptic.holdUntilMs = now + VIBRATE_AFTER_CLEAR_MS;
    haptic.targetDuty = 255;
    haptic.pattern = "continuous_full";
    haptic.onMs = VIBRATE_AFTER_CLEAR_MS;
    haptic.offMs = 0;
    haptic.phaseOn = true;
    haptic.lastToggleMs = now;
    writeHapticFull(true);
  } else if (haptic.active && static_cast<long>(now - haptic.holdUntilMs) < 0) {
    // Pertahankan getaran penuh hingga timer 1,5 detik pasca-hambatan habis
    writeHapticFull(true);
  } else {
    haptic.active = false;
    haptic.targetDuty = 0;
    haptic.pattern = "off";
    haptic.phaseOn = false;
    writeHapticFull(false);
  }
}

// ---- Koneksi WiFi & EMQX Non-Blocking ----
bool isMqttConfigured() {
  return strlen(EMQX_HOST) > 0 && strcmp(EMQX_HOST, "your-cluster.emqxsl.com") != 0;
}

void ensureConnectivity(unsigned long now) {
  if (!isMqttConfigured()) {
    return;
  }
  if (WiFi.status() != WL_CONNECTED) {
    if (now - lastMqttAttemptMs >= MQTT_RECONNECT_INTERVAL_MS) {
      lastMqttAttemptMs = now;
      Serial.printf("[WIFI] Not connected to '%s' (status=%d), retrying...\n", WIFI_SSID, static_cast<int>(WiFi.status()));
      WiFi.disconnect(false);
      WiFi.begin(WIFI_SSID, WIFI_PASS);
    }
    return;
  }
  if (mqttClient.connected()) {
    mqttClient.loop();
    return;
  }
  if (now - lastMqttAttemptMs < MQTT_RECONNECT_INTERVAL_MS) {
    return;
  }
  lastMqttAttemptMs = now;

  String clientId = String(DEVICE_ID) + "-main-" + String(random(1000, 9999));
  String lwtPayload = String("{\"device_id\":\"") + DEVICE_ID + "\",\"status\":\"offline\"}";

  bool ok = mqttClient.connect(
    clientId.c_str(),
    EMQX_USER,
    EMQX_PASS,
    topicStatus.c_str(),
    1,
    true,
    lwtPayload.c_str()
  );

  if (ok) {
    String onlinePayload = String("{\"device_id\":\"") + DEVICE_ID + "\",\"status\":\"online\",\"board\":\"esp32_main\"}";
    mqttClient.publish(topicStatus.c_str(), onlinePayload.c_str(), true);
    Serial.printf("[EMQX] Direct connected to %s:%d\n", EMQX_HOST, EMQX_PORT);
  } else {
    Serial.printf("[EMQX] Direct connect failed, state=%d\n", mqttClient.state());
  }
}

// ---- Sinkronisasi Perintah Scan ke ESP32-CAM via UART ----
bool sendSingleScanAttempt(
  const String& eventId,
  const String& triggerType,
  float distCm,
  String& outLabel,
  float& outConf,
  float outProbs[4],
  bool& outCamOk,
  String& outCamErr,
  bool& outGotReply
) {
  outGotReply = false;
  while (CamSerial.available()) {
    CamSerial.read();
  }

  JsonDocument req;
  req["cmd"] = "SCAN";
  req["event_id"] = eventId;
  req["trigger"] = triggerType;
  req["dist"] = roundf(distCm * 10.0f) / 10.0f;

  String reqLine;
  serializeJson(req, reqLine);
  CamSerial.println(reqLine);
  CamSerial.flush();

  unsigned long waitStart = millis();
  String rxLine = "";

  while (millis() - waitStart < CAM_UART_TIMEOUT_MS) {
    while (CamSerial.available()) {
      char c = static_cast<char>(CamSerial.read());
      if (c == '\n') {
        int firstBrace = rxLine.indexOf('{');
        int lastBrace = rxLine.lastIndexOf('}');
        if (firstBrace >= 0 && lastBrace > firstBrace) {
          String jsonSlice = rxLine.substring(firstBrace, lastBrace + 1);
          JsonDocument res;
          DeserializationError err = deserializeJson(res, jsonSlice);
          if (!err && res["event_id"].as<String>() == eventId) {
            outGotReply = true;
            bool camOk = res["cam_ok"].is<bool>() ? res["cam_ok"].as<bool>() : true;
            String lbl = res["label"] | "camera_error";
            float conf = res["conf"] | 0.0f;

            outProbs[0] = res["probs"]["obstacle"] | 0.0f;
            outProbs[1] = res["probs"]["tangan"] | 0.0f;
            outProbs[2] = res["probs"]["tongkat"] | 0.0f;
            outProbs[3] = res["probs"]["clear"] | 0.0f;

            if (!camOk || lbl == "camera_error" || lbl == "ei_error") {
              outCamOk = false;
              outCamErr = res["err_code"] | lbl;
              outLabel = lbl;
              outConf = 0.0f;
              return false;
            }

            outCamOk = true;
            outCamErr = "none";
            outLabel = lbl;
            outConf = conf;
            return true;
          }
        }
        rxLine = "";
      } else if (c != '\r' && rxLine.length() < 512) {
        rxLine += c;
      }
    }
    pumpLiveTasks(millis());
    delay(4);
  }
  return false;
}

bool requestCamClassification(
  const String& eventId,
  const String& triggerType,
  float distCm,
  String& outLabel,
  float& outConf,
  float outProbs[4],
  bool& outCamOk,
  String& outCamErr
) {
  outLabel = "camera_timeout";
  outConf = 0.0f;
  outCamOk = false;
  outCamErr = "uart_timeout";
  for (int i = 0; i < 4; i++) {
    outProbs[i] = 0.0f;
  }

  constexpr int MAX_ATTEMPTS = 2;
  for (int attempt = 0; attempt < MAX_ATTEMPTS; attempt++) {
    bool gotReply = false;
    if (sendSingleScanAttempt(
          eventId, triggerType, distCm,
          outLabel, outConf, outProbs,
          outCamOk, outCamErr, gotReply
        )) {
      return true;
    }

    if (!gotReply) {
      outLabel = "camera_timeout";
      outCamErr = "uart_timeout";
    }

    if (attempt + 1 < MAX_ATTEMPTS) {
      pumpBackground(CAM_RETRY_DELAY_MS);
    }
  }
  return false;
}

void setup() {
  // Matikan Brownout Detector agar lonjakan arus koil Double Relay tidak mereset ESP32
  WRITE_PERI_REG(RTC_CNTL_BROWN_OUT_REG, 0);

  // Matikan relay secepat mungkin di awal boot sebelum inisialisasi periferal lain
  setupHapticPwm();

  Serial.begin(115200);

#if USE_IR_OBSTACLE_SENSOR
  pinMode(IR_OUT_PIN, INPUT_PULLUP);
#else
  pinMode(TRIG_PIN, OUTPUT);
  digitalWrite(TRIG_PIN, LOW);
  pinMode(ECHO_PIN, INPUT_PULLDOWN);
  attachInterrupt(digitalPinToInterrupt(ECHO_PIN), onEchoChange, CHANGE);
#endif

  // Set D32 selalu menyala (HIGH) - mendukung mode OUTPUT penuh (3.3V)
  pinMode(ALWAYS_ON_PIN, OUTPUT);
  digitalWrite(ALWAYS_ON_PIN, HIGH);

  GpsSerial.begin(9600, SERIAL_8N1, GPS_RX_PIN, GPS_TX_PIN);
  CamSerial.setRxBufferSize(1024);
  CamSerial.begin(115200, SERIAL_8N1, CAM_RX_PIN, CAM_TX_PIN);

  topicTelemetry = String("smartbelt/") + DEVICE_ID + "/telemetry";
  topicStatus = String("smartbelt/") + DEVICE_ID + "/status";

  // Nyalakan radio WiFi ESP32 Main hanya jika EMQX dikonfigurasi agar hemat arus (~250 mA) & bebas brownout
  if (isMqttConfigured()) {
    WiFi.mode(WIFI_STA);
    WiFi.setSleep(false);
    WiFi.setAutoReconnect(true);
    WiFi.begin(WIFI_SSID, WIFI_PASS);
    WiFi.setTxPower(WIFI_POWER_15dBm);
  } else {
    WiFi.mode(WIFI_OFF);
  }

#if EMQX_USE_TLS
  netClient.setInsecure();
#endif
  netClient.setTimeout(10);
  mqttClient.setServer(EMQX_HOST, EMQX_PORT);
  mqttClient.setSocketTimeout(10);
  mqttClient.setKeepAlive(30);
  mqttClient.setBufferSize(1024);

  Serial.println("{\"status\":\"esp32_main_booted\"}");
}

void printSerialMonitorStatus(unsigned long now) {
  bool gpsFix = gps.location.isValid() && gps.location.age() < 5000UL;

#if USE_IR_OBSTACLE_SENSOR
  Serial.printf(
    "[MON t=%lums] sensor=IR(GPIO18=%s, obj=%s, dist=%.1fcm, ready=%s) | "
    "cv=%s (%.2f, cam_ok=%s, err=%s) | vib_D22=%s (%s, pwm=%u) | gps=%s | mqtt=%s\n",
    now,
    (irFilter.lastRawLevel == LOW) ? "LOW" : "HIGH",
    irFilter.detected ? "Y" : "N",
    irFilter.smoothedCm,
    irFilter.isReady() ? "Y" : "N",
    lastCvLabel.c_str(),
    lastCvConf,
    lastCamOk ? "Y" : "N",
    lastCamErr.c_str(),
    haptic.active ? "ON" : "OFF",
    haptic.pattern.c_str(),
    static_cast<unsigned int>(haptic.targetDuty),
    gpsFix ? "FIX" : "NO_FIX",
    mqttClient.connected() ? "UP" : "DOWN"
  );
#else
  bool objInRange = ultrasonicFilter.isReady() &&
    (ultrasonicFilter.smoothedCm >= DETECTION_MIN_CM && ultrasonicFilter.smoothedCm <= DETECTION_MAX_CM);
  Serial.printf(
    "[MON t=%lums] dist=%.1fcm (raw=%.1fcm, echo=%ldus, valid=%s, ready=%s, obj=%s) | "
    "cv=%s (%.2f, cam_ok=%s, err=%s) | vib_D22=%s (%s, pwm=%u) | gps=%s | wifi=%s(%d) | mqtt=%s\n",
    now,
    ultrasonicFilter.smoothedCm,
    ultrasonicFilter.lastRawCm,
    static_cast<long>(latestEchoUs),
    ultrasonicFilter.lastValid ? "Y" : "N",
    ultrasonicFilter.isReady() ? "Y" : "N",
    objInRange ? "Y" : "N",
    lastCvLabel.c_str(),
    lastCvConf,
    lastCamOk ? "Y" : "N",
    lastCamErr.c_str(),
    haptic.active ? "ON" : "OFF",
    haptic.pattern.c_str(),
    static_cast<unsigned int>(haptic.targetDuty),
    gpsFix ? "FIX" : "NO_FIX",
    (WiFi.status() == WL_CONNECTED) ? "UP" : "DOWN",
    static_cast<int>(WiFi.status()),
    mqttClient.connected() ? "UP" : "DOWN"
  );
#endif
}

void loop() {
  unsigned long now = millis();

  feedGps();
  updateHapticLoop(now);
  ensureConnectivity(now);

  // Perbarui Serial Monitor setiap 500 ms secara non-blocking
  if (now - lastSerialMonitorMs >= SERIAL_MONITOR_INTERVAL_MS) {
    lastSerialMonitorMs = now;
    printSerialMonitorStatus(now);
  }

  // Sampling sensor jarak secara berkala (20 ms untuk IR 2-LED, 65 ms untuk HC-SR04)
  if (now - lastSampleMs < SENSOR_SAMPLE_INTERVAL_MS) {
    return;
  }
  lastSampleMs = now;

#if USE_IR_OBSTACLE_SENSOR
  irFilter.pushSample(digitalRead(IR_OUT_PIN));
  bool sensorReady = irFilter.isReady();
  float distCm = irFilter.smoothedCm;
  bool isObjectDetected = irFilter.detected;
#else
  int64_t pingEchoUs = -1;
  float rawCm = measureSingleUltrasonicCm(pingEchoUs);
  latestEchoUs = pingEchoUs;
  ultrasonicFilter.pushSample(rawCm);
  bool sensorReady = ultrasonicFilter.isReady();
  float distCm = ultrasonicFilter.smoothedCm;
  bool isObjectDetected = (distCm >= DETECTION_MIN_CM && distCm <= DETECTION_MAX_CM);
#endif

  now = millis();
  updateHapticLoop(now);

  // Tunggu masa warm-up ESP32-CAM & minimal sampel filter sebelum memicu SCAN
  if (now < CAM_WARMUP_MS || !sensorReady) {
    return;
  }

  // Segera tangkap gambar ketika sensor mendeteksi objek (edge rising), atau ulangi sesuai cooldown
  bool edgeTriggered = (!prevObjectDetected && isObjectDetected) && (now - lastEdgeTriggerMs >= EDGE_DEBOUNCE_MS);
  bool repeatObject = isObjectDetected && (now - lastObjectEventMs >= EVENT_COOLDOWN_MS);
  bool shouldTriggerObject = edgeTriggered || repeatObject;
  bool shouldTriggerHeartbeat = (now - lastHeartbeatMs >= HEARTBEAT_INTERVAL_MS);

  prevObjectDetected = isObjectDetected;

  if (!shouldTriggerObject && !shouldTriggerHeartbeat) {
    return;
  }

  String triggerType = shouldTriggerObject ? "object_event" : "periodic_3s";
  seqCounter++;

  char idBuf[40];
  snprintf(idBuf, sizeof(idBuf), "%s-%06lu", DEVICE_ID, seqCounter);
  String eventId(idBuf);

  String cvLabel = "clear";
  float cvConf = 0.0f;
  float cvProbs[4] = {0.0f, 0.0f, 0.0f, 0.0f};
  bool camOk = false;
  String camErr = "none";

  requestCamClassification(eventId, triggerType, distCm, cvLabel, cvConf, cvProbs, camOk, camErr);

  lastCvLabel = cvLabel;
  lastCvConf = cvConf;
  lastCamOk = camOk;
  lastCamErr = camErr;

  unsigned long afterScanMs = millis();
  lastHeartbeatMs = afterScanMs;
  if (shouldTriggerObject) {
    lastObjectEventMs = afterScanMs;
  }
  if (edgeTriggered) {
    lastEdgeTriggerMs = afterScanMs;
  }

  // Aktifkan vibrator pada D22 HANYA bila jarak dekat pada Flying Fish aktif DAN kamera memverifikasi "obstacle"
  configureHapticFromPrediction(cvLabel, cvConf, distCm, isObjectDetected, camOk, afterScanMs);

  // Susun payload telemetri JSON kompatibel dengan iot_bridge/emqx_worker.py
  JsonDocument doc;
  doc["schema_version"] = "1.0";
  doc["event_id"] = eventId;
  doc["device_id"] = DEVICE_ID;
  doc["seq"] = seqCounter;
  doc["uptime_ms"] = afterScanMs;
  doc["trigger_type"] = triggerType;
  doc["distance_cm"] = roundf(distCm * 10.0f) / 10.0f;
#if USE_IR_OBSTACLE_SENSOR
  doc["sensor_mode"] = "ir_2led";
  doc["ir_detected"] = isObjectDetected;
#else
  doc["sensor_mode"] = "ultrasonic";
  doc["distance_raw_cm"] = roundf(ultrasonicFilter.lastRawCm * 10.0f) / 10.0f;
  doc["ultrasonic_valid"] = ultrasonicFilter.lastValid;
  doc["echo_us"] = static_cast<long>(latestEchoUs);
#endif

  bool gpsFix = gps.location.isValid() && gps.location.age() < 5000UL;
  doc["gps_fix"] = gpsFix;
  if (gpsFix) {
    doc["lat"] = gps.location.lat();
    doc["lon"] = gps.location.lng();
    doc["location_source"] = "gps_neo6m";
  } else {
    doc["lat"] = nullptr;
    doc["lon"] = nullptr;
    doc["location_source"] = "no_fix";
  }

  doc["cam_ok"] = camOk;
  doc["cam_err"] = camErr;
  doc["cv_label"] = cvLabel;
  doc["cv_confidence"] = roundf(cvConf * 1000.0f) / 1000.0f;
  JsonObject probsObj = doc["cv_probs"].to<JsonObject>();
  probsObj["obstacle"] = roundf(cvProbs[0] * 1000.0f) / 1000.0f;
  probsObj["tangan"] = roundf(cvProbs[1] * 1000.0f) / 1000.0f;
  probsObj["tongkat"] = roundf(cvProbs[2] * 1000.0f) / 1000.0f;
  probsObj["clear"] = roundf(cvProbs[3] * 1000.0f) / 1000.0f;

  doc["vibrating"] = haptic.active;
  doc["pwm_duty"] = haptic.targetDuty;
  doc["haptic_pattern"] = haptic.pattern;

  String jsonPayload;
  serializeJson(doc, jsonPayload);

  if (mqttClient.connected()) {
    mqttClient.publish(topicTelemetry.c_str(), jsonPayload.c_str(), false);
  }

  Serial.println(jsonPayload);
}
