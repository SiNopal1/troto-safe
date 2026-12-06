# Smart Assistance Belt untuk Tunanetra (SIC Batch 8 - Selection Phase 3)

Sistem **Smart Assistance** berbentuk **ikat pinggang wearable** (*wearable belt*) untuk membantu penyandang tunanetra mendeteksi objek mengambang dari ketinggian **dada ke atas** (*overhanging obstacles* seperti ranting pohon, kanopi, papan nama, dan pipa) yang tidak terdeteksi oleh tongkat tunanetra konvensional.

Arsitektur ini dirancang untuk **Study Case Guidance: Selection Phase 3 - AI: Crafting Thoughts for Machines (Samsung Innovation Campus Batch 8)** dengan desain Dual-Board (**ESP32 Main + ESP32-CAM**), Dual-AI (**Onboard Feature-Selected Random Forest CV + Scikit-learn Risk Fusion**), **EMQX MQTT Bridge**, **SQLite WAL**, **Dashboard Streamlit** lengkap dengan **Timeline Perjalanan Keluarga**, serta **Customer Service AI LLM** berbasis konteks **50 data terakhir**.

---

## Ringkasan Alur & Tech Stack

| Lapisan Sistem | Tech Stack & Komponen | Fungsi Utama |
| :--- | :--- | :--- |
| **Wearable Hardware (Dual-Board)** | **ESP32 Main** + **ESP32-CAM (OV2640)** + **HC-SR04** (`TRIG=D18`, `ECHO=D19` via pembagi tegangan `1k+2k ohm`) + **GPS NEO-6M** (`D16/D17`) + **Aktuator / Relay (`D22`)** | Pengukuran jarak `2.0 - 180.0 cm`, pemicu kamera UART, aktivasi getar/buzzer penuh pada `D22` (tahan `1,5 detik` pasca-hambatan), dan pelacakan lokasi. |
| **Computer Vision Onboard** | **ESP32-CAM** (`esp_jpeg_decode` + Top-16 fitur CV terpilih -> `obstacle_cv_model.h`, 24 tree) + native `esp_http_server` (`:81/stream` MJPEG) | Klasifikasi lokal `obstacle` vs `clear` (`conf >= 0.55`) dalam beberapa milidetik, pemantauan `[CAM_DT]` tiap `500 ms`, dan live stream ke `localhost:8000`. |
| **Risk Fusion ML** | **Python + Scikit-learn** (`RandomForest` / `DecisionTree` / `KNN` / `LogisticRegression`) | Klasifikasi tingkat risiko 3 kelas (`Aman`, `Waspada`, `Bahaya`) dari jarak, kecepatan mendekat, dan probabilitas CV. |
| **IoT Bridge & Broker** | **EMQX Cloud Serverless** (`TLS 8883`) / **EMQX Broker (`1883`)** + `iot_bridge/serial_to_emqx.py` + `iot_bridge/emqx_worker.py` | Mengekspor pembacaan Serial Monitor `esp32_main.ino` maupun telemetri langsung ke EMQX (`smartbelt/{device_id}/telemetry`) lalu disimpan ke SQLite WAL. |
| **Backend & Storage** | Python `iot_bridge` (`paho-mqtt`), **SQLite WAL** (`data/runtime/telemetry.db`), server kamera lokal (`iot_bridge/local_cam_server.py`) | Join telemetri dan foto JPEG secara asinkron (*out-of-order safe*) via `event_id` serta fallback GPS HP saat indoor. |
| **Dashboard & Customer Service AI** | **Streamlit** + **Folium** + **Plotly** + **Gemini / Ollama Fallback** (`llm_assistant/`) | Live Monitor, Timeline & Peta Keluarga, **Customer Service AI (konteks 50 data terakhir + ekspor CSV)**, Evaluasi Model, serta Simulation Mode. |

---

## Ringkasan Wiring Hardware (ESP32 Main & ESP32-CAM)

| Komponen | Pin Komponen | Pin ESP32 Main | Keterangan |
| :--- | :--- | :--- | :--- |
| **Ultrasonik HC-SR04** | `VCC` / `GND` / `TRIG` / `ECHO` | `VIN (5V)` / `GND` / **`D18`** / **`D19`** | `ECHO` (`5V`) wajib melewati pembagi tegangan `1k ohm` + `2k ohm` ke `D19` (`3.3V`) |
| **Vibrator / Buzzer / Relay** | Signal (`+` / `IN1`) & `-` | **`D22` (`GPIO 22`)** & `GND` | Active-HIGH (`ON = 3.3V`, `OFF = 0V`), menahan getaran `1,5 detik` setelah hambatan hilang |
| **UART ke ESP32-CAM** | `GPIO 13` (RX) / `GPIO 14` (TX) | **`D26` (`TX1`)** / **`D27` (`RX1`)** | Kabel silang + wajib hubungkan **`GND`** bersama |
| **GPS NEO-6M (UART2)** | `TX` / `RX` | **`D16` (`RX2`)** / **`D17` (`TX2`)** | Kabel silang; butuh area terbuka / tepi jendela untuk `FIX` |
| **Always-ON `3.3V` Pin** | `+` | **`D32` (`GPIO 32`)** | Output `HIGH` (`3.3V`) selalu menyala |

```text
HC-SR04 [ECHO] ----[ R1 = 1 kOhm ]----+----> ESP32 [D19 / GPIO 19]
                                      |
                                 [ R2 = 2 kOhm ]
                                      |
                                     GND
```

---

## Struktur Direktori Utama

- `firmware/esp32_main/`: Kode orkestrator ESP32 Main (`esp32_main.ino`) & template `secrets.example.h`.
- `firmware/esp32_cam/`: Kode kamera streaming & CV onboard (`esp32_cam.ino`, `obstacle_cv_model.h`) & template `secrets.example.h`.
- `iot_bridge/`: `serial_to_emqx.py`, `emqx_worker.py`, `local_cam_server.py`, `storage.py`, `config.py`, `dataset_logger.py`.
- `dashboard/`: Aplikasi Streamlit 4 tab (`app.py`) dan simulator 16 titik (`simulator.py`).
- `llm_assistant/`: `context_builder.py` (konteks 50 data terakhir + statistik tren), `guardrails.py` (Customer Service AI & anti-halusinasi), `providers.py`.
- `ml/`: Skrip *feature selection* CV (`src/train_cv_feature_selection.py`), training Risk Fusion (`src/train_risk_model.py`), dan artefak evaluasi (`artifacts/`).
- `tests/`: Pengujian unit & kontrak menggunakan `pytest`.
- `docs/`: Dokumentasi teknis & PDF Panduan Arsitektur ([docs/Smart-Assistance-Belt-Architecture-Guide.pdf](docs/Smart-Assistance-Belt-Architecture-Guide.pdf)).

---

## Cara Menjalankan Sistem

### 1. Persiapan Awal (Sekali Saja)
```powershell
pip install -r requirements.txt
Copy-Item .env.example .env
Copy-Item firmware/esp32_main/secrets.example.h firmware/esp32_main/secrets.h
Copy-Item firmware/esp32_cam/secrets.example.h firmware/esp32_cam/secrets.h
```
Edit `.env`, `firmware/esp32_main/secrets.h`, dan `firmware/esp32_cam/secrets.h` sesuai kredensial WiFi, EMQX, dan Gemini API Anda. *(Berkas `.env` dan `secrets.h` diabaikan oleh `.gitignore` dan **tidak boleh** di-commit ke GitHub).*

### 2. Menjalankan Pengujian Otomatis (`pytest`)
```powershell
python -m pytest -v tests/
```

### 3. Menjalankan Bridge Serial `esp32_main.ino` -> EMQX -> Streamlit (Lokal Windows)
Tutup tab Serial Monitor di Arduino IDE agar port COM tidak bentrok, lalu buka 3 terminal PowerShell:

```powershell
# Terminal 1: Kirim data Serial Monitor ESP32 Main (mis. COM8) ke broker EMQX
python -m iot_bridge.serial_to_emqx --serial-port COM8 --broker broker.emqx.io --port 1883 --no-tls

# Terminal 2: Dengarkan EMQX lalu simpan ke SQLite WAL
python -m iot_bridge.emqx_worker

# Terminal 3: Jalankan Dashboard Streamlit & Customer Service AI (50 data terakhir)
python -m streamlit run dashboard/app.py
```
*(Opsional)* Untuk melihat live MJPEG feed ESP32-CAM di `http://localhost:8000`:
```powershell
python -m iot_bridge.local_cam_server
```

### 4. Menjalankan Backend & Streamlit di Google Colab
1. Pastikan data dari ESP32 atau laptop diteruskan ke **EMQX Cloud / Public Broker** (`iot_bridge.serial_to_emqx` di laptop atau langsung dari firmware via `secrets.h`).
2. Di Google Colab, clone repo ini, install `requirements.txt`, atur `os.environ` (`EMQX_*`, `GEMINI_API_KEY` dari Colab Secrets), lalu jalankan `python -m iot_bridge.emqx_worker &` dan `streamlit run dashboard/app.py --server.port 8501 --server.headless true &`, kemudian ekspos port `8501` dengan `cloudflared tunnel --url http://localhost:8501`.

### 5. Panduan Arsitektur PDF
- [docs/Smart-Assistance-Belt-Architecture-Guide.pdf](docs/Smart-Assistance-Belt-Architecture-Guide.pdf) *(dapat dibuat ulang dengan `python docs/generate_architecture_pdf.py`)*.
