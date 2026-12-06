# 04. Dashboard Streamlit, Timeline Keluarga & Asisten LLM Multimodal

Dokumen ini menjelaskan desain penyimpanan **SQLite WAL**, sinkronisasi frame gambar JPEG, struktur 4 tab **Dashboard Streamlit** (termasuk **Timeline & Peta Perjalanan Keluarga** dan **Simulation Mode**), serta arsitektur **Asisten LLM Multimodal** yang aman dan anti-halusinasi.

---

## 1. Skema SQLite & Penyimpanan Frame Out-of-Order (`iot_bridge/storage.py`)

Karena ESP32 Main mengirim JSON telemetri dan ESP32-CAM mengirim biner JPEG lewat dua topik EMQX yang terpisah, urutan kedatangan di server bisa berbeda (*frame tiba duluan* atau *JSON tiba duluan*). Penyimpanan mengatasi ini memakai operasi **`UPSERT` berdasarkan `event_id` unik**:

- Mode **SQLite WAL (`PRAGMA journal_mode=WAL`)**: memungkinkan `emqx_worker.py` terus menulis data real-time sambil `dashboard/app.py` membaca secara bersamaan tanpa *database lock*.
- **Tabel `journey_sessions`**: Mengelompokkan perjalanan (`session_id`, `device_id`, `started_at`, `ended_at`, `notes`, `is_simulated`).
- **Tabel `telemetry_events`**:
  - Kunci unik: `event_id`
  - Kolom waktu & trigger: `timestamp`, `session_id`, `device_id`, `trigger_type` (`periodic_3s` | `object_event`)
  - Kolom sensor & lokasi: `distance_cm`, `approach_speed_cm_s`, `lat`, `lon`, `location_source` (`gps_neo6m` | `phone_gps` | `simulation` | `no_fix`), `gps_fix`
  - Kolom Dual-AI & aktuator: `cv_label`, `cv_confidence`, `cv_probs_json`, `risk_label`, `risk_confidence`, `risk_source`, `vibrating`, `pwm_duty`, `haptic_pattern`
  - Kolom gambar & audit: `frame_path` (`data/runtime/frames/{session_id}/{event_id}.jpg`), `is_simulated`
- **Jaminan Integritas `UPSERT`**:
  - `upsert_frame(...)` menulis file JPEG ke disk lalu mengisi `frame_path` pada `event_id` terkait (tanpa menimpa angka sensor yang sudah masuk).
  - `upsert_telemetry(...)` mengisi seluruh data sensor/CV/getar sambil menjaga `COALESCE(telemetry_events.frame_path, excluded.frame_path)` agar path gambar yang tiba duluan tidak hilang.

---

## 2. Struktur 4 Tab Dashboard Streamlit (`dashboard/app.py`)

### Sidebar Kendali
- **Pemilih Mode**: `Live (EMQX / SQLite)` vs `Simulation Mode (Tanpa EMQX/Hardware)`.
- **Status Perangkat**: Menampilkan indikator `Online` / `Offline` (LWT) / `Simulated` dan ringkasan konfigurasi EMQX.
- **Kontrol Simulation Mode**:
  - Tombol membuat **Sesi Perjalanan Demo (16 Titik Rute)** secara instan.
  - Tombol uji cepat per skenario: *Obstacle Dekat (<80 cm)*, *Obstacle Sedang (120 cm)*, *Tangan (Tidak Getar)*, *Tongkat (Tidak Getar)*, dan *Aman 3 Detik*.
  - Seluruh frame simulasi dicetak watermark jelas `[SIMULATION FRAME]` agar tidak pernah tertukar dengan foto kamera asli.
- **Injektor GPS Smartphone (Fallback Indoor)**: Formulir cepat untuk memasukkan koordinat HP ke `phone_gps_cache` saat pengujian berlangsung di dalam gedung.

### 4 Tab Utama
1. **Tab 1 - Live Monitor**:
   - Banner status besar berwarna semantik (`OBSTACLE - BERGETAR` merah, `TANGAN / TONGKAT - AMAN` biru, `CLEAR` hijau).
   - Foto kamera terbaru berdampingan dengan 4 KPI: **Jarak (cm)**, **Hasil CV & Confidence (%)**, **Status Motor Getar (PWM & Pola)**, dan **Level Risiko Scikit-learn**.
   - Info lokasi lengkap dengan badge `location_source` dan grafik time-series jarak real-time (Plotly) dengan garis batas zona deteksi (`180 cm`) dan zona dekat (`80 cm`).
2. **Tab 2 - Timeline & Peta Perjalanan Keluarga**:
   - Dropdown pemilih sesi perjalanan + filter **Semua Event** atau **Hanya Obstacle & Getar**.
   - **Peta Interaktif Folium**: Menampilkan jalur perjalanan (*polyline*) dan pin marker berkode warna pada setiap titik (pin merah besar pada lokasi terjadinya `obstacle` + getar).
   - **Timeline Detail Explorer**: Daftar kronologis kejadian; keluarga dapat memilih satu titik waktu untuk melihat **foto kamera saat kejadian tersebut, jam, koordinat, jarak, probabilitas 4 kelas CV, dan apakah sabuk bergetar**.
3. **Tab 3 - Asisten LLM Keluarga**:
   - Panel chat bahasa alami dengan tombol pertanyaan cepat dan toggle opsional **Sertakan foto obstacle terakhir (Gemini Multimodal)**.
   - Menampilkan badge penyedia jawaban (`Gemini Multimodal`, `Gemini Teks`, `Ollama Lokal`, atau `Ringkasan Lokal`), *expander* payload konteks JSON yang dikirim ke LLM untuk transparansi penuh, serta banner *safety disclaimer*.
4. **Tab 4 - Evaluasi Model AI (SIC Batch 8)**:
   - Membaca `ml/artifacts/metrics.json` dan `ml/artifacts/confusion_matrix.png` untuk menampilkan 4 metrik wajib (`Accuracy`, `Precision`, `Recall`, `F1-Score`), tabel perbandingan model Scikit-learn, dan heatmap Confusion Matrix (atau panduan akuisisi data jika model belum dilatih dari data nyata).

---

## 3. Arsitektur Asisten LLM Multimodal & Guardrails (`llm_assistant/`)

```mermaid
flowchart TD
    Q["Pertanyaan Keluarga di Streamlit"] --> CB["Cek Circuit Breaker & LLM_ENABLED"]
    DB["SQLite WAL + Frame JPEG Obstacle Terakhir"] --> GCB["Grounded Context Builder"]
    Q --> GCB
    GCB -->|"data_available == false"| NODATA["Tolak Halusinasi: Nyatakan Data Perjalanan Belum Tersedia"]
    GCB -->|"Context JSON Valid"| PRV{"Pilih BaseLLMProvider"}
    PRV -->|"Utama (Cloud Free Tier)"| GEM["GeminiProvider (gemini-2.5-flash + Opsional JPEG Obstacle)"]
    PRV -->|"Fallback Lokal Offline"| OLL["OllamaProvider (http://localhost:11434)"]
    GEM -->|"Timeout 12s / Error"| OLL
    OLL -->|"Mati / Tidak Tersedia"| LOC["build_deterministic_local_summary()"]
    GEM --> WRP["Safety Disclaimer Wrapper"]
    OLL --> WRP
    LOC --> WRP
    WRP --> UI["Tampilkan Jawaban Terbukti + Transparansi Konteks di Dashboard"]
```

### Aturan Perlindungan (*Guardrails*)
1. **Strict Grounding (Anti-Halusinasi)**: System prompt memerintahkan LLM hanya merujuk angka jarak, koordinat, timestamp, label CV, dan status getar yang tercantum di JSON konteks. Jika `data_available == false`, pemanggilan LLM dilewati dan sistem langsung menyatakan data belum tersedia.
2. **Multimodal Aman**: Jika pengguna mengaktifkan analisis foto dan tersedia `latest_obstacle_frame_path` yang valid di disk, `GeminiProvider` mengirim JPEG tersebut bersama konteks JSON agar keluarga mendapat deskripsi visual rintangan (mis. *"terlihat ranting atau kardus di ketinggian dada pada jarak 62 cm"*). Jika dialihkan ke `OllamaProvider` teks, konteks JSON tetap dikirim lengkap tanpa error.
3. **Isolasi Total & Circuit Breaker**: Setelah 2 kali kegagalan berturut-turut pada API eksternal, `CircuitBreaker` terbuka sementara selama 60 detik dan langsung mengalihkan ke fallback lokal tanpa memperlambat dashboard.
4. **Safety Disclaimer**: Setiap jawaban asisten wajib disertai catatan bahwa AI Assistant adalah sarana informasi keluarga dan **bukan pengganti alat keselamatan utama maupun keputusan medis/navigasi kritis**.
