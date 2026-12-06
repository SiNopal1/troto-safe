#pragma once

// Salin berkas ini menjadi secrets.h sebelum melakukan upload ke ESP32 Main.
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
