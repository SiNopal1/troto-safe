# Smart Assistance Belt untuk Tunanetra (SIC Batch 8 - Selection Phase 3)

Sistem **Smart Assistance** berbentuk **ikat pinggang wearable** (*wearable belt*) untuk membantu penyandang tunanetra mendeteksi objek mengambang dari ketinggian **dada ke atas** (*overhanging obstacles* seperti ranting pohon, kanopi, papan nama, dan pipa) yang tidak terdeteksi oleh tongkat tunanetra konvensional.

Arsitektur ini dirancang khusus memenuhi seluruh ketentuan **Study Case Guidance: Selection Phase 3 - AI: Crafting Thoughts for Machines (Samsung Innovation Campus Batch 8)** dengan desain Dual-Board, Dual-AI (Edge Impulse + Scikit-learn), EMQX Cloud Serverless, Dashboard Streamlit lengkap dengan **Timeline Perjalanan Keluarga**, serta **Asisten LLM Multimodal**.

---

## Ringkasan Alur & Tech Stack Terkunci

| Lapisan Sistem | Tech Stack & Komponen | Fungsi Utama |
| :--- | :--- | :--- |
| **Wearable Hardware (Dual-Board)** | **ESP32 Main** + **ESP32-CAM (OV2640 Warm Standby)** + **HC-SR04 / JSN-SR04T** (miring ~30 derajat, 30-180 cm) + **GPS NEO-6M** + **Motor Getar PWM (MOSFET + 1N4007)** | Deteksi jarak dada ke atas, identifikasi CV cepat (`<400 ms`), pemicu getar PWM adaptif lokal, dan pelacakan lokasi outdoor. |
| **Computer Vision (Edge AI)** | **Edge Impulse** (`96x96` MobileNet/FOMO, EON Compiler `int8`) di **ESP32-CAM** | Membedakan 4 kelas secara lokal: `obstacle`, `tangan`, `tongkat`, `clear`. Getar aktif **hanya** untuk `obstacle` (`conf >= 0.60`). |
| **Risk Fusion ML** | **Python + Scikit-learn** (`RandomForest` / `DecisionTree` / `KNN` / `LogisticRegression`) | Klasifikasi tingkat risiko 3 kelas (`Aman`, `Waspada`, `Bahaya`) dari jarak, kecepatan mendekat, dan probabilitas CV, lengkap dengan 4 metrik wajib SIC Batch 8. |
| **IoT Broker & Cadence** | **EMQX Cloud Serverless** (TLS 8883, fallback EMQX lokal 1883) | Mengirim JSON telemetri ringan & foto JPEG `QVGA 320x240` (`~5-12 KB`) setiap **3 detik** (`periodic_3s`) dan **instan saat objek terdeteksi** (`object_event`, cooldown `500 ms`). |
| **Backend & Storage** | Python `iot_bridge` (`paho-mqtt`), **SQLite WAL** (`telemetry.db`), penyimpanan frame `.jpg` lokal | Menyatukan telemetri dan foto JPEG secara asinkron (*out-of-order safe*) via `event_id` serta fallback GPS smartphone saat indoor. |
| **Dashboard & Timeline Keluarga** | **Streamlit** + **Folium** (peta rute) + **Plotly** + **Simulation Mode** | Live monitor (foto, jarak, lokasi, CV, getar), timeline rute perjalanan keluarga, evaluasi model, serta mode simulasi tanpa hardware/EMQX. |
| **Asisten LLM (Opsional)** | **Google Gemini API** (`gemini-2.5-flash` multimodal teks + foto obstacle terakhir) + fallback **Ollama** lokal | Menjawab pertanyaan keluarga secara *grounded* berbasis SQLite, dilindungi *circuit breaker*, anti-halusinasi, dan *safety disclaimer*. |

---

## Panduan Arsitektur (PDF & Markdown)

- **Panduan Arsitektur Visual (PDF)**: [docs/Smart-Assistance-Belt-Architecture-Guide.pdf](docs/Smart-Assistance-Belt-Architecture-Guide.pdf) *(dapat digenerate ulang dengan `python docs/generate_architecture_pdf.py`)*

| Dokumen Teknis | Isi Utama | Tautan |
| :--- | :--- | :--- |
| **01. System Architecture** | Desain Dual-Board, Dual-AI, alur end-to-end, strategi *Zero JPEG over UART*, dan trade-off desain | [docs/01-system-architecture.md](docs/01-system-architecture.md) |
| **02. Data & ML Pipeline** | Akuisisi foto nyata 4 kelas Edge Impulse, akuisisi CSV nyata Risk Fusion Scikit-learn, evaluasi 4 metrik, dan kebijakan anti *rule-based* | [docs/02-data-ml-pipeline.md](docs/02-data-ml-pipeline.md) |
| **03. IoT Protocols & Contracts** | Pinout ESP32 Main & ESP32-CAM, keamanan kelistrikan (voltage divider 1k/2k & MOSFET + 1N4007), estimasi BOM `<= Rp1.000.000`, topik EMQX, skema JSON, dan diagram sekuens | [docs/03-iot-protocols-and-contracts.md](docs/03-iot-protocols-and-contracts.md) |
| **04. Dashboard & LLM Architecture** | Skema SQLite WAL (`journey_sessions`, `telemetry_events`), 4 tab Streamlit & Timeline Keluarga, serta arsitektur LLM Multimodal + fallback Ollama | [docs/04-dashboard-and-llm-architecture.md](docs/04-dashboard-and-llm-architecture.md) |
| **05. Repo Structure, Testing & Rubric** | Struktur folder kode aktual, skenario pengujian (`T-01` s.d. `T-08`), dan pemetaan rubrik SIC Batch 8 (`.docx` & `.mp4`) | [docs/05-repo-structure-testing-and-rubric.md](docs/05-repo-structure-testing-and-rubric.md) |

---

## Cara Menjalankan Sistem

### 1. Persiapan Lingkungan Python
```powershell
pip install -r requirements.txt
Copy-Item .env.example .env
# Edit .env sesuai kredensial EMQX Cloud Serverless dan Gemini API (opsional)
```

### 2. Menjalankan Pengujian Otomatis (`pytest`)
```powershell
python -m pytest -v tests/
```

### 3. Menjalankan Dashboard Streamlit (Termasuk Simulation Mode Tanpa Hardware)
```powershell
streamlit run dashboard/app.py
```
Di sidebar, aktifkan **Simulation Mode** untuk mensimulasikan rute perjalanan 16 titik, memicu skenario *obstacle dekat/sedang*, *tangan*, *tongkat*, maupun *heartbeat 3 detik*, serta mencoba Peta Timeline Keluarga dan Asisten LLM.

### 4. Menjalankan Worker Penerima EMQX (Untuk Hardware Nyata)
```powershell
python -m iot_bridge.emqx_worker
```

### 5. Merekam Dataset Nyata & Melatih Model Scikit-learn
```powershell
# Rekam baris data nyata dari EMQX atau USB Serial (minimal 150 baris, minimal 3 kelas: Aman, Waspada, Bahaya)
python -m iot_bridge.dataset_logger --source mqtt --label Aman --output data/raw/risk_dataset_raw.csv

# Setelah dataset bersih disiapkan di data/processed/risk_dataset_clean.csv:
python -m ml.src.train_risk_model --input data/processed/risk_dataset_clean.csv --artifacts ml/artifacts
```

### 6. Membuat Ulang PDF Panduan Arsitektur
```powershell
python docs/generate_architecture_pdf.py
```
