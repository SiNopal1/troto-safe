# 01. Arsitektur Sistem End-to-End: Smart Assistance Belt Tunanetra

Dokumen ini memaparkan arsitektur teknis menyeluruh untuk solusi **Smart Assistance Wearable Belt** yang mendeteksi objek mengambang pada zona **dada hingga kepala** penyandang tunanetra (*overhanging obstacles*), mengklasifikasikannya secara lokal dengan Computer Vision, mengaktifkan umpan balik getar adaptif, serta menyalurkan telemetri real-time dan timeline perjalanan ke **EMQX** dan **Streamlit**.

---

## 1. Masalah, Solusi & Prinsip Arsitektur

- **Masalah Nyata**: Tongkat tunanetra tradisional efektif mendeteksi rintangan di permukaan tanah (lubang, trotoar, tangga), tetapi tidak dapat mendeteksi objek mengambang dari **dada ke atas** seperti ranting pohon rendah, papan nama toko, kanopi rendah, kaca terbuka, atau pipa gantung.
- **Solusi Terpadu**: Ikat pinggang wearable dengan sensor jarak yang diarahkan miring ke atas (~30 derajat) untuk memindai koridor dada-kepala (`30-180 cm`), memicu kamera secara cepat (*Warm Standby*) untuk membedakan apakah objek itu **tangan pengguna**, **tongkat yang terangkat**, atau **obstacle berbahaya**, lalu hanya menggetarkan motor haptic apabila model AI menyatakan `obstacle`.
- **Prinsip Kunci**:
  1. **Dual-Board Separation**: **ESP32 Main** fokus pada waktu nyata (*real-time*) ultrasonik, GPS, motor getar PWM, dan orkestrasi; **ESP32-CAM** fokus pada tangkap citra dan inferensi **Edge Impulse Vision**.
  2. **Zero JPEG over UART**: Gambar JPEG tidak pernah dikirim lewat kabel UART antar-mikrokontroler. ESP32-CAM membalas hasil CV (`~120 byte`) lewat UART dalam `<400 ms` agar getar responsif, lalu mempublikasikan JPEG biner langsung ke EMQX memakai `event_id` yang sama.
  3. **Offline-First Safety**: Keputusan getar terjadi 100% di sabuk tanpa menunggu server cloud atau koneksi internet.
  4. **ML-Driven, Bukan Rule-Based**: Aksi motor getar berasal dari kelas prediksi model **Edge Impulse Vision** (`obstacle`), dan analisis tingkat risiko berasal dari model **Scikit-learn**.
  5. **LLM Sidecar Terisolasi**: Asisten LLM (**Google Gemini API** multimodal + fallback **Ollama** lokal) berjalan *on-demand* dengan *circuit breaker* agar gangguan jaringan tidak pernah mengganggu sistem inti.

---

## 2. Diagram Arsitektur End-to-End

```mermaid
flowchart LR
    subgraph BELT["1. Ikat Pinggang Wearable (Dual-Board)"]
        US["HC-SR04 / JSN-SR04T (Miring 30 deg, 30-180 cm)"]
        GPS["GPS NEO-6M (UART2 Outdoor)"]
        ESP["ESP32 Main (Orkestrator + PWM + WiFi)"]
        VIB["Motor Getar PWM Adaptif (MOSFET + 1N4007)"]
        CAM["ESP32-CAM (OV2640 Warm Standby + Edge Impulse)"]

        US -->|"Median 5 Sampel"| ESP
        GPS -->|"Lat / Lon / Fix"| ESP
        ESP -->|"UART SCAN + event_id"| CAM
        CAM -->|"UART RES label + conf (<400 ms)"| ESP
        ESP -->|"Hanya jika label == obstacle"| VIB
    end

    subgraph BROKER["2. EMQX Cloud Serverless (TLS 8883 / Fallback Lokal 1883)"]
        T_TEL["smartbelt/{id}/telemetry (JSON Ringan)"]
        T_FRM["smartbelt/{id}/frame/{event_id} (Binary JPEG 5-12 KB)"]
        T_GPS["smartbelt/{id}/phone_gps (Fallback Indoor)"]
        T_STS["smartbelt/{id}/status (LWT Online/Offline)"]
    end

    ESP -->|"Tiap 3s & Instan saat Objek"| T_TEL
    ESP --> T_STS
    CAM -->|"Publish Async JPEG"| T_FRM

    subgraph HOST["3. Python Bridge, Risk Fusion & Storage"]
        WRK["emqx_worker.py (Join by event_id)"]
        SKL["Scikit-learn RiskPredictor (Aman / Waspada / Bahaya)"]
        SQL["SQLite WAL (telemetry.db) + Frame JPEG (.jpg)"]
        T_TEL --> WRK
        T_FRM --> WRK
        T_GPS --> WRK
        WRK --> SKL
        SKL --> SQL
    end

    subgraph APP["4. Streamlit Dashboard Keluarga & LLM"]
        LIVE["Tab 1: Live Monitor (Foto, Jarak, CV, Getar, Lokasi)"]
        TIME["Tab 2: Timeline & Peta Perjalanan Keluarga (Folium)"]
        LLM["Tab 3: Asisten LLM (Gemini Multimodal / Ollama)"]
        EVAL["Tab 4: Evaluasi 4 Metrik & Mode Simulasi"]
        SQL --> LIVE
        SQL --> TIME
        SQL --> LLM
        SKL --> EVAL
    end
```

---

## 3. Penjelasan 5 Lapisan Sistem

1. **Lapisan Wearable Edge (ESP32 Main + ESP32-CAM)**:
   - Sensor HC-SR04 membaca jarak secara kontinu dengan median filter 5 pembacaan.
   - Saat objek masuk jangkauan `15-180 cm` (cooldown `500 ms`) atau tiap `3 detik` saat kondisi normal, ESP32 Main memicu ESP32-CAM via UART (`115200 baud`).
   - ESP32-CAM dalam mode **Warm Standby** (kamera OV2640 sudah aktif dan buffer siap, bukan *cold boot*) langsung menangkap frame `QVGA 320x240`, mengubah ke `96x96` untuk **Edge Impulse**, membalas hasil 4 kelas ke ESP32 Main, dan mengirim biner JPEG ke EMQX.
2. **Lapisan Transport EMQX**:
   - Memakai **EMQX Cloud Serverless** (`TLS port 8883`) dengan dukungan fallback ke EMQX Docker lokal (`port 1883`) melalui konfigurasi `.env`.
   - Topik `telemetry` dan `frame/{event_id}` dipisah agar payload JSON tetap sangat ringan dan pembacaan foto JPEG tidak menghalangi pemrosesan telemetri.
3. **Lapisan Ingestion & Dual-AI Backend (`iot_bridge` + `ml`)**:
   - `emqx_worker.py` menghitung kecepatan mendekat (`approach_speed_cm_s`), menggabungkan koordinat GPS fisik atau fallback `phone_gps` saat indoor, serta menjalankan model **Scikit-learn** (`risk_model.joblib`) untuk memprediksi kelas risiko (`Aman`, `Waspada`, `Bahaya`).
   - Penyimpanan memakai **SQLite mode WAL** dengan operasi `UPSERT` berdasarkan `event_id`, sehingga foto JPEG yang tiba lebih dulu maupun lebih lambat dari JSON telemetri tetap tergabung ke baris peristiwa yang sama.
4. **Lapisan Monitoring & Timeline Keluarga (`dashboard`)**:
   - Keluarga memantau kondisi pengguna tunanetra secara real-time, meninjau grafik jarak, dan menelusuri **Peta Rute Perjalanan (Folium)** yang merekam foto, jam, lokasi, jarak, hasil CV, dan status getar pada setiap titik perjalanan.
   - Dilengkapi **Simulation Mode** untuk menguji dan mendemonstrasikan seluruh alur tanpa ketergantungan pada broker EMQX atau papan fisik.
5. **Lapisan Asisten LLM Multimodal (`llm_assistant`)**:
   - Memungkinkan keluarga bertanya dengan bahasa alami menggunakan **Google Gemini API** (teks *grounded* dari SQLite + opsional menyertakan foto JPEG obstacle terakhir) dengan fallback otomatis ke **Ollama** lokal atau ringkasan deterministik lokal.
