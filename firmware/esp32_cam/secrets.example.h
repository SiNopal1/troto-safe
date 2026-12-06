#pragma once

// Salin berkas ini menjadi secrets.h sebelum melakukan upload ke ESP32-CAM.
// PERINGATAN: Jangan commit secrets.h ke Git atau menulisnya di laporan .docx.

#define WIFI_SSID "NAMA_WIFI_ATAU_HOTSPOT"
#define WIFI_PASS "PASSWORD_WIFI"

// Konfigurasi EMQX Cloud Serverless (TLS port 8883) atau Broker Lokal (1883)
#define EMQX_HOST "your-cluster.emqxsl.com"
#define EMQX_PORT 8883
#define EMQX_USE_TLS 1
#define EMQX_USER "username_emqx"
#define EMQX_PASS "password_emqx"

#define DEVICE_ID "belt-01"

// Server penerima kamera lokal di laptop (buka http://localhost:8000 di browser laptop)
// Ganti LOCAL_SERVER_HOST dengan IPv4 WiFi laptop saat tersambung ke WiFi yang sama.
#define LOCAL_SERVER_ENABLED 1
#define LOCAL_SERVER_HOST "10.60.102.32"
#define LOCAL_SERVER_PORT 8000
#define LOCAL_DISCOVERY_PORT 8001
#define LOCAL_PUSH_INTERVAL_MS 20UL
