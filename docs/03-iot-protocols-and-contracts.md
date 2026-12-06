# 03. Protokol Komunikasi IoT, Pinout Hardware & Kontrak EMQX

Dokumen ini mengunci spesifikasi perakitan perangkat keras **Dual-Board Wearable Belt**, keselamatan kelistrikan pin GPIO, daftar estimasi komponen tambahan (di bawah batas Rp1.000.000,-), protokol UART ringan antar-ESP32, kontrak topik & payload **EMQX Cloud Serverless**, serta diagram alur *dual-cadence*.

---

## 1. Spesifikasi Hardware, Keamanan Wiring & Pinout Final

### A. Aturan Keselamatan Kelistrikan (Wajib)
1. **Voltage Divider Pin ECHO HC-SR04 (`5V -> 3.3V`)**: Modul HC-SR04 beroperasi pada `VCC 5V` (`VIN` ESP32) dan mengeluarkan sinyal `ECHO 5V`. Jangan menghubungkan `ECHO` langsung ke `GPIO 19` ESP32! Pasang resistor **1k ohm** seri dari `ECHO` ke `GPIO 19` dan resistor **2k ohm** dari `GPIO 19` ke `GND` (tegangan puncak turun aman menjadi `~3.33V`). *(Jika memakai tipe 3.3V-compatible seperti HC-SR04P atau RCWL-1601 di `3V3`, sesuaikan tanpa divider).*
2. **Driver Motor Getar + Dioda Flyback**: Arus motor getar (60-90 mA) melebihi kapasitas aman GPIO ESP32 (maks. ~12-20 mA) dan menghasilkan lonjakan induktif (*back-EMF*). Wajib gunakan transistor NPN **`2N2222` / MOSFET N-Channel** (basis/gate dari `GPIO 25` lewat resistor `1k ohm`) dan **dioda flyback `1N4007`** paralel terbalik pada kaki motor.
3. **Common Ground**: Seluruh perangkat (Power Bank 5V, ESP32 Main, ESP32-CAM, HC-SR04, GPS NEO-6M, Motor Getar) **wajib berbagi jalur `GND` yang sama** agar sinyal UART dan pembacaan sensor stabil.
4. **Menghindari Pin Strapping & ADC2**: Pin UART ke kamera memakai `GPIO 26/27` pada ESP32 Main dan `GPIO 13/14` pada ESP32-CAM, bebas dari konflik boot strapping (`GPIO 0/2/12/15`).

### B. Tabel Pinout Terkunci Dual-Board

| Papan | Komponen | Pin Modul | Pin GPIO | Catatan Teknis |
| :--- | :--- | :--- | :--- | :--- |
| **ESP32 Main** | Ultrasonik HC-SR04 / JSN-SR04T | `VCC` / `GND` | `VIN (5V)` / `GND` | Dipasang di gesper sabuk miring ~30 derajat ke atas |
| **ESP32 Main** | Ultrasonik HC-SR04 | `TRIG` | `GPIO 18` | Output trigger 10 us |
| **ESP32 Main** | Ultrasonik HC-SR04 | `ECHO` | `GPIO 19` | **Wajib lewat pembagi tegangan 1k ohm + 2k ohm** |
| **ESP32 Main** | GPS NEO-6M | `VCC` / `GND` | `3V3` (atau `5V` sesuai modul) / `GND` | Pastikan antena keramik menghadap ke atas/luar sabuk |
| **ESP32 Main** | GPS NEO-6M | `TX` -> `RX2` / `RX` <- `TX2` | `GPIO 16` / `GPIO 17` | `HardwareSerial(2)` pada `9600 baud` |
| **ESP32 Main** | Motor Getar Haptic | `PWM Control` | `GPIO 25` | LEDC PWM ke Base `2N2222` (via `1k ohm`) + Dioda `1N4007` |
| **ESP32 Main** | Link UART ke ESP32-CAM | `TX1` / `RX1` | `GPIO 26` / `GPIO 27` | `HardwareSerial(1)` `115200 baud` silang (`TX1 -> RX CAM`, `RX1 <- TX CAM`) |
| **ESP32-CAM** | Link UART dari ESP32 Main | `U1_RX` / `U1_TX` | `GPIO 13` / `GPIO 14` | Menyisakan `GPIO 1/3` bebas untuk serial monitor USB |
| **ESP32-CAM** | Catu Daya | `5V` / `GND` | `5V` (bukan `3V3`) / `GND` | Gunakan pin `5V` langsung dari power bank 2A agar WiFi + kamera tidak *brownout* |

### C. Estimasi Biaya Tambahan Hardware (Batas Maksimal SIC Batch 8: Rp1.000.000,-)

| Komponen Tambahan | Qty | Estimasi Harga (IDR) |
| :--- | :---: | :--- |
| ESP32-CAM (OV2640 + MB Programmer USB) | 1 | Rp110.000 - Rp160.000 |
| Sensor Ultrasonik HC-SR04 / JSN-SR04T | 1 | Rp15.000 - Rp45.000 |
| Modul GPS NEO-6M + Antena Keramik | 1 | Rp65.000 - Rp95.000 |
| Coin Vibration Motor + Transistor `2N2222` + Dioda `1N4007` + Resistor | 1 set | Rp25.000 - Rp35.000 |
| Power Bank 5V Min. 2A + Sabuk Kain/3D Mount + Kabel Jumper | 1 set | Rp100.000 - Rp170.000 |
| **Total Estimasi Tambahan** | - | **Rp315.000 - Rp505.000** *(Aman <= Rp1.000.000,-)* |

---

## 2. Protokol UART Dual-Board (Zero JPEG over UART)

ESP32 Main dan ESP32-CAM bertukar JSON satu baris (**NDJSON**, `115200 baud`). Gambar JPEG **tidak pernah** dikirim lewat UART agar respons getar tetap di bawah `500 ms`.

- **Permintaan ESP32 Main -> ESP32-CAM (`TX1=26` -> `RX=13`)**:
  ```json
  {"cmd":"SCAN","event_id":"belt01-000142","trigger":"object_event","dist":72.4}
  ```
- **Balasan Instan ESP32-CAM -> ESP32 Main (`TX=14` -> `RX1=27`)**:
  ```json
  {"event_id":"belt01-000142","label":"obstacle","conf":0.92,"probs":{"obstacle":0.92,"tangan":0.03,"tongkat":0.02,"clear":0.03},"cam_ok":true}
  ```

---

## 3. Kontrak Topik EMQX & Aturan Dual-Cadence

Arsitektur memakai **EMQX Cloud Serverless** (`TLS port 8883`) dan mendukung fallback ke broker **EMQX Lokal** (`port 1883`) cukup lewat pengubahan `.env`.

### Hierarki Topik EMQX

| Topik | Pengirim -> Penerima | QoS | Retain | Payload & Peran |
| :--- | :--- | :---: | :---: | :--- |
| `smartbelt/{device_id}/telemetry` | ESP32 Main -> `emqx_worker.py` | `1` | `false` | JSON lengkap: `event_id`, `trigger_type`, `distance_cm`, GPS, hasil CV (`cv_label`, `cv_confidence`, `cv_probs`), dan status getar (`vibrating`, `pwm_duty`, `haptic_pattern`). |
| `smartbelt/{device_id}/frame/{event_id}` | ESP32-CAM -> `emqx_worker.py` | `0` | `false` | Biner JPEG mentah (`QVGA 320x240`, `~5-12 KB`). Dihubungkan dengan telemetri oleh `emqx_worker.py` via `event_id`. |
| `smartbelt/{device_id}/phone_gps` | Smartphone / Injector -> `emqx_worker.py` | `1` | `true` | Fallback koordinat GPS saat pengguna berada di dalam ruangan (`gps_fix = false`). |
| `smartbelt/{device_id}/status` | ESP32 Main / Broker LWT -> Dashboard | `1` | `true` | Status perangkat `online` saat konek, dan otomatis `offline` lewat *Last Will and Testament* saat terputus. |

### Aturan Dual-Cadence (Normal 3 Detik + Otomatis saat Objek)
1. **Normal Heartbeat (`periodic_3s`)**: Saat jalur dada ke atas aman (`distance_cm > 180 cm` atau tidak ada objek), sistem mengirim paket telemetri + foto JPEG sekali setiap **3 detik** (`HEARTBEAT_SEC=3`) untuk memperbarui Live Monitor dan menggambar titik hijau pada Timeline Keluarga.
2. **Deteksi Objek Instan (`object_event`)**: Begitu jarak terfilter masuk ke rentang **`15 cm <= distance_cm <= 180 cm`**, sistem langsung memicu kamera & mengirim laporan ke EMQX secara otomatis tanpa menunggu 3 detik, dibatasi *cooldown* **500 ms** (`EVENT_COOLDOWN_MS=500`) agar buffer kamera dan kuota EMQX Cloud tetap aman.

### Contoh Payload JSON `smartbelt/{device_id}/telemetry`
```json
{
  "schema_version": "1.0",
  "event_id": "belt01-000142",
  "device_id": "belt-01",
  "seq": 142,
  "uptime_ms": 184210,
  "trigger_type": "object_event",
  "distance_cm": 72.4,
  "gps_fix": true,
  "lat": -6.89148,
  "lon": 107.61066,
  "location_source": "gps_neo6m",
  "cv_label": "obstacle",
  "cv_confidence": 0.92,
  "cv_probs": {
    "obstacle": 0.92,
    "tangan": 0.03,
    "tongkat": 0.02,
    "clear": 0.03
  },
  "vibrating": true,
  "pwm_duty": 242,
  "haptic_pattern": "fast_pulse"
}
```

---

## 4. Diagram Sekuens Closed-Loop (*Dual-Cadence*)

```mermaid
sequenceDiagram
    autonumber
    participant US as "HC-SR04 (30 deg)"
    participant E as "ESP32 Main"
    participant C as "ESP32-CAM (Edge Impulse)"
    participant V as "Motor Getar PWM"
    participant Q as "EMQX Broker"
    participant W as "emqx_worker.py + SQLite"
    participant S as "Streamlit Dashboard"

    Note over US,S: Skenario A: Objek Terdeteksi (Otomatis Instan, cooldown 500 ms)
    US->>E: Jarak terukur 72.4 cm (<= 180 cm)
    E->>C: UART SCAN {event_id, trigger: "object_event", dist: 72.4}
    C->>C: Capture QVGA & run_classifier() (~250 ms)
    C-->>E: UART RES {event_id, label: "obstacle", conf: 0.92}
    E->>V: Aktifkan Getar PWM Cepat 95% (label == obstacle & dist < 80 cm)
    par Publish Paralel ke EMQX
        E->>Q: Publish telemetry JSON ke smartbelt/belt-01/telemetry
    and
        C->>Q: Publish binary JPEG ke smartbelt/belt-01/frame/belt01-000142
    end
    Q->>W: Deliver telemetry & JPEG (urutan bebas)
    W->>W: Join by event_id + Scikit-learn Risk Fusion -> SQLite & .jpg
    S->>W: Tampilkan Live Monitor & Pin Merah Timeline Keluarga

    Note over US,S: Skenario B: Heartbeat Normal (Setiap 3 Detik)
    E->>C: UART SCAN {event_id, trigger: "periodic_3s", dist: 240.0}
    C-->>E: UART RES {event_id, label: "clear", conf: 0.95}
    E->>V: Motor Getar OFF (0%)
    E->>Q: Publish telemetry JSON (periodic_3s)
    C->>Q: Publish binary JPEG ke frame/{event_id}
    W->>S: Simpan titik hijau perjalanan di Timeline Keluarga
```
