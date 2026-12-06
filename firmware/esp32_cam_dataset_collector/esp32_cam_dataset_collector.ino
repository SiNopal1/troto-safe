/*
 * Utilitas Koleksi Dataset Citra Nyata - ESP32-CAM
 * =================================================
 * Digunakan saat fase pengambilan foto nyata (bukan dummy) dari sudut ikat pinggang
 * (~30 derajat ke atas) untuk diunggah ke Edge Impulse Studio.
 * Menyediakan server HTTP ringan di jaringan lokal dengan 4 tombol label:
 * obstacle, tangan, tongkat, clear, dilengkapi safe camera init & anti-contention JS.
 */

#include <Arduino.h>
#include <WiFi.h>
#include <WebServer.h>
#include "esp_camera.h"

#if __has_include("../esp32_cam/secrets.h")
  #include "../esp32_cam/secrets.h"
#else
  #include "../esp32_cam/secrets.example.h"
#endif

#define PWDN_GPIO_NUM     32
#define RESET_GPIO_NUM    -1
#define XCLK_GPIO_NUM      0
#define SIOD_GPIO_NUM     26
#define SIOC_GPIO_NUM     27
#define Y9_GPIO_NUM       35
#define Y8_GPIO_NUM       34
#define Y7_GPIO_NUM       39
#define Y6_GPIO_NUM       36
#define Y5_GPIO_NUM       21
#define Y4_GPIO_NUM       19
#define Y3_GPIO_NUM       18
#define Y2_GPIO_NUM        5
#define VSYNC_GPIO_NUM    25
#define HREF_GPIO_NUM     23
#define PCLK_GPIO_NUM     22

WebServer server(80);
bool cameraReady = false;
int activeFbCount = 1;
esp_err_t lastCamErr = ESP_OK;

void powerCycleCameraSensor() {
  pinMode(PWDN_GPIO_NUM, OUTPUT);
  digitalWrite(PWDN_GPIO_NUM, HIGH);
  delay(80);
  digitalWrite(PWDN_GPIO_NUM, LOW);
  delay(80);
}

camera_config_t buildCameraConfig(
  bool usePsram,
  framesize_t frameSize,
  int jpegQuality,
  int xclkHz
) {
  camera_config_t config = {};  // Nolkan seluruh field agar aman dari stack garbage
  config.ledc_channel = LEDC_CHANNEL_0;
  config.ledc_timer = LEDC_TIMER_0;
  config.pin_d0 = Y2_GPIO_NUM;
  config.pin_d1 = Y3_GPIO_NUM;
  config.pin_d2 = Y4_GPIO_NUM;
  config.pin_d3 = Y5_GPIO_NUM;
  config.pin_d4 = Y6_GPIO_NUM;
  config.pin_d5 = Y7_GPIO_NUM;
  config.pin_d6 = Y8_GPIO_NUM;
  config.pin_d7 = Y9_GPIO_NUM;
  config.pin_xclk = XCLK_GPIO_NUM;
  config.pin_pclk = PCLK_GPIO_NUM;
  config.pin_vsync = VSYNC_GPIO_NUM;
  config.pin_href = HREF_GPIO_NUM;
  config.pin_sccb_sda = SIOD_GPIO_NUM;
  config.pin_sccb_scl = SIOC_GPIO_NUM;
  config.pin_pwdn = PWDN_GPIO_NUM;
  config.pin_reset = RESET_GPIO_NUM;
  config.xclk_freq_hz = xclkHz;
  config.pixel_format = PIXFORMAT_JPEG;
  config.frame_size = frameSize;
  config.jpeg_quality = jpegQuality;

  if (usePsram) {
    config.fb_location = CAMERA_FB_IN_PSRAM;
    config.fb_count = 2;
    config.grab_mode = CAMERA_GRAB_LATEST;
  } else {
    config.fb_location = CAMERA_FB_IN_DRAM;
    config.fb_count = 1;
    config.grab_mode = CAMERA_GRAB_WHEN_EMPTY;
  }
  return config;
}

bool initCollectorCamera() {
  powerCycleCameraSensor();
  if (psramFound()) {
    camera_config_t cfg = buildCameraConfig(true, FRAMESIZE_QVGA, 14, 16000000);
    lastCamErr = esp_camera_init(&cfg);
    if (lastCamErr == ESP_OK) {
      cameraReady = true;
      activeFbCount = 2;
      return true;
    }
    Serial.printf("[CAM_WARN] PSRAM init gagal: 0x%x\n", lastCamErr);
  }

  camera_config_t dramCfg = buildCameraConfig(false, FRAMESIZE_QVGA, 18, 10000000);
  lastCamErr = esp_camera_init(&dramCfg);
  if (lastCamErr == ESP_ERR_NO_MEM) {
    camera_config_t smallCfg = buildCameraConfig(false, FRAMESIZE_QQVGA, 18, 10000000);
    lastCamErr = esp_camera_init(&smallCfg);
  }

  if (lastCamErr == ESP_OK) {
    cameraReady = true;
    activeFbCount = 1;
    return true;
  }

  cameraReady = false;
  return false;
}

const char INDEX_HTML[] PROGMEM = R"rawliteral(
<!DOCTYPE html>
<html lang="id">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Kolektor Dataset ESP32-CAM</title>
  <style>
    body { font-family: sans-serif; max-width: 520px; margin: 24px auto; padding: 0 16px; background: #f4f7fa; color: #0f2744; }
    img { width: 100%; border-radius: 8px; border: 2px solid #cbd5e1; background: #000; min-height: 220px; }
    .grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-top: 14px; }
    button { padding: 14px; font-size: 15px; font-weight: bold; border: none; border-radius: 8px; cursor: pointer; color: #fff; }
    .obs { background: #dc2626; } .tan { background: #1d4ed8; } .ton { background: #0d9488; } .clr { background: #15803d; }
  </style>
</head>
<body>
  <h2>Kolektor Foto Nyata (Sudut Sabuk 30&deg;)</h2>
  <img id="preview" alt="Pratinjau Kamera" />
  <div class="grid">
    <button class="obs" onclick="saveClass('obstacle')">Simpan OBSTACLE</button>
    <button class="tan" onclick="saveClass('tangan')">Simpan TANGAN</button>
    <button class="ton" onclick="saveClass('tongkat')">Simpan TONGKAT</button>
    <button class="clr" onclick="saveClass('clear')">Simpan CLEAR</button>
  </div>
  <p id="status">Siap mengambil foto untuk Edge Impulse.</p>
  <script>
    const imgEl = document.getElementById('preview');
    const statusEl = document.getElementById('status');
    let isSaving = false;
    let pollTimer = null;

    function scheduleNextPreview(delayMs) {
      if (pollTimer) clearTimeout(pollTimer);
      pollTimer = setTimeout(() => {
        if (!isSaving) {
          imgEl.src = '/capture?t=' + Date.now();
        }
      }, delayMs);
    }

    imgEl.onload = () => scheduleNextPreview(700);
    imgEl.onerror = () => scheduleNextPreview(1500);
    imgEl.src = '/capture?t=' + Date.now();

    async function saveClass(label) {
      isSaving = true;
      if (pollTimer) clearTimeout(pollTimer);
      try {
        const res = await fetch('/capture?save=' + Date.now());
        if (!res.ok) throw new Error('HTTP ' + res.status);
        const blob = await res.blob();
        const a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = label + '_' + Date.now() + '.jpg';
        a.click();
        statusEl.textContent = 'Terunduh: ' + a.download;
      } catch (err) {
        statusEl.textContent = 'Gagal ambil foto: ' + err.message;
      } finally {
        isSaving = false;
        scheduleNextPreview(700);
      }
    }
  </script>
</body>
</html>
)rawliteral";

void handleIndex() {
  server.send_P(200, "text/html", INDEX_HTML);
}

void handleCapture() {
  if (!cameraReady && !initCollectorCamera()) {
    server.send(500, "text/plain", "Camera not initialized");
    return;
  }

  if (activeFbCount == 1) {
    camera_fb_t* stale = esp_camera_fb_get();
    if (stale) esp_camera_fb_return(stale);
  }

  camera_fb_t* fb = esp_camera_fb_get();
  if (!fb || !fb->buf || fb->len == 0) {
    if (fb) esp_camera_fb_return(fb);
    delay(30);
    fb = esp_camera_fb_get();
  }
  if (!fb || !fb->buf || fb->len == 0) {
    if (fb) esp_camera_fb_return(fb);
    server.send(500, "text/plain", "Camera capture failed");
    return;
  }

  server.sendHeader("Cache-Control", "no-store");
  server.send_P(200, "image/jpeg", reinterpret_cast<const char*>(fb->buf), fb->len);
  esp_camera_fb_return(fb);
}

void setup() {
  Serial.begin(115200);
  if (!initCollectorCamera()) {
    Serial.printf("[CAM_ERR] Inisialisasi gagal: 0x%x (psram=%s)\n", lastCamErr, psramFound() ? "true" : "false");
  } else {
    Serial.printf("[CAM_OK] Kamera siap (psram=%s, fb_count=%d)\n", psramFound() ? "true" : "false", activeFbCount);
  }

  WiFi.begin(WIFI_SSID, WIFI_PASS);
  while (WiFi.status() != WL_CONNECTED) {
    delay(400);
    Serial.print(".");
  }
  Serial.print("\nKolektor Dataset aktif di: http://");
  Serial.println(WiFi.localIP());

  server.on("/", handleIndex);
  server.on("/capture", handleCapture);
  server.begin();
}

void loop() {
  server.handleClient();
}
