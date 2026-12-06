/*
 * Smart Assistance Wearable Belt - ESP32-CAM (Ultra-Smooth High-FPS Edition)
 * ==========================================================================
 * Optimasi Performa & Kelancaran Maksimal:
 * 1. Mengunci CPU 240 MHz + mematikan WiFi Modem Power Save (WIFI_PS_NONE) agar bebas
 *    lonjakan latensi 100 ms pada DTIM beacon.
 * 2. Triple-Buffer PSRAM (fb_count = 3, CAMERA_GRAB_LATEST) atau Dual-Buffer DRAM
 *    agar pengambilan gambar DMA OV2640 berjalan paralel dengan pengiriman WiFi.
 * 3. Tuning register sensor OV2640 (Gain Ceiling 32x + DSP AEC2) agar kamera TIDAK
 *    menurunkan shutter speed menjadi ~8 FPS saat kondisi cahaya dalam ruangan.
 * 4. Menggunakan native ESP-IDF esp_http_server pada 2 FreeRTOS task terpisah:
 *    - Port 81 (/stream): Dedicated MJPEG stream berkecepatan penuh dengan TCP_NODELAY.
 *    - Port 80 (/, /capture, /mode): Kontrol resolusi live (QQVGA / QVGA / VGA) & snapshot.
 * 5. Core 1 loop() sepenuhnya bebas hambatan untuk merespons UART SCAN dari ESP32 Main
 *    secara instan demi pemicuan vibrator D21 tanpa antrean jaringan.
 */

#include <Arduino.h>
#include <WiFi.h>
#include <WiFiUdp.h>
#include <WiFiClient.h>
#include <WiFiClientSecure.h>
#include <PubSubClient.h>
#include <ArduinoJson.h>
#include <atomic>
#include <math.h>
#include <string.h>
#include "esp_camera.h"
#include "esp_http_server.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "img_converters.h"
#include "lwip/sockets.h"
#include "soc/soc.h"
#include "soc/rtc_cntl_reg.h"

#if __has_include("secrets.h")
  #include "secrets.h"
#else
  #include "secrets.example.h"
#endif

#ifndef LOCAL_SERVER_ENABLED
  #define LOCAL_SERVER_ENABLED 0
#endif
#ifndef LOCAL_SERVER_HOST
  #define LOCAL_SERVER_HOST ""
#endif
#ifndef LOCAL_SERVER_PORT
  #define LOCAL_SERVER_PORT 8000
#endif
#ifndef LOCAL_DISCOVERY_PORT
  #define LOCAL_DISCOVERY_PORT 8001
#endif
#ifndef LOCAL_PUSH_INTERVAL_MS
  #define LOCAL_PUSH_INTERVAL_MS 20UL
#endif

// Model CV Onboard hasil Feature Selection dari D:\06_Kompe\samsung (aktif default)
#define USE_ONBOARD_CV_MODEL 1
#if USE_ONBOARD_CV_MODEL
  #include "obstacle_cv_model.h"
#endif

// Set ke 1 setelah library Arduino (.zip) dari Edge Impulse Studio di-import ke Arduino IDE / PlatformIO.
#define USE_EDGE_IMPULSE_MODEL 0
#if USE_EDGE_IMPULSE_MODEL
  #include <smart_belt_vision_inferencing.h>
  #include "edge-impulse-sdk/dsp/image/image.hpp"
#endif

// ---- Pin Kamera AI-Thinker ESP32-CAM ----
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

constexpr int FLASH_LED_PIN = 4;   // LED Flash putih terang (matikan agar hemat arus)
constexpr int STATUS_LED_PIN = 33; // LED merah kecil belakang (Active LOW: HIGH = mati, LOW = nyala)

// ---- UART Link ke ESP32 Main ----
constexpr int CAM_UART_RX = 13;  // Sambung ke GPIO 26 (TX1) ESP32 Main
constexpr int CAM_UART_TX = 14;  // Sambung ke GPIO 27 (RX1) ESP32 Main

constexpr unsigned long MQTT_RECONNECT_INTERVAL_MS = 10000UL;
constexpr unsigned long WIFI_RETRY_INTERVAL_MS = 15000UL;
constexpr unsigned long LOCAL_BACKOFF_INTERVAL_MS = 3000UL;
constexpr unsigned long DISCOVERY_COOLDOWN_MS = 4000UL;
constexpr unsigned long CAM_SERIAL_MON_INTERVAL_MS = 500UL;

static const char* STREAM_CONTENT_TYPE = "multipart/x-mixed-replace;boundary=frame";

HardwareSerial MainLink(1);
httpd_handle_t cameraHttpd = nullptr;
httpd_handle_t streamHttpd = nullptr;
bool httpServerStarted = false;
std::atomic<int> gActiveStreamClients{0};
SemaphoreHandle_t singleBufLock = nullptr;

WiFiClient localPushClient;
String connectedPushHost = "";
int connectedPushPort = 0;

#if EMQX_USE_TLS
WiFiClientSecure netClient;
#else
WiFiClient netClient;
#endif
PubSubClient mqttClient(netClient);

unsigned long lastMqttAttemptMs = 0;
unsigned long lastLocalPushMs = 0;
unsigned long lastWifiRetryMs = 0;
unsigned long lastDiscoveryMs = 0;
unsigned long lastCamSerialMonMs = 0;
unsigned long lastScanClassifyMs = 0;
unsigned long localFrameSeq = 0;
int localConsecutiveFails = 0;
int lastLocalHttpCode = 0;
String activeServerHost = LOCAL_SERVER_HOST;
int activeServerPort = LOCAL_SERVER_PORT;
String uartBuffer = "";
String lastTreeLabel = "init";
float lastTreeConf = 0.0f;
float lastTreeProbObs = 0.0f;
float lastTreeProbClear = 0.0f;

// ---- Status Kesehatan Kamera ----
volatile bool cameraReady = false;
int activeFbCount = 1;
esp_err_t lastCamErr = ESP_OK;

#if USE_EDGE_IMPULSE_MODEL
static uint8_t* eiSnapshotBuf = nullptr;
static size_t eiSnapshotBufSize = 0;

static int eiCameraGetData(size_t offset, size_t length, float* outPtr) {
  size_t pixelIx = offset * 3;
  size_t pixelsLeft = length;
  size_t outIx = 0;

  while (pixelsLeft != 0) {
    // fmt2rgb888 pada esp32-camera menyimpan urutan byte B, G, R
    uint8_t b = eiSnapshotBuf[pixelIx];
    uint8_t g = eiSnapshotBuf[pixelIx + 1];
    uint8_t r = eiSnapshotBuf[pixelIx + 2];
    outPtr[outIx] = static_cast<float>(
      (static_cast<uint32_t>(r) << 16) |
      (static_cast<uint32_t>(g) << 8) |
      static_cast<uint32_t>(b)
    );
    outIx++;
    pixelIx += 3;
    pixelsLeft--;
  }
  return 0;
}
#endif

void blinkStatusLed(int times, int onMs) {
  for (int i = 0; i < times; i++) {
    digitalWrite(STATUS_LED_PIN, LOW);
    delay(onMs);
    digitalWrite(STATUS_LED_PIN, HIGH);
    if (i + 1 < times) {
      delay(60);
    }
  }
}

camera_config_t buildCameraConfig(
  bool usePsram,
  framesize_t frameSize,
  int jpegQuality,
  int xclkHz,
  int fbCount
) {
  camera_config_t config = {};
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
  config.fb_location = usePsram ? CAMERA_FB_IN_PSRAM : CAMERA_FB_IN_DRAM;
  config.fb_count = fbCount;
  config.grab_mode = (fbCount >= 2) ? CAMERA_GRAB_LATEST : CAMERA_GRAB_WHEN_EMPTY;
  return config;
}

void tuneSensorForMaxFps() {
  sensor_t* s = esp_camera_sensor_get();
  if (!s) {
    return;
  }
  // Penting untuk kelancaran indoor: izinkan Gain Ceiling 32x + DSP AEC2 agar OV2640
  // menaikkan ISO analog alih-alih memperlambat shutter speed ke ~8 FPS di cahaya ruangan.
  s->set_gain_ctrl(s, 1);
  s->set_exposure_ctrl(s, 1);
  s->set_aec2(s, 1);
  s->set_ae_level(s, 0);
  s->set_gainceiling(s, GAINCEILING_32X);
  s->set_whitebal(s, 1);
  s->set_awb_gain(s, 1);
  s->set_bpc(s, 1);
  s->set_wpc(s, 1);
  s->set_raw_gma(s, 1);
  s->set_lenc(s, 1);
  if (s->id.PID == OV3660_PID) {
    s->set_vflip(s, 1);
    s->set_brightness(s, 1);
    s->set_saturation(s, -2);
  }
}

bool initCameraWarmStandby() {
  bool hasPsram = psramFound();

  if (hasPsram) {
    // Dual-buffer di PSRAM (QVGA 320x240, quality 15, 20 MHz)
    camera_config_t cfg2 = buildCameraConfig(true, FRAMESIZE_QVGA, 15, 20000000, 2);
    lastCamErr = esp_camera_init(&cfg2);
    if (lastCamErr == ESP_OK) {
      activeFbCount = 2;
    }
  } else {
    lastCamErr = ESP_FAIL;
  }

  // Fallback DRAM: single-buffer QVGA -> QQVGA (stabil, bebas TG1WDT)
  if (lastCamErr != ESP_OK) {
    esp_camera_deinit();
    delay(60);
    camera_config_t dram1 = buildCameraConfig(false, FRAMESIZE_QVGA, 18, 20000000, 1);
    lastCamErr = esp_camera_init(&dram1);
    if (lastCamErr != ESP_OK) {
      esp_camera_deinit();
      delay(60);
      camera_config_t qqvga = buildCameraConfig(false, FRAMESIZE_QQVGA, 16, 10000000, 1);
      lastCamErr = esp_camera_init(&qqvga);
    }
    if (lastCamErr != ESP_OK) {
      cameraReady = false;
      return false;
    }
    activeFbCount = 1;
  }

  if (lastCamErr != ESP_OK) {
    cameraReady = false;
    return false;
  }

  tuneSensorForMaxFps();
  cameraReady = true;

  // Buang 2 frame awal agar AWB/AEC stabil
  size_t warmupBytes = 0;
  for (int i = 0; i < 2; i++) {
    camera_fb_t* warmFb = esp_camera_fb_get();
    if (warmFb) {
      warmupBytes = warmFb->len;
      esp_camera_fb_return(warmFb);
    }
    delay(25);
  }
  Serial.printf("{\"cam_warmup\":\"ok\",\"bytes\":%u,\"fb_count\":%d}\n",
                static_cast<unsigned int>(warmupBytes), activeFbCount);
  return true;
}

inline camera_fb_t* grabFrameFast(bool dropStaleIfSingleBuf) {
  if (!cameraReady) {
    return nullptr;
  }
  if (activeFbCount == 1 && singleBufLock != nullptr) {
    if (xSemaphoreTake(singleBufLock, pdMS_TO_TICKS(180)) != pdTRUE) {
      return nullptr;
    }
    if (dropStaleIfSingleBuf) {
      camera_fb_t* stale = esp_camera_fb_get();
      if (stale) {
        esp_camera_fb_return(stale);
      }
    }
    camera_fb_t* fb = esp_camera_fb_get();
    if (!fb || !fb->buf || fb->len == 0) {
      if (fb) {
        esp_camera_fb_return(fb);
      }
      xSemaphoreGive(singleBufLock);
      return nullptr;
    }
    return fb;
  }

  camera_fb_t* fb = esp_camera_fb_get();
  if (!fb || !fb->buf || fb->len == 0) {
    if (fb) {
      esp_camera_fb_return(fb);
    }
    return nullptr;
  }
  return fb;
}

inline void releaseFrameFast(camera_fb_t* fb) {
  if (fb) {
    esp_camera_fb_return(fb);
  }
  if (activeFbCount == 1 && singleBufLock != nullptr) {
    xSemaphoreGive(singleBufLock);
  }
}

// ---- Native ESP-IDF HTTP Handlers (Non-Blocking FreeRTOS Tasks) ----
const char INDEX_HTML[] PROGMEM = R"rawliteral(
<!DOCTYPE html>
<html lang="id">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>ESP32-CAM High-FPS Stream</title>
  <style>
    body { font-family: system-ui, sans-serif; max-width: 640px; margin: 20px auto; padding: 0 12px; background: #0f172a; color: #f8fafc; text-align: center; }
    img { width: 100%; border-radius: 10px; border: 2px solid #334155; background: #000; margin-top: 12px; }
    .bar { display: flex; gap: 8px; justify-content: center; margin-top: 12px; flex-wrap: wrap; }
    button { padding: 8px 14px; border: none; border-radius: 6px; background: #0d9488; color: #fff; font-weight: 600; cursor: pointer; }
  </style>
</head>
<body>
  <h3>ESP32-CAM Direct High-FPS Stream</h3>
  <div class="bar">
    <button onclick="setMode('qqvga')">QQVGA (Max FPS)</button>
    <button onclick="setMode('qvga')">QVGA (Smooth)</button>
    <button onclick="setMode('vga')">VGA (Tajam)</button>
  </div>
  <img id="streamImg" alt="Live MJPEG" />
  <script>
    const img = document.getElementById('streamImg');
    img.src = 'http://' + window.location.hostname + ':81/stream';
    async function setMode(res) {
      await fetch('/mode?res=' + res);
    }
  </script>
</body>
</html>
)rawliteral";

static esp_err_t indexHttpHandler(httpd_req_t* req) {
  httpd_resp_set_type(req, "text/html");
  httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "*");
  return httpd_resp_send(req, INDEX_HTML, HTTPD_RESP_USE_STRLEN);
}

static esp_err_t captureHttpHandler(httpd_req_t* req) {
  camera_fb_t* fb = grabFrameFast(true);
  if (!fb) {
    httpd_resp_send_500(req);
    return ESP_FAIL;
  }
  httpd_resp_set_type(req, "image/jpeg");
  httpd_resp_set_hdr(req, "Content-Disposition", "inline; filename=capture.jpg");
  httpd_resp_set_hdr(req, "Cache-Control", "no-store");
  httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "*");
  esp_err_t res = httpd_resp_send(req, reinterpret_cast<const char*>(fb->buf), fb->len);
  releaseFrameFast(fb);
  return res;
}

static esp_err_t modeHttpHandler(httpd_req_t* req) {
  char query[48] = {0};
  char val[16] = {0};
  framesize_t target = FRAMESIZE_QVGA;
  if (httpd_req_get_url_query_str(req, query, sizeof(query)) == ESP_OK) {
    if (httpd_query_key_value(query, "res", val, sizeof(val)) == ESP_OK) {
      if (strcmp(val, "qqvga") == 0) target = FRAMESIZE_QQVGA;
      else if (strcmp(val, "vga") == 0) target = FRAMESIZE_VGA;
      else target = FRAMESIZE_QVGA;
    }
  }
  sensor_t* s = esp_camera_sensor_get();
  if (!s || s->set_framesize(s, target) != 0) {
    httpd_resp_send_500(req);
    return ESP_FAIL;
  }
  httpd_resp_set_type(req, "application/json");
  httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "*");
  return httpd_resp_sendstr(req, "{\"ok\":true}");
}

static esp_err_t streamHttpHandler(httpd_req_t* req) {
  int sockFd = httpd_req_to_sockfd(req);
  if (sockFd >= 0) {
#ifdef TCP_NODELAY
    int nodelay = 1;
    setsockopt(sockFd, IPPROTO_TCP, TCP_NODELAY, &nodelay, sizeof(nodelay));
#endif
  }

  esp_err_t res = httpd_resp_set_type(req, STREAM_CONTENT_TYPE);
  if (res != ESP_OK) {
    return res;
  }
  httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "*");
  httpd_resp_set_hdr(req, "Cache-Control", "no-store");
  httpd_resp_set_hdr(req, "X-Framerate", "60");

  gActiveStreamClients.fetch_add(1);
  char partHdr[96];

  while (true) {
    camera_fb_t* fb = grabFrameFast(false);
    if (!fb) {
      vTaskDelay(pdMS_TO_TICKS(2));
      continue;
    }

    int hdrLen = snprintf(
      partHdr,
      sizeof(partHdr),
      "\r\n--frame\r\nContent-Type: image/jpeg\r\nContent-Length: %u\r\n\r\n",
      static_cast<unsigned int>(fb->len)
    );

    res = httpd_resp_send_chunk(req, partHdr, hdrLen);
    if (res == ESP_OK) {
      res = httpd_resp_send_chunk(req, reinterpret_cast<const char*>(fb->buf), fb->len);
    }
    releaseFrameFast(fb);

    if (res != ESP_OK) {
      break;
    }
  }

  gActiveStreamClients.fetch_sub(1);
  return res;
}

void startNativeCameraServers() {
  if (httpServerStarted) {
    return;
  }

  httpd_config_t cfg80 = HTTPD_DEFAULT_CONFIG();
  cfg80.server_port = 80;
  cfg80.ctrl_port = 32768;
  cfg80.max_open_sockets = 4;
  cfg80.lru_purge_enable = true;

  if (httpd_start(&cameraHttpd, &cfg80) == ESP_OK) {
    httpd_uri_t indexUri = {};
    indexUri.uri = "/";
    indexUri.method = HTTP_GET;
    indexUri.handler = indexHttpHandler;
    httpd_register_uri_handler(cameraHttpd, &indexUri);

    httpd_uri_t capUri = {};
    capUri.uri = "/capture";
    capUri.method = HTTP_GET;
    capUri.handler = captureHttpHandler;
    httpd_register_uri_handler(cameraHttpd, &capUri);

    httpd_uri_t modeUri = {};
    modeUri.uri = "/mode";
    modeUri.method = HTTP_GET;
    modeUri.handler = modeHttpHandler;
    httpd_register_uri_handler(cameraHttpd, &modeUri);
  }

  httpd_config_t cfg81 = HTTPD_DEFAULT_CONFIG();
  cfg81.server_port = 81;
  cfg81.ctrl_port = 32769;
  cfg81.stack_size = 8192;
  cfg81.task_priority = 5;
  cfg81.max_open_sockets = 2;
  cfg81.lru_purge_enable = true;

  if (httpd_start(&streamHttpd, &cfg81) == ESP_OK) {
    httpd_uri_t streamUri = {};
    streamUri.uri = "/stream";
    streamUri.method = HTTP_GET;
    streamUri.handler = streamHttpHandler;
    httpd_register_uri_handler(streamHttpd, &streamUri);
  }

  httpServerStarted = true;
}

// ---- Komunikasi Jaringan Lokal & EMQX ----
bool isMqttConfigured() {
  return strlen(EMQX_HOST) > 0 && strcmp(EMQX_HOST, "your-cluster.emqxsl.com") != 0;
}

bool isLocalServerConfigured() {
#if LOCAL_SERVER_ENABLED
  return activeServerPort > 0;
#else
  return false;
#endif
}

bool discoverLocalServerViaUdp() {
#if LOCAL_SERVER_ENABLED
  if (WiFi.status() != WL_CONNECTED || LOCAL_DISCOVERY_PORT <= 0) {
    return false;
  }
  unsigned long now = millis();
  if (lastDiscoveryMs != 0 && (now - lastDiscoveryMs < DISCOVERY_COOLDOWN_MS)) {
    return false;
  }
  lastDiscoveryMs = now;

  WiFiUDP udp;
  if (!udp.begin(0)) {
    return false;
  }

  const char* reqMsg = "SMARTBELT_DISCOVER_V1";
  IPAddress subnetBcast = WiFi.broadcastIP();
  udp.beginPacket(subnetBcast, LOCAL_DISCOVERY_PORT);
  udp.write(reinterpret_cast<const uint8_t*>(reqMsg), strlen(reqMsg));
  udp.endPacket();

  IPAddress globalBcast(255, 255, 255, 255);
  if (subnetBcast != globalBcast) {
    udp.beginPacket(globalBcast, LOCAL_DISCOVERY_PORT);
    udp.write(reinterpret_cast<const uint8_t*>(reqMsg), strlen(reqMsg));
    udp.endPacket();
  }

  unsigned long startWait = millis();
  while (millis() - startWait < 180UL) {
    int pktLen = udp.parsePacket();
    if (pktLen > 0) {
      char replyBuf[64] = {0};
      int n = udp.read(replyBuf, sizeof(replyBuf) - 1);
      if (n > 0) {
        replyBuf[n] = '\0';
        String reply(replyBuf);
        reply.trim();
        if (reply.startsWith("SMARTBELT_SERVER_V1:")) {
          int parsedPort = reply.substring(strlen("SMARTBELT_SERVER_V1:")).toInt();
          String discoveredIp = udp.remoteIP().toString();
          if (discoveredIp.length() > 0 && discoveredIp != "0.0.0.0") {
            activeServerHost = discoveredIp;
            if (parsedPort > 0) {
              activeServerPort = parsedPort;
            }
            udp.stop();
            Serial.printf("{\"local_discovered\":\"http://%s:%d/upload\"}\n",
                          activeServerHost.c_str(),
                          activeServerPort);
            return true;
          }
        }
      }
    }
    delay(5);
  }
  udp.stop();
#endif
  return false;
}

bool sendRawUploadOnce(
  const String& host,
  int port,
  const String& eventId,
  const String& label,
  float conf,
  const char* trigger,
  const uint8_t* buf,
  size_t len
) {
  if (host.length() == 0 || port <= 0) {
    return false;
  }

  if (!localPushClient.connected() || connectedPushHost != host || connectedPushPort != port) {
    localPushClient.stop();
    if (!localPushClient.connect(host.c_str(), static_cast<uint16_t>(port), 450)) {
      lastLocalHttpCode = -1;
      return false;
    }
    localPushClient.setNoDelay(true);
    connectedPushHost = host;
    connectedPushPort = port;
  }

  while (localPushClient.available()) {
    localPushClient.read();
  }

  char hdr[340];
  int hdrLen = snprintf(
    hdr,
    sizeof(hdr),
    "POST /upload?device_id=%s&event_id=%s&label=%s&conf=%.3f&trigger=%s HTTP/1.1\r\n"
    "Host: %s:%d\r\n"
    "Content-Type: image/jpeg\r\n"
    "Content-Length: %u\r\n"
    "Connection: keep-alive\r\n\r\n",
    DEVICE_ID,
    eventId.c_str(),
    label.c_str(),
    conf,
    trigger,
    host.c_str(),
    port,
    static_cast<unsigned int>(len)
  );
  if (hdrLen <= 0 || hdrLen >= static_cast<int>(sizeof(hdr))) {
    lastLocalHttpCode = -2;
    return false;
  }

  size_t w1 = localPushClient.write(reinterpret_cast<const uint8_t*>(hdr), static_cast<size_t>(hdrLen));
  size_t w2 = localPushClient.write(buf, len);
  if (w1 != static_cast<size_t>(hdrLen) || w2 != len) {
    localPushClient.stop();
    lastLocalHttpCode = -3;
    return false;
  }

  unsigned long t0 = millis();
  while (!localPushClient.available() && (millis() - t0 < 350UL)) {
    delayMicroseconds(400);
    yield();
  }

  if (!localPushClient.available()) {
    localPushClient.stop();
    lastLocalHttpCode = -11;
    return false;
  }

  uint8_t rxBuf[384];
  int got = localPushClient.read(rxBuf, sizeof(rxBuf) - 1);
  while (localPushClient.available()) {
    localPushClient.read();
  }
  if (got <= 0) {
    localPushClient.stop();
    lastLocalHttpCode = -4;
    return false;
  }
  rxBuf[got] = '\0';

  if (strstr(reinterpret_cast<const char*>(rxBuf), " 200 ") != nullptr) {
    lastLocalHttpCode = 200;
    return true;
  }
  localPushClient.stop();
  lastLocalHttpCode = 500;
  return false;
}

bool postFrameToLocalhost(
  const String& eventId,
  const String& label,
  float conf,
  const char* trigger,
  const uint8_t* buf,
  size_t len
) {
  if (!isLocalServerConfigured() || WiFi.status() != WL_CONNECTED || buf == nullptr || len == 0) {
    return false;
  }

  if (activeServerHost.length() == 0) {
    discoverLocalServerViaUdp();
  }

  bool ok = sendRawUploadOnce(activeServerHost, activeServerPort, eventId, label, conf, trigger, buf, len);
  if (!ok && discoverLocalServerViaUdp()) {
    ok = sendRawUploadOnce(activeServerHost, activeServerPort, eventId, label, conf, trigger, buf, len);
  }
  if (!ok) {
    String gwHost = WiFi.gatewayIP().toString();
    if (gwHost.length() > 0 && gwHost != "0.0.0.0" && gwHost != activeServerHost) {
      if (sendRawUploadOnce(gwHost, activeServerPort, eventId, label, conf, trigger, buf, len)) {
        activeServerHost = gwHost;
        ok = true;
      }
    }
  }

  lastLocalPushMs = millis();
  if (ok) {
    localConsecutiveFails = 0;
    return true;
  }
  localConsecutiveFails++;
  return false;
}

void ensureNetworkAndServers(unsigned long now) {
  if (WiFi.status() != WL_CONNECTED) {
    if (now - lastWifiRetryMs >= WIFI_RETRY_INTERVAL_MS) {
      lastWifiRetryMs = now;
      Serial.printf("{\"wifi_status\":\"reconnecting\",\"ssid\":\"%s\"}\n", WIFI_SSID);
      WiFi.disconnect(false, false);
      WiFi.begin(WIFI_SSID, WIFI_PASS);
    }
    return;
  }

  if (!httpServerStarted) {
    esp_wifi_set_ps(WIFI_PS_NONE);
    startNativeCameraServers();
    discoverLocalServerViaUdp();
    String ipStr = WiFi.localIP().toString();
    String localTarget = (isLocalServerConfigured() && activeServerHost.length() > 0)
      ? (String("http://") + activeServerHost + ":" + String(activeServerPort) + "/upload")
      : String("disabled");
    Serial.printf("{\"wifi_ip\":\"%s\",\"preview_url\":\"http://%s/\",\"stream_url\":\"http://%s:81/stream\",\"local_target\":\"%s\"}\n",
                  ipStr.c_str(),
                  ipStr.c_str(),
                  ipStr.c_str(),
                  localTarget.c_str());
  }

  if (!isMqttConfigured()) {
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

  String clientId = String(DEVICE_ID) + "-cam-" + String(random(1000, 9999));
  mqttClient.connect(clientId.c_str(), EMQX_USER, EMQX_PASS);
}

bool publishFrameChunked(const String& topic, const uint8_t* buf, size_t len) {
  if (!mqttClient.connected() || buf == nullptr || len == 0 || len > 32768) {
    return false;
  }
  if (!mqttClient.beginPublish(topic.c_str(), static_cast<unsigned int>(len), false)) {
    return false;
  }

  constexpr size_t CHUNK_SIZE = 1024;
  size_t offset = 0;
  int zeroWrites = 0;
  while (offset < len) {
    size_t remaining = len - offset;
    size_t toWrite = (remaining > CHUNK_SIZE) ? CHUNK_SIZE : remaining;
    size_t written = mqttClient.write(buf + offset, toWrite);
    if (written == 0) {
      zeroWrites++;
      if (zeroWrites > 10) {
        mqttClient.disconnect();
        return false;
      }
      delay(5);
    } else {
      zeroWrites = 0;
      offset += written;
    }
    yield();
  }
  return mqttClient.endPublish() != 0;
}

#if USE_ONBOARD_CV_MODEL
// Dialokasikan sekali saat pertama dipakai (PSRAM lebih dulu) agar hemat internal DRAM & bebas stack overflow
static uint8_t* gSmallRgb888 = nullptr;
static constexpr size_t SMALL_RGB_BYTES = 80 * 60 * 3;
static float sRImg[24][32];
static float sGImg[24][32];
static float sBImg[24][32];
static float sLuma[24][32];

bool extractCvFeatures32x24(camera_fb_t* fb, float outFeat[CV_MODEL_NUM_ALL_FEATURES]) {
  if (!fb || !fb->buf || fb->len == 0 || fb->width < 32 || fb->height < 24) {
    return false;
  }
  if (gSmallRgb888 == nullptr) {
    gSmallRgb888 = static_cast<uint8_t*>(
      psramFound() ? ps_malloc(SMALL_RGB_BYTES) : malloc(SMALL_RGB_BYTES)
    );
    if (gSmallRgb888 == nullptr) {
      return false;
    }
  }

  esp_jpeg_image_scale_t scale = JPEG_IMAGE_SCALE_0;
  if (fb->width >= 320 && fb->height >= 240) {
    scale = JPEG_IMAGE_SCALE_1_8;
  } else if (fb->width >= 160 && fb->height >= 120) {
    scale = JPEG_IMAGE_SCALE_1_4;
  }

  esp_jpeg_image_cfg_t decCfg = {};
  decCfg.indata = fb->buf;
  decCfg.indata_size = static_cast<uint32_t>(fb->len);
  decCfg.outbuf = gSmallRgb888;
  decCfg.outbuf_size = static_cast<uint32_t>(SMALL_RGB_BYTES);
  decCfg.out_format = JPEG_IMAGE_FORMAT_RGB888;
  decCfg.out_scale = scale;
  decCfg.flags.swap_color_bytes = 0;

  esp_jpeg_image_output_t outImg = {};
  esp_err_t decErr = esp_jpeg_decode(&decCfg, &outImg);
  if (decErr != ESP_OK || outImg.width < 16 || outImg.height < 12) {
    Serial.printf("{\"cv_decode_err\":\"0x%x\",\"len\":%u,\"w\":%u,\"h\":%u}\n",
                  decErr,
                  static_cast<unsigned int>(fb->len),
                  static_cast<unsigned int>(fb->width),
                  static_cast<unsigned int>(fb->height));
    return false;
  }

  constexpr int DW = 32;
  constexpr int DH = 24;

  int srcW = static_cast<int>(outImg.width);
  int srcH = static_cast<int>(outImg.height);
  for (int dy = 0; dy < DH; dy++) {
    int y0 = (dy * srcH) / DH;
    int y1 = ((dy + 1) * srcH) / DH;
    if (y1 <= y0) y1 = y0 + 1;
    for (int dx = 0; dx < DW; dx++) {
      int x0 = (dx * srcW) / DW;
      int x1 = ((dx + 1) * srcW) / DW;
      if (x1 <= x0) x1 = x0 + 1;
      uint32_t sumR = 0, sumG = 0, sumB = 0, cnt = 0;
      for (int sy = y0; sy < y1; sy++) {
        size_t rowOff = static_cast<size_t>(sy) * static_cast<size_t>(srcW) * 3;
        for (int sx = x0; sx < x1; sx++) {
          size_t idx = rowOff + static_cast<size_t>(sx) * 3;
          sumR += gSmallRgb888[idx];
          sumG += gSmallRgb888[idx + 1];
          sumB += gSmallRgb888[idx + 2];
          cnt++;
        }
      }
      if (cnt == 0) cnt = 1;
      float rf = static_cast<float>(sumR) / static_cast<float>(cnt);
      float gf = static_cast<float>(sumG) / static_cast<float>(cnt);
      float bf = static_cast<float>(sumB) / static_cast<float>(cnt);
      sRImg[dy][dx] = rf;
      sGImg[dy][dx] = gf;
      sBImg[dy][dx] = bf;
      sLuma[dy][dx] = 0.299f * rf + 0.587f * gf + 0.114f * bf;
    }
  }

  double cLumaSum = 0.0, cLumaSq = 0.0, bLumaSum = 0.0, bLumaSq = 0.0;
  double cEdgeSum = 0.0, bEdgeSum = 0.0, hEdgeSum = 0.0, vEdgeSum = 0.0;
  float cEdgeMax = 0.0f;
  int cEdgeHigh = 0, cCount = 0, bCount = 0;
  double cRSum = 0.0, cRSq = 0.0, cGSum = 0.0, cGSq = 0.0, cBSum = 0.0, cBSq = 0.0;
  double cSatSum = 0.0, cSatSq = 0.0, lapSum = 0.0, lapSq = 0.0;
  int skinCount = 0, darkLowerCount = 0, brightCount = 0;
  double qTl = 0.0, qTr = 0.0, qBl = 0.0, qBr = 0.0;
  double bTop = 0.0, bMid = 0.0, bBot = 0.0;

  for (int y = 0; y < DH; y++) {
    for (int x = 0; x < DW; x++) {
      float lum = sLuma[y][x];
      float dxVal = (x > 0) ? fabsf(lum - sLuma[y][x - 1]) : 0.0f;
      float dyVal = (y > 0) ? fabsf(lum - sLuma[y - 1][x]) : 0.0f;
      float ed = dxVal + dyVal;
      if (y >= 12 && lum < 55.0f) darkLowerCount++;
      if (lum > 200.0f) brightCount++;
      if (y < 12) {
        if (x < 16) qTl += ed; else qTr += ed;
      } else {
        if (x < 16) qBl += ed; else qBr += ed;
      }
      if (y < 8) bTop += lum;
      else if (y < 16) bMid += lum;
      else bBot += lum;

      bool inCenter = (y >= 6 && y < 18 && x >= 8 && x < 24);
      if (inCenter) {
        cCount++;
        cLumaSum += lum;
        cLumaSq += static_cast<double>(lum) * lum;
        cEdgeSum += ed;
        if (ed > cEdgeMax) cEdgeMax = ed;
        if (ed > 28.0f) cEdgeHigh++;
        hEdgeSum += dyVal;
        vEdgeSum += dxVal;

        float lap = 4.0f * lum - sLuma[y - 1][x] - sLuma[y + 1][x] - sLuma[y][x - 1] - sLuma[y][x + 1];
        lapSum += lap;
        lapSq += static_cast<double>(lap) * lap;

        float rf = sRImg[y][x], gf = sGImg[y][x], bf = sBImg[y][x];
        cRSum += rf; cRSq += static_cast<double>(rf) * rf;
        cGSum += gf; cGSq += static_cast<double>(gf) * gf;
        cBSum += bf; cBSq += static_cast<double>(bf) * bf;

        float mx = fmaxf(rf, fmaxf(gf, bf));
        float mn = fminf(rf, fminf(gf, bf));
        float sat = (mx - mn) / (mx + 1.0f);
        cSatSum += sat;
        cSatSq += static_cast<double>(sat) * sat;

        if (rf > 95.0f && gf > 40.0f && bf > 20.0f && rf > gf && rf > bf && fabsf(rf - gf) > 15.0f) {
          skinCount++;
        }
      } else {
        bCount++;
        bLumaSum += lum;
        bLumaSq += static_cast<double>(lum) * lum;
        bEdgeSum += ed;
      }
    }
  }

  auto calcStd = [](double sum, double sq, int n) -> float {
    if (n <= 0) return 0.0f;
    double mean = sum / n;
    double var = (sq / n) - (mean * mean);
    return (var > 0.0) ? static_cast<float>(sqrt(var)) : 0.0f;
  };

  float cMeanLuma = static_cast<float>(cLumaSum / cCount);
  float bMeanLuma = static_cast<float>(bLumaSum / bCount);
  float cEdgeMean = static_cast<float>(cEdgeSum / cCount);
  float bEdgeMean = static_cast<float>(bEdgeSum / bCount);
  float hEdgeMean = static_cast<float>(hEdgeSum / cCount);
  float vEdgeMean = static_cast<float>(vEdgeSum / cCount);
  double lapMean = lapSum / cCount;
  float lapVar = static_cast<float>(fmax(0.0, (lapSq / cCount) - (lapMean * lapMean)));

  outFeat[0]  = cMeanLuma;
  outFeat[1]  = calcStd(cLumaSum, cLumaSq, cCount);
  outFeat[2]  = bMeanLuma;
  outFeat[3]  = calcStd(bLumaSum, bLumaSq, bCount);
  outFeat[4]  = fabsf(cMeanLuma - bMeanLuma);
  outFeat[5]  = cEdgeMean;
  outFeat[6]  = cEdgeMax;
  outFeat[7]  = static_cast<float>(cEdgeHigh) / static_cast<float>(cCount);
  outFeat[8]  = bEdgeMean;
  outFeat[9]  = cEdgeMean / (bEdgeMean + 1.0f);
  outFeat[10] = hEdgeMean;
  outFeat[11] = vEdgeMean;
  outFeat[12] = hEdgeMean / (vEdgeMean + 1.0f);
  outFeat[13] = lapVar;
  outFeat[14] = static_cast<float>(cRSum / cCount);
  outFeat[15] = static_cast<float>(cGSum / cCount);
  outFeat[16] = static_cast<float>(cBSum / cCount);
  outFeat[17] = calcStd(cRSum, cRSq, cCount);
  outFeat[18] = calcStd(cGSum, cGSq, cCount);
  outFeat[19] = calcStd(cBSum, cBSq, cCount);
  outFeat[20] = static_cast<float>(cSatSum / cCount);
  outFeat[21] = calcStd(cSatSum, cSatSq, cCount);
  outFeat[22] = static_cast<float>(skinCount) / static_cast<float>(cCount);
  outFeat[23] = static_cast<float>(darkLowerCount) / static_cast<float>((DH / 2) * DW);
  outFeat[24] = static_cast<float>(brightCount) / static_cast<float>(DH * DW);
  outFeat[25] = static_cast<float>(qTl / 192.0);
  outFeat[26] = static_cast<float>(qTr / 192.0);
  outFeat[27] = static_cast<float>(qBl / 192.0);
  outFeat[28] = static_cast<float>(qBr / 192.0);
  outFeat[29] = static_cast<float>(bTop / 256.0);
  outFeat[30] = static_cast<float>(bMid / 256.0);
  outFeat[31] = static_cast<float>(bBot / 256.0);
  return true;
}
#endif

bool classifyFrame(
  camera_fb_t* fb,
  String& bestLabel,
  float& bestConf,
  float probs[4]
) {
  probs[0] = 0.0f;
  probs[1] = 0.0f;
  probs[2] = 0.0f;
  probs[3] = 0.0f;

#if USE_EDGE_IMPULSE_MODEL
  size_t neededLen = static_cast<size_t>(fb->width) * static_cast<size_t>(fb->height) * 3;
  if (eiSnapshotBuf == nullptr || eiSnapshotBufSize < neededLen) {
    if (eiSnapshotBuf != nullptr) {
      free(eiSnapshotBuf);
      eiSnapshotBuf = nullptr;
      eiSnapshotBufSize = 0;
    }
    eiSnapshotBuf = static_cast<uint8_t*>(
      psramFound() ? ps_malloc(neededLen) : malloc(neededLen)
    );
    if (eiSnapshotBuf != nullptr) {
      eiSnapshotBufSize = neededLen;
    }
  }

  if (eiSnapshotBuf != nullptr && fmt2rgb888(fb->buf, fb->len, PIXFORMAT_JPEG, eiSnapshotBuf)) {
    ei::image::processing::crop_and_interpolate_rgb888(
      eiSnapshotBuf,
      static_cast<int>(fb->width),
      static_cast<int>(fb->height),
      eiSnapshotBuf,
      EI_CLASSIFIER_INPUT_WIDTH,
      EI_CLASSIFIER_INPUT_HEIGHT
    );
    ei::signal_t signal;
    signal.total_length = EI_CLASSIFIER_INPUT_WIDTH * EI_CLASSIFIER_INPUT_HEIGHT;
    signal.get_data = &eiCameraGetData;

    ei_impulse_result_t result = {0};
    EI_IMPULSE_ERROR res = run_classifier(&signal, &result, false);
    if (res == EI_IMPULSE_OK) {
      bestConf = -1.0f;
      for (size_t ix = 0; ix < EI_CLASSIFIER_LABEL_COUNT; ix++) {
        String lbl = String(result.classification[ix].label);
        float val = result.classification[ix].value;
        if (lbl == "obstacle") probs[0] = val;
        else if (lbl == "tangan") probs[1] = val;
        else if (lbl == "tongkat") probs[2] = val;
        else if (lbl == "clear") probs[3] = val;
        if (val > bestConf) {
          bestConf = val;
          bestLabel = lbl;
        }
      }
      return true;
    }
  }
  bestLabel = "ei_error";
  bestConf = 0.0f;
  return false;
#elif USE_ONBOARD_CV_MODEL
  float feat[CV_MODEL_NUM_ALL_FEATURES];
  if (extractCvFeatures32x24(fb, feat)) {
    float probObs = predictObstacleForest(feat);
    float probClear = 1.0f - probObs;
    probs[0] = probObs;
    probs[3] = probClear;
    if (probObs >= 0.55f) {
      bestLabel = "obstacle";
      bestConf = probObs;
    } else {
      bestLabel = "clear";
      bestConf = probClear;
    }
    lastTreeLabel = bestLabel;
    lastTreeConf = bestConf;
    lastTreeProbObs = probObs;
    lastTreeProbClear = probClear;
    return true;
  }
  bestLabel = "cv_decode_err";
  bestConf = 0.0f;
  lastTreeLabel = bestLabel;
  lastTreeConf = 0.0f;
  lastTreeProbObs = 0.0f;
  lastTreeProbClear = 0.0f;
  return false;
#else
  (void)fb;
  bestLabel = "untrained_capture";
  bestConf = 0.0f;
  return true;
#endif
}

void printDecisionTreeMonitor(const char* source, size_t bytes, unsigned long now) {
#if USE_ONBOARD_CV_MODEL
  Serial.printf(
    "[CAM_DT t=%lums] src=%s | label=%s | conf=%.2f (obs=%.2f, clear=%.2f) | trees=%d | bytes=%u\n",
    now,
    source,
    lastTreeLabel.c_str(),
    lastTreeConf,
    lastTreeProbObs,
    lastTreeProbClear,
    CV_MODEL_NUM_TREES,
    static_cast<unsigned int>(bytes)
  );
#else
  Serial.printf(
    "[CAM_DT t=%lums] src=%s | label=%s | conf=%.2f | bytes=%u\n",
    now,
    source,
    lastTreeLabel.c_str(),
    lastTreeConf,
    static_cast<unsigned int>(bytes)
  );
#endif
}

void handleScanRequest(const String& rawLine) {
  int firstBrace = rawLine.indexOf('{');
  int lastBrace = rawLine.lastIndexOf('}');
  if (firstBrace < 0 || lastBrace <= firstBrace) {
    return;
  }

  String jsonSlice = rawLine.substring(firstBrace, lastBrace + 1);
  JsonDocument req;
  if (deserializeJson(req, jsonSlice)) {
    return;
  }
  if (req["cmd"].as<String>() != "SCAN") {
    return;
  }

  String eventId = req["event_id"].as<String>();
  if (eventId.length() == 0) {
    return;
  }

  camera_fb_t* fb = grabFrameFast(true);
  if (!fb) {
    char errBuf[16];
    snprintf(errBuf, sizeof(errBuf), "0x%x", static_cast<unsigned int>(lastCamErr));

    JsonDocument errRes;
    errRes["event_id"] = eventId;
    errRes["label"] = "camera_error";
    errRes["conf"] = 0.0f;
    errRes["cam_ok"] = false;
    errRes["err_code"] = (lastCamErr == ESP_OK) ? "fb_null" : errBuf;

    String out;
    serializeJson(errRes, out);
    MainLink.println(out);
    MainLink.flush();
    return;
  }

  digitalWrite(STATUS_LED_PIN, LOW);

  String label = "clear";
  float conf = 0.0f;
  float probs[4] = {0.0f, 0.0f, 0.0f, 0.0f};
  bool classifyOk = classifyFrame(fb, label, conf, probs);

  // Balas UART ke ESP32 Main lebih dulu (+ flush) agar vibrator D21 merespons instan
  JsonDocument res;
  res["event_id"] = eventId;
  res["label"] = label;
  res["conf"] = roundf(conf * 1000.0f) / 1000.0f;
  res["cam_ok"] = classifyOk;
  if (!classifyOk) {
    res["err_code"] = label;
  }
  JsonObject p = res["probs"].to<JsonObject>();
  p["obstacle"] = roundf(probs[0] * 1000.0f) / 1000.0f;
  p["tangan"] = roundf(probs[1] * 1000.0f) / 1000.0f;
  p["tongkat"] = roundf(probs[2] * 1000.0f) / 1000.0f;
  p["clear"] = roundf(probs[3] * 1000.0f) / 1000.0f;

  String resLine;
  serializeJson(res, resLine);
  MainLink.println(resLine);
  MainLink.flush();

  digitalWrite(STATUS_LED_PIN, HIGH);
  lastScanClassifyMs = millis();

  bool localSent = postFrameToLocalhost(eventId, label, conf, "uart_scan", fb->buf, fb->len);

  bool mqttSent = false;
  if (mqttClient.connected()) {
    String frameTopic = String("smartbelt/") + DEVICE_ID + "/frame/" + eventId;
    mqttSent = publishFrameChunked(frameTopic, fb->buf, fb->len);
  }

  printDecisionTreeMonitor("uart_scan", fb->len, lastScanClassifyMs);
  Serial.printf(
    "{\"cam_capture\":\"ok\",\"event_id\":\"%s\",\"bytes\":%u,\"label\":\"%s\",\"conf\":%.3f,\"local_sent\":%s,\"mqtt_sent\":%s}\n",
    eventId.c_str(),
    static_cast<unsigned int>(fb->len),
    label.c_str(),
    conf,
    localSent ? "true" : "false",
    mqttSent ? "true" : "false"
  );

  releaseFrameFast(fb);
}

void maybeRunSerialDecisionTreeMonitor(unsigned long now) {
  if (!cameraReady || MainLink.available() != 0) {
    return;
  }
  if ((now - lastCamSerialMonMs) < CAM_SERIAL_MON_INTERVAL_MS || (now - lastScanClassifyMs) < 450UL) {
    return;
  }
  lastCamSerialMonMs = now;

  camera_fb_t* fb = grabFrameFast(false);
  if (!fb) {
    Serial.printf("[CAM_DT t=%lums] src=live_mon | label=camera_fb_null\n", now);
    return;
  }

  String label = "clear";
  float conf = 0.0f;
  float probs[4] = {0.0f, 0.0f, 0.0f, 0.0f};
  classifyFrame(fb, label, conf, probs);
  printDecisionTreeMonitor("live_mon", fb->len, now);
  releaseFrameFast(fb);
}

void maybePushFallbackFrameToLocalhost(unsigned long now) {
  // Begitu klien stream (laptop/browser) terhubung ke :81/stream, hentikan push HTTP
  // agar 100% bandwidth WiFi dicurahkan ke stream MJPEG tanpa hambatan.
  if (gActiveStreamClients.load() > 0 || MainLink.available() != 0 || !cameraReady || !isLocalServerConfigured() || WiFi.status() != WL_CONNECTED) {
    return;
  }
  unsigned long interval = (localConsecutiveFails >= 3) ? LOCAL_BACKOFF_INTERVAL_MS : LOCAL_PUSH_INTERVAL_MS;
  if (now - lastLocalPushMs < interval) {
    return;
  }
  lastLocalPushMs = now;

  // Jangan buang frame ekstra (false) pada live push agar FPS tidak terpotong separuh
  camera_fb_t* fb = grabFrameFast(false);
  if (!fb) {
    localConsecutiveFails++;
    return;
  }

  localFrameSeq++;
  char evBuf[32];
  snprintf(evBuf, sizeof(evBuf), "live_%lu_%lu", localFrameSeq, now);
  String eventId(evBuf);
  bool localSent = postFrameToLocalhost(eventId, lastTreeLabel, lastTreeConf, "live_push", fb->buf, fb->len);

  if (!localSent || (localFrameSeq % 60 == 1)) {
    Serial.printf(
      "{\"cam_live_push\":\"%s\",\"http_code\":%d,\"target\":\"%s:%d\",\"seq\":%lu,\"bytes\":%u}\n",
      localSent ? "ok" : "fail",
      lastLocalHttpCode,
      activeServerHost.c_str(),
      activeServerPort,
      localFrameSeq,
      static_cast<unsigned int>(fb->len)
    );
  }

  releaseFrameFast(fb);
}

void setup() {
  WRITE_PERI_REG(RTC_CNTL_BROWN_OUT_REG, 0);

  Serial.begin(115200);
  delay(50);
  Serial.println("{\"boot\":\"esp32_cam_start\"}");

  pinMode(FLASH_LED_PIN, OUTPUT);
  digitalWrite(FLASH_LED_PIN, LOW);
  pinMode(STATUS_LED_PIN, OUTPUT);
  digitalWrite(STATUS_LED_PIN, HIGH);

  singleBufLock = xSemaphoreCreateMutex();

  MainLink.setRxBufferSize(1024);
  MainLink.begin(115200, SERIAL_8N1, CAM_UART_RX, CAM_UART_TX);

  if (!initCameraWarmStandby()) {
    Serial.printf(
      "{\"status\":\"cam_init_failed\",\"err\":\"0x%x\",\"psram\":%s,\"free_heap\":%lu}\n",
      lastCamErr,
      psramFound() ? "true" : "false",
      static_cast<unsigned long>(ESP.getFreeHeap())
    );
    blinkStatusLed(3, 150);
  } else {
    Serial.printf(
      "{\"status\":\"cam_high_fps_ready\",\"psram\":%s,\"fb_count\":%d,\"free_heap\":%lu}\n",
      psramFound() ? "true" : "false",
      activeFbCount,
      static_cast<unsigned long>(ESP.getFreeHeap())
    );
    blinkStatusLed(1, 40);
  }

  WiFi.persistent(false);
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  WiFi.setTxPower(WIFI_POWER_17dBm);
  lastWifiRetryMs = millis();

#if EMQX_USE_TLS
  netClient.setInsecure();
#endif
  netClient.setTimeout(2);
  mqttClient.setServer(EMQX_HOST, EMQX_PORT);
  mqttClient.setSocketTimeout(2);
  mqttClient.setKeepAlive(30);
  mqttClient.setBufferSize(512);
}

void loop() {
  // 1. Jalur bebas hambatan untuk UART SCAN dari ESP32 Main (Vibrator D21 instan)
  while (MainLink.available()) {
    char c = static_cast<char>(MainLink.read());
    if (c == '\n') {
      uartBuffer.trim();
      if (uartBuffer.length() > 0) {
        handleScanRequest(uartBuffer);
      }
      uartBuffer = "";
    } else if (c != '\r' && uartBuffer.length() < 512) {
      uartBuffer += c;
    }
  }

  // 2. Manajemen WiFi/Server, monitor Decision Tree tiap 500 ms, dan fallback push
  unsigned long now = millis();
  ensureNetworkAndServers(now);
  maybeRunSerialDecisionTreeMonitor(now);
  maybePushFallbackFrameToLocalhost(now);
}
