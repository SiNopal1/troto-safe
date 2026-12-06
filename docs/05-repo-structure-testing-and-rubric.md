# 05. Struktur Repositori, Rencana Pengujian & Ketertelusuran Rubrik SIC Batch 8

Dokumen ini mendefinisikan struktur kode aktual di repositori, matriks skenario pengujian end-to-end, serta daftar periksa pemenuhan **Rubrik Penilaian 100%** untuk laporan `.docx` (tanpa slide) dan video demo `.mp4` (durasi 3-7 menit).

---

## 1. Struktur Folder Proyek Aktual

```text
oke-kita-lock-in/
├── .env.example                           # Template konfigurasi EMQX Cloud TLS, ambang jarak, SQLite, Gemini, Ollama
├── .gitignore                             # Mengabaikan .env, secrets.h, secrets.toml, frame runtime, & cache Python
├── README.md                              # Ringkasan sistem, panduan arsitektur PDF, dan instruksi eksekusi CLI
├── requirements.txt                       # Daftar paket Python (paho-mqtt, scikit-learn, streamlit, folium, google-genai, dll.)
│
├── docs/                                  # Dokumentasi teknis & generator PDF
│   ├── 01-system-architecture.md
│   ├── 02-data-ml-pipeline.md
│   ├── 03-iot-protocols-and-contracts.md
│   ├── 04-dashboard-and-llm-architecture.md
│   ├── 05-repo-structure-testing-and-rubric.md
│   ├── generate_architecture_pdf.py       # Skrip generator HTML -> PDF berkualitas visual tinggi via Chrome headless
│   └── Smart-Assistance-Belt-Architecture-Guide.pdf
│
├── firmware/                              # Kode mikrokontroler Dual-Board (Arduino IDE / PlatformIO)
│   ├── esp32_main/
│   │   ├── esp32_main.ino                 # Orkestrator HC-SR04 (median filter), NEO-6M, UART link, PWM getar, & EMQX
│   │   └── secrets.example.h
│   ├── esp32_cam/
│   │   ├── esp32_cam.ino                  # OV2640 Warm Standby, Edge Impulse 4 kelas (flag switch), UART res, & JPEG EMQX
│   │   └── secrets.example.h
│   └── esp32_cam_dataset_collector/
│       └── esp32_cam_dataset_collector.ino # Utilitas capture foto nyata 4 kelas dari sudut ikat pinggang 30 derajat
│
├── iot_bridge/                            # Penerima EMQX, sinkronisasi out-of-order, fallback GPS, & SQLite WAL
│   ├── __init__.py
│   ├── config.py                          # Loader .env & validator topik smartbelt/{device_id}/...
│   ├── storage.py                         # BeltStorage (journey_sessions, telemetry_events, UPSERT by event_id)
│   ├── emqx_worker.py                     # Subscriber Paho MQTT v2 TLS/TCP + approach_speed + RiskPredictor
│   └── dataset_logger.py                  # CLI perekam CSV nyata ke data/raw/ untuk training Scikit-learn
│
├── ml/                                    # Pipeline Machine Learning Scikit-learn (Risk Fusion 3 Kelas)
│   ├── __init__.py
│   ├── notebooks/
│   │   └── 01_eda_and_training_template.ipynb
│   └── src/
│       ├── __init__.py
│       ├── train_risk_model.py            # Cleaning, Stratified Split, RF/DT/KNN/LogReg -> joblib + metrics.json + CM PNG
│       └── risk_predictor.py              # Loader inferensi aman (melapor model_not_trained jika belum dilatih)
│
├── llm_assistant/                         # Asisten LLM Multimodal terisolasi dari sistem inti
│   ├── __init__.py
│   ├── context_builder.py                 # Grounded Context JSON + path frame obstacle terakhir dari SQLite
│   ├── providers.py                       # GeminiProvider (google-genai multimodal) & OllamaProvider (lokal)
│   └── guardrails.py                      # Anti-halusinasi, CircuitBreaker, fallback lokal, & safety disclaimer
│
├── dashboard/                             # Aplikasi Streamlit & Simulation Mode
│   ├── __init__.py
│   ├── simulator.py                       # WalkingSimulator (16 titik rute + frame berlabel [SIMULATION FRAME])
│   └── app.py                             # Dashboard 4 Tab (Live Monitor, Timeline Keluarga Folium, LLM, Evaluasi AI)
│
└── tests/                                 # Pengujian otomatis pytest (tanpa menulis dummy ke data/raw/)
    ├── test_storage_and_contracts.py
    ├── test_ml_pipeline.py
    └── test_llm_guardrails.py
```

---

## 2. Rencana Pengujian & Validasi Menyeluruh (Bagian H Panduan)

| ID Uji | Skenario Uji | Prosedur Pengujian | Hasil yang Diharapkan |
| :--- | :--- | :--- | :--- |
| **T-01** | **Keamanan Tegangan & Sensor Jarak** | Ukur pin `ECHO` HC-SR04 setelah divider `1k/2k ohm` memakai multimeter; gerakkan papan di jarak 40 cm, 120 cm, 250 cm. | Tegangan masuk ke `GPIO 19` `<= 3.35V`; pembacaan jarak di Serial Monitor akurat stabil lewat median filter 5 sampel. |
| **T-02** | **Diskriminasi CV: Tangan vs Tongkat vs Obstacle** | Posisikan secara bergantian **tangan**, **tongkat putih**, dan **obstacle** (kardus/ranting di ketinggian dada) pada jarak `60-140 cm`. | Model Edge Impulse mengenali kelas masing-masing; motor getar **MATI** untuk `tangan`/`tongkat`/`clear`, dan **BERGETAR** hanya untuk `obstacle` (`conf >= 0.60`). |
| **T-03** | **Haptic PWM Adaptif** | Uji obstacle di jarak `120 cm` (`80-180 cm`) lalu dekatkan ke `60 cm` (`<80 cm`). | Jarak `120 cm` menghasilkan `medium_pulse` (PWM ~55%); jarak `60 cm` berpindah ke `fast_pulse` (PWM ~95%). |
| **T-04** | **Dual-Cadence EMQX & Join `event_id`** | Biarkan zona bersih selama 12 detik, lalu hadirkan obstacle mendadak. | Kondisi bersih mengirim paket foto + JSON tiap **3 detik** (`periodic_3s`); hadirnya obstacle langsung mengirim paket **<500 ms** (`object_event`) dan foto JPEG tergabung rapi dengan baris SQLite. |
| **T-05** | **Timeline Perjalanan Keluarga & Fallback Indoor** | Bawa sabuk keluar ruangan hingga `gps_fix=true`, lalu masuk ke ruangan dan kirim koordinat `phone_gps` dari sidebar dashboard. | Tab 2 Folium menggambar garis rute kontinu, menandai pin merah pada titik obstacle, dan klik event menampilkan foto, jam, jarak, lokasi, CV, & aksi getar. |
| **T-06** | **Simulation Mode (Tanpa Hardware/EMQX)** | Putuskan broker EMQX, jalankan `streamlit run dashboard/app.py`, aktifkan *Simulation Mode*, dan jalankan rute demo 16 titik. | Seluruh 4 tab berjalan lancar; frame berlabel `[SIMULATION FRAME]` tampil jelas; peta timeline & grafik jarak terbarui real-time. |
| **T-07** | **Ketahanan Fault-Injection (Internet/LLM Mati)** | Kosongkan `GEMINI_API_KEY` atau matikan koneksi internet, lalu coba bertanya di Tab 3 dan hadirkan obstacle di sabuk. | Getar lokal sabuk tidak terganggu sedikit pun; Tab 3 otomatis fallback ke **Ollama** atau **Ringkasan Lokal** tanpa crash. |
| **T-08** | **Anti-Halusinasi LLM saat Data Kosong & Evaluasi 4 Metrik** | Uji Tab 3 saat SQLite kosong; setelah >=150 baris CSV nyata terkumpul, jalankan `train_risk_model.py`. | Saat kosong assistant menyatakan data belum tersedia; `train_risk_model.py` menghasilkan Accuracy, Precision, Recall, F1, dan `confusion_matrix.png`. |

---

## 3. Matriks Ketertelusuran Rubrik Penilaian SIC Batch 8 (100%)

| Kategori (Bobot) | Rincian Penilaian | Bukti Implementasi pada Proyek Ini |
| :--- | :--- | :--- |
| **Project Structure (10%)** | Ide & relevansi (5%) | Masalah nyata tunanetra (*overhanging obstacles* dada ke atas) dijawab spesifik oleh sabuk ultrasonik miring + CV + haptic. |
| | Pemilihan komponen (5%) | Dual-board ESP32 + ESP32-CAM, HC-SR04/JSN-SR04T, NEO-6M, MOSFET + 1N4007, estimasi tambahan **Rp315rb-505rb** (`<= Rp1.000.000`). |
| **Project Implementation (50%)** | Rangkaian hardware (20%) | Pinout bebas strapping/ADC2, divider 1k/2k ohm pelindung GPIO, driver transistor motor getar, dan wiring rapi di breadboard/casing. |
| | Kode, integrasi IoT, & fungsionalitas AI/ML (30%) | Edge Impulse 4 kelas on-device + Scikit-learn Risk Fusion 4 metrik wajib, pengiriman EMQX dual-topic (`telemetry` + `frame/{event_id}`), Streamlit Live + Timeline Keluarga + Simulation Mode + Multimodal LLM terisolasi. |
| **Documentation & Teamwork (40%)** | Struktur laporan `.docx` (8%) | 14 bagian wajib sesuai panduan (Cover hingga Pengembangan Lanjutan, format Word **tanpa slide**). |
| | Kejelasan penulisan & logika sistem (7%) | Tersedia diagram arsitektur, alur Dual-Cadence, penjelasan logika (bukan copy-paste kode mentah), dan PDF visual `Smart-Assistance-Belt-Architecture-Guide.pdf`. |
| | Kontribusi anggota team (5%) | Pembagian 4 peran jelas: (1) Hardware & Firmware ESP32 Main, (2) Edge Impulse Vision & ESP32-CAM, (3) EMQX Bridge, Scikit-learn & Streamlit Timeline, (4) Integrasi LLM, Pengujian, Laporan `.docx` & Video `.mp4`. |
| | Kualitas video demo `.mp4` (20%) | Durasi **3-7 menit** mencakup: perkenalan, use-case tunanetra, wiring sabuk, alur data, live inference (tangan vs tongkat vs obstacle), respons motor getar + Streamlit Timeline Keluarga, dan demo singkat LLM. |
