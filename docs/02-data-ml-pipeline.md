# 02. Pipeline Data, Edge Impulse Vision & Scikit-learn Risk Fusion

Dokumen ini menjelaskan arsitektur **Dual-AI** pada sistem Smart Assistance Belt yang memenuhi dua pilar Machine Learning pada panduan SIC Batch 8:
1. **Edge Impulse Vision (On-Device di ESP32-CAM)**: Mengklasifikasikan gambar kamera menjadi 4 kelas (`obstacle`, `tangan`, `tongkat`, `clear`) untuk menggerakkan motor getar secara instan.
2. **Scikit-learn Risk Fusion (Host Python)**: Mengklasifikasikan tingkat bahaya tabrakan (`Aman`, `Waspada`, `Bahaya`) berbasis data sensor + probabilitas CV, serta menghasilkan 4 metrik evaluasi wajib dan Confusion Matrix.

---

## 1. Diagram Alur Dual-AI Lifecycle

```mermaid
flowchart LR
    subgraph TRACK_A["Jalur A: Edge Impulse Vision (ESP32-CAM)"]
        P1["1. Foto Nyata 4 Kelas dari Sudut Sabuk 30 deg"] --> P2["2. Kurasi & Balance >= 400 Foto (min. 100/kelas)"]
        P2 --> P3["3. Impulse Design: Image 96x96 + MobileNet/FOMO"]
        P3 --> P4["4. Quantized int8 (EON Compiler)"]
        P4 --> P5["5. Export Arduino Library (.zip) -> ESP32-CAM"]
    end

    subgraph TRACK_B["Jalur B: Scikit-learn Risk Fusion (Host Python)"]
        D1["1. Rekaman CSV Nyata via dataset_logger.py (>= 150 baris)"] --> D2["2. Cleaning (NaN, Rentang 2-400 cm, Label)"]
        D2 --> D3["3. Stratified Split 80:20 (Aman / Waspada / Bahaya)"]
        D3 --> D4["4. Pipeline StandardScaler + RF / DT / KNN / LogReg"]
        D4 --> D5["5. Export risk_model.joblib + metrics.json + confusion_matrix.png"]
    end
```

---

## 2. Protokol Akuisisi Dataset Nyata (Tanpa Data Dummy)

Sesuai ketentuan halaman 3 panduan studi kasus SIC Batch 8, seluruh data latih **wajib berasal dari sensor/kamera nyata**, bukan data dummy. Pada repositori ini **tidak dibuat file dataset CSV atau foto training palsu**.

### A. Dataset Citra Nyata untuk Edge Impulse Vision (ESP32-CAM)
Gunakan utilitas `firmware/esp32_cam_dataset_collector/esp32_cam_dataset_collector.ino` yang dipasang di ikat pinggang (sudut miring ~30 derajat ke atas) untuk memotret kondisi lapangan nyata:

| Label Kelas | Deskripsi Skenario Pengambilan Foto Nyata | Target Minimal | Aksi Motor Getar Saat Inferensi |
| :--- | :--- | :--- | :--- |
| **`obstacle`** | Ranting pohon, kanopi rendah, papan nama, kardus gantung, tembok/pilar di ketinggian dada hingga kepala (`30-180 cm`). | 100 - 200 foto | **BERGETAR** (jika `conf >= 0.60`) |
| **`tangan`** | Tangan pengguna melambai/mengangkat ponsel atau menyentuh dada di depan sensor kamera sabuk. | 100 - 150 foto | **TIDAK BERGETAR** (0%) |
| **`tongkat`** | Tongkat putih tunanetra yang terangkat atau melintas di bidang pandang kamera. | 100 - 150 foto | **TIDAK BERGETAR** (0%) |
| **`clear`** | Koridor terbuka, trotoar, ruangan kosong tanpa halangan di jalur dada ke atas. | 100 - 150 foto | **TIDAK BERGETAR** (0%) |

> **Tip Generalisasi**: Ambil foto pada pencahayaan pagi, siang, sore, dan dalam ruangan agar model `96x96` tangguh terhadap perubahan kontras.

### B. Dataset Tabular Nyata untuk Scikit-learn Risk Fusion
Gunakan skrip `python -m iot_bridge.dataset_logger` saat ikat pinggang berjalan untuk merekam fitur nyata ke `data/raw/risk_dataset_raw.csv` lalu kurasi ke `data/processed/risk_dataset_clean.csv`:

- **Jumlah Minimal**: `>= 150 baris` (disarankan `300-500 baris` agar tiap kelas memiliki `>= 100 baris`).
- **6 Fitur Numerik Input (`FEATURE_COLUMNS`)**:
  1. `distance_cm`: Jarak ultrasonik terfilter (`2.0 - 400.0 cm`).
  2. `approach_speed_cm_s`: Kecepatan benda mendekati pengguna dalam `cm/detik` (bernilai positif saat jarak mengecil).
  3. `prob_obstacle`: Skor probabilitas kelas `obstacle` dari Edge Impulse (`0.0 - 1.0`).
  4. `prob_tangan`: Skor probabilitas kelas `tangan` (`0.0 - 1.0`).
  5. `prob_tongkat`: Skor probabilitas kelas `tongkat` (`0.0 - 1.0`).
  6. `prob_clear`: Skor probabilitas kelas `clear` (`0.0 - 1.0`).
- **3 Kelas Target (`risk_label`)**:
  - `Aman`: Area bersih (`clear`), atau objek merupakan `tangan`/`tongkat`, atau jarak sangat jauh.
  - `Waspada`: Terdeteksi potensi `obstacle` pada jarak menengah (`~80-180 cm`) dengan kecepatan mendekat rendah/sedang.
  - `Bahaya`: Terdeteksi `obstacle` pada jarak dekat (`<80 cm`) atau mendekat cepat menuju pengguna.

---

## 3. Kebijakan Anti Rule-Based & Haptic PWM Adaptif

1. **Dilarang Menentukan Kelas dengan `if-else` Manual**:
   - Di firmware ESP32-CAM (`esp32_cam.ino`), label dan skor kepercayaan (`obstacle`, `tangan`, `tongkat`, `clear`) keluar murni dari pemanggilan `run_classifier()`.
   - Di host Python (`ml/src/risk_predictor.py`), `risk_label` keluar murni dari `risk_model.joblib`. Jika file model belum dilatih, prediktor secara jujur mengembalikan status `model_not_trained` tanpa menyamarkan aturan `if-else` sebagai prediksi AI.
2. **Pemetaan Aksi Haptic Pasca-Prediksi (*Post-Prediction Actuation*)**:
   Setelah model CV mengeluarkan kelas prediksi, ESP32 Main menjalankan pemetaan aktuator dan *confidence guard*:
   - `predicted_label == "obstacle"` **DAN** `cv_confidence >= 0.60`:
     - Jika `distance_cm < 80 cm`: **Fast Pulse** (`PWM duty 95%`, 120 ms ON / 80 ms OFF).
     - Jika `80 <= distance_cm <= 180 cm`: **Medium Pulse** (`PWM duty 55%`, 200 ms ON / 200 ms OFF).
   - `predicted_label` adalah `tangan`, `tongkat`, `clear`, atau `cv_confidence < 0.60`: Motor getar **OFF (0%)** agar tangan/tongkat pengguna tidak memicu alarm palsu (*false positive*).

---

## 4. Pipeline Training & Kontrak Evaluasi (`ml/src/train_risk_model.py`)

Skrip training menjalankan alur baku berikut:
1. **Cleaning**: Hapus baris bernilai `NaN`, filter `2.0 <= distance_cm <= 400.0`, pastikan probabilitas berada pada `[0.0, 1.0]`, dan validasi minimal 150 baris serta minimal 3 kelas.
2. **Stratified Split**: 80% Training / 20% Testing (`stratify=y`, `random_state=42`).
3. **Pemilihan Model**: Membandingkan 4 kandidat dalam `Pipeline([('scaler', StandardScaler()), ('clf', estimator)])`:
   - `RandomForestClassifier(n_estimators=100, max_depth=6, random_state=42)`
   - `DecisionTreeClassifier(max_depth=5, random_state=42)`
   - `KNeighborsClassifier(n_neighbors=5)`
   - `LogisticRegression(max_iter=1000, random_state=42)`
   Model terbaik dipilih otomatis berdasarkan **Macro F1-Score** tertinggi pada test set.
4. **Artefak Keluaran Wajib (`ml/artifacts/`)**:
   - `risk_model.joblib`: Bundle model + metadata kolom fitur.
   - `metrics.json`: Menyimpan **4 metrik wajib** (Accuracy, Precision macro/weighted, Recall macro/weighted, F1-Score macro/weighted), rincian per kelas, array `confusion_matrix`, serta tabel perbandingan 4 kandidat model.
   - `confusion_matrix.png`: Visualisasi heatmap Confusion Matrix resolusi tinggi untuk laporan `.docx` dan Tab Evaluasi di Streamlit.
