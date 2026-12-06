"""
Generator Panduan Arsitektur PDF Visual (Smart Assistance Wearable Belt - SIC Batch 8)
=====================================================================================
Menyusun HTML5 + CSS Paged Media dengan diagram SVG vektor tajam, lalu merender
menjadi dokumen PDF 6 halaman A4 di docs/Smart-Assistance-Belt-Architecture-Guide.pdf
menggunakan headless Google Chrome / Microsoft Edge.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
DOCS_DIR = ROOT_DIR / "docs"
HTML_PATH = DOCS_DIR / "architecture_guide.html"
PDF_PATH = DOCS_DIR / "Smart-Assistance-Belt-Architecture-Guide.pdf"


def _find_browser_executable() -> Path:
    candidates = [
        Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
        Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
        Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
        Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
    ]
    for path in candidates:
        if path.exists():
            return path
    for cmd in ("chrome", "msedge", "google-chrome"):
        found = shutil.which(cmd)
        if found:
            return Path(found)
    raise FileNotFoundError("Chrome atau Edge headless tidak ditemukan di sistem.")


def _build_html() -> str:
    return """<!DOCTYPE html>
<html lang="id">
<head>
<meta charset="utf-8" />
<title>Panduan Arsitektur - Smart Assistance Belt Tunanetra (SIC Batch 8)</title>
<style>
  @page {
    size: A4 portrait;
    margin: 11mm 12mm 12mm 12mm;
  }
  * {
    box-sizing: border-box;
  }
  html, body {
    margin: 0;
    padding: 0;
    font-family: "Segoe UI", "Inter", -apple-system, BlinkMacSystemFont, Arial, sans-serif;
    color: #0F2744;
    background: #FFFFFF;
    font-size: 9.4pt;
    line-height: 1.42;
    -webkit-print-color-adjust: exact;
    print-color-adjust: exact;
  }
  .page {
    width: 100%;
    padding: 0 1.5mm;
    min-height: 265mm;
    max-height: 271mm;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    page-break-after: always;
    break-after: page;
  }
  .page:last-child {
    page-break-after: auto;
    break-after: auto;
  }
  .content {
    flex: 1;
  }
  .footer {
    border-top: 1px solid #CBD5E1;
    padding: 6px 4px 0 2px;
    margin-top: 8px;
    display: flex;
    justify-content: space-between;
    font-size: 7.8pt;
    color: #475569;
  }
  .cover-banner {
    background: #0F2744;
    color: #FFFFFF;
    border-radius: 10px;
    padding: 22px 24px;
    border-bottom: 6px solid #0D9488;
    margin-bottom: 14px;
  }
  .tag-pill {
    display: inline-block;
    background: #0D9488;
    color: #FFFFFF;
    font-size: 7.8pt;
    font-weight: 700;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    padding: 4px 10px;
    border-radius: 4px;
    margin-bottom: 10px;
  }
  .cover-banner h1 {
    margin: 0 0 8px 0;
    font-size: 20pt;
    line-height: 1.2;
    font-weight: 800;
    color: #FFFFFF;
  }
  .cover-banner p {
    margin: 0;
    font-size: 10.2pt;
    color: #CBD5E1;
    line-height: 1.45;
  }
  .section-header {
    display: flex;
    align-items: center;
    gap: 10px;
    border-bottom: 2px solid #0F2744;
    padding-bottom: 6px;
    margin-bottom: 10px;
  }
  .section-num {
    background: #0D9488;
    color: #FFFFFF;
    font-weight: 800;
    font-size: 9pt;
    padding: 3px 8px;
    border-radius: 4px;
  }
  .section-header h2 {
    margin: 0;
    font-size: 13.5pt;
    font-weight: 800;
    color: #0F2744;
  }
  .lead {
    margin: 0 0 10px 0;
    color: #334155;
    font-size: 9.2pt;
  }
  .grid-2 {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 11px;
    margin-bottom: 11px;
  }
  .grid-3 {
    display: grid;
    grid-template-columns: 1fr 1fr 1fr;
    gap: 10px;
    margin-bottom: 10px;
  }
  .grid-4 {
    display: grid;
    grid-template-columns: repeat(4, 1fr);
    gap: 9px;
    margin-bottom: 11px;
  }
  .card {
    background: #F8FAFC;
    border: 1px solid #CBD5E1;
    border-radius: 8px;
    padding: 11px 13px;
    break-inside: avoid;
  }
  .card-white {
    background: #FFFFFF;
    border: 1px solid #CBD5E1;
    border-radius: 8px;
    padding: 10px 12px;
    break-inside: avoid;
  }
  .card-danger {
    background: #FEF2F2;
    border: 1px solid #FECACA;
    border-left: 5px solid #DC2626;
    border-radius: 8px;
    padding: 11px 13px;
  }
  .card-teal {
    background: #F0FDFA;
    border: 1px solid #99F6E4;
    border-left: 5px solid #0D9488;
    border-radius: 8px;
    padding: 11px 13px;
  }
  .card-amber {
    background: #FFFBEB;
    border: 1px solid #FDE68A;
    border-left: 5px solid #D97706;
    border-radius: 8px;
    padding: 9px 12px;
  }
  .card h3 {
    margin: 0 0 5px 0;
    font-size: 9.8pt;
    font-weight: 700;
    color: #0F2744;
  }
  .card p, .card-white p, .card-danger p, .card-teal p, .card-amber p {
    margin: 0;
    font-size: 8.8pt;
    color: #334155;
  }
  .kpi {
    background: #FFFFFF;
    border: 1px solid #CBD5E1;
    border-top: 4px solid #0D9488;
    border-radius: 8px;
    padding: 9px 10px;
    text-align: left;
  }
  .kpi .k-num {
    font-size: 13pt;
    font-weight: 800;
    color: #0F2744;
    margin-bottom: 2px;
  }
  .kpi .k-lbl {
    font-size: 7.8pt;
    font-weight: 700;
    color: #0D9488;
    text-transform: uppercase;
  }
  .kpi .k-sub {
    font-size: 7.8pt;
    color: #475569;
    margin-top: 2px;
  }
  .svg-box {
    background: #F8FAFC;
    border: 1px solid #CBD5E1;
    border-radius: 8px;
    padding: 8px;
    margin-bottom: 10px;
    break-inside: avoid;
  }
  svg {
    width: 100%;
    height: auto;
    display: block;
  }
  table {
    width: 100%;
    border-collapse: collapse;
    font-size: 8.2pt;
    margin-bottom: 9px;
    break-inside: avoid;
  }
  th {
    background: #0F2744;
    color: #FFFFFF;
    text-align: left;
    padding: 6px 8px;
    font-weight: 700;
  }
  td {
    padding: 5px 8px;
    border-bottom: 1px solid #E2E8F0;
    color: #1E293B;
    vertical-align: top;
  }
  tr:nth-child(even) td {
    background: #F8FAFC;
  }
  code, pre {
    font-family: "Consolas", "Courier New", monospace;
    font-size: 7.9pt;
    background: #F1F5F9;
    color: #0F2744;
    padding: 1px 4px;
    border-radius: 3px;
  }
  pre {
    padding: 8px 10px;
    border: 1px solid #CBD5E1;
    border-radius: 6px;
    margin: 4px 0 8px 0;
    white-space: pre-wrap;
    line-height: 1.35;
  }
  ul {
    margin: 4px 0 0 0;
    padding-left: 16px;
  }
  li {
    margin-bottom: 3px;
    font-size: 8.6pt;
    color: #334155;
  }
  .badge {
    display: inline-block;
    padding: 1px 6px;
    border-radius: 4px;
    font-size: 7.4pt;
    font-weight: 700;
  }
  .b-red { background: #FEE2E2; color: #991B1B; }
  .b-blue { background: #DBEAFE; color: #1E40AF; }
  .b-teal { background: #CCFBF1; color: #115E59; }
  .b-green { background: #DCFCE7; color: #166534; }
  .b-amber { background: #FEF3C7; color: #92400E; }
</style>
</head>
<body>

<!-- ==================== HALAMAN 1: COVER & RINGKASAN EKSEKUTIF ==================== -->
<section class="page">
  <div class="content">
    <div class="cover-banner">
      <div class="tag-pill">Samsung Innovation Campus Batch 8 - Selection Phase 3</div>
      <h1>Smart Assistance Wearable Belt untuk Tunanetra</h1>
      <p>
        Panduan Arsitektur Teknis End-to-End: Deteksi Objek Mengambang Dada ke Atas Menggunakan
        Dual-Board ESP32 + ESP32-CAM, Dual-AI (Edge Impulse Vision &amp; Scikit-learn Risk Fusion),
        EMQX Cloud Serverless, Dashboard Timeline Keluarga, serta Asisten LLM Multimodal.
      </p>
    </div>

    <div class="grid-2">
      <div class="card-danger">
        <h3>Masalah Nyata di Lapangan</h3>
        <p>
          Tongkat putih tunanetra bekerja efektif mendeteksi halangan di permukaan tanah (lubang, trotoar, tangga),
          namun memiliki <strong>titik buta (blind spot) pada ketinggian dada hingga kepala</strong>. Ranting pohon
          rendah, kanopi warung, papan nama toko, kaca jendela terbuka, atau pipa gantung sering menyebabkan benturan fatal.
        </p>
      </div>
      <div class="card-teal">
        <h3>Solusi Arsitektur Terpadu</h3>
        <p>
          Ikat pinggang wearable ber-sensor ultrasonik miring ~30 derajat memindai jarak zona dada-kepala (30-180 cm).
          Kamera ESP32-CAM langsung membedakan <strong>tangan, tongkat, obstacle, atau clear</strong> secara lokal via
          Edge Impulse, lalu memicu <strong>motor getar PWM adaptif hanya untuk obstacle</strong> dan mengirim foto,
          lokasi, jarak, serta status CV ke EMQX &amp; Dashboard Timeline Keluarga.
        </p>
      </div>
    </div>

    <div class="grid-4">
      <div class="kpi">
        <div class="k-lbl">Hardware Belt</div>
        <div class="k-num">Dual-Board</div>
        <div class="k-sub">ESP32 Main + ESP32-CAM Warm Standby (&lt;300 ms)</div>
      </div>
      <div class="kpi">
        <div class="k-lbl">Kecerdasan Buatan</div>
        <div class="k-num">Dual-AI</div>
        <div class="k-sub">Edge Impulse (4 kelas CV) + Scikit-learn (3 kelas Risiko)</div>
      </div>
      <div class="kpi">
        <div class="k-lbl">Cadence EMQX</div>
        <div class="k-num">3s &amp; Instan</div>
        <div class="k-sub">Rutin tiap 3 detik + burst otomatis 500 ms saat objek</div>
      </div>
      <div class="kpi">
        <div class="k-lbl">Anggaran Tambahan</div>
        <div class="k-num">~Rp315-505rb</div>
        <div class="k-sub">Aman jauh di bawah batas SIC Rp1.000.000,-</div>
      </div>
    </div>

    <div class="card" style="margin-bottom: 10px;">
      <h3>Alur Kerja End-to-End 5 Tahap</h3>
      <table>
        <thead>
          <tr>
            <th style="width:14%;">Tahap</th>
            <th style="width:28%;">Komponen Pelaksana</th>
            <th style="width:58%;">Aksi &amp; Kontrak Data</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td><strong>1. Deteksi</strong></td>
            <td>HC-SR04 / JSN-SR04T + ESP32 Main</td>
            <td>Pembacaan jarak dengan median filter 5 sampel pada sudut ~30 derajat ke atas (zona efektif 30-180 cm).</td>
          </tr>
          <tr>
            <td><strong>2. Identifikasi</strong></td>
            <td>ESP32-CAM + Edge Impulse Vision</td>
            <td>Kamera Warm Standby menangkap QVGA, memprediksi 4 kelas (<code>obstacle</code>, <code>tangan</code>, <code>tongkat</code>, <code>clear</code>), membalas UART &lt;400 ms.</td>
          </tr>
          <tr>
            <td><strong>3. Haptic AI</strong></td>
            <td>ESP32 Main + MOSFET + Coin Motor</td>
            <td>Getar aktif <strong>hanya</strong> bila <code>obstacle</code> (conf &gt;= 0.60): PWM 95% (&lt;80 cm) atau PWM 55% (80-180 cm). Tangan/tongkat = 0%.</td>
          </tr>
          <tr>
            <td><strong>4. Sinkronisasi</strong></td>
            <td>EMQX Cloud + Python <code>emqx_worker.py</code></td>
            <td>Telemetri JSON + biner JPEG digabung via <code>event_id</code> (out-of-order safe), ditambah fallback GPS HP saat indoor dan Risk Fusion Scikit-learn.</td>
          </tr>
          <tr>
            <td><strong>5. Pemantauan</strong></td>
            <td>Streamlit + Folium + Gemini / Ollama</td>
            <td>Live Monitor, Peta Timeline Perjalanan Keluarga (klik event lihat foto &amp; status), Evaluasi 4 Metrik, serta Asisten LLM Multimodal.</td>
          </tr>
        </tbody>
      </table>
    </div>

    <div class="card-amber">
      <p>
        <strong>Kepatuhan Ketat Panduan SIC Batch 8:</strong> (1) Motor getar dan klasifikasi risiko digerakkan murni oleh model ML terlatih (bukan <code>if-else</code> threshold manual), (2) Pelatihan wajib memakai dataset sensor &amp; foto lapangan nyata (tanpa CSV/foto dummy di <code>data/raw/</code>), (3) Sistem inti tetap berjalan penuh apabila koneksi internet atau layanan LLM terputus.
      </p>
    </div>
  </div>
  <div class="footer">
    <span>Smart Assistance Wearable Belt - Samsung Innovation Campus Batch 8</span>
    <span>Halaman 1 dari 6</span>
  </div>
</section>

<!-- ==================== HALAMAN 2: ARSITEKTUR SISTEM 5 LAPISAN ==================== -->
<section class="page">
  <div class="content">
    <div class="section-header">
      <div class="section-num">01</div>
      <h2>Arsitektur Sistem End-to-End (5 Lapisan Modular)</h2>
    </div>
    <p class="lead">
      Pemisahan tugas antara pemrosesan edge real-time di ikat pinggang, transport asinkron EMQX, dan analitik cloud/lokal menjamin respons keselamatan instan tanpa bergantung pada kecepatan internet.
    </p>

    <div class="svg-box">
      <svg viewBox="0 0 880 390" xmlns="http://www.w3.org/2000/svg">
        <defs>
          <marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
            <path d="M 0 1 L 10 5 L 0 9 z" fill="#0F2744"/>
          </marker>
          <marker id="arrowRed" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
            <path d="M 0 1 L 10 5 L 0 9 z" fill="#DC2626"/>
          </marker>
          <marker id="arrowTeal" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
            <path d="M 0 1 L 10 5 L 0 9 z" fill="#0D9488"/>
          </marker>
        </defs>

        <!-- Lapisan 1: Wearable Belt -->
        <rect x="10" y="10" width="245" height="370" rx="10" fill="#EFF6FF" stroke="#1D4ED8" stroke-width="1.5"/>
        <text x="22" y="30" font-size="11" font-weight="800" fill="#1E3A8A">1. WEARABLE BELT (EDGE)</text>

        <rect x="24" y="45" width="217" height="52" rx="6" fill="#FFFFFF" stroke="#93C5FD"/>
        <text x="34" y="65" font-size="10" font-weight="700" fill="#0F2744">Ultrasonik HC-SR04 / JSN</text>
        <text x="34" y="81" font-size="8.5" fill="#475569">Sudut 30 deg | 30-180 cm | Median 5x</text>

        <rect x="24" y="108" width="217" height="50" rx="6" fill="#FFFFFF" stroke="#93C5FD"/>
        <text x="34" y="128" font-size="10" font-weight="700" fill="#0F2744">GPS NEO-6M (UART2)</text>
        <text x="34" y="144" font-size="8.5" fill="#475569">Koordinat outdoor (9600 baud)</text>

        <rect x="24" y="175" width="217" height="62" rx="6" fill="#0F2744"/>
        <text x="34" y="196" font-size="10.5" font-weight="800" fill="#FFFFFF">ESP32 Main (Orkestrator)</text>
        <text x="34" y="212" font-size="8.5" fill="#CBD5E1">Trigger 3s &amp; Instan 500 ms</text>
        <text x="34" y="226" font-size="8.5" fill="#5EEAD4">Kontrol PWM + Klien EMQX TLS</text>

        <rect x="24" y="255" width="217" height="56" rx="6" fill="#FFFFFF" stroke="#0D9488" stroke-width="1.5"/>
        <text x="34" y="275" font-size="10" font-weight="700" fill="#0F2744">ESP32-CAM (Warm Standby)</text>
        <text x="34" y="290" font-size="8.5" fill="#0D9488" font-weight="700">Edge Impulse Vision (96x96 int8)</text>
        <text x="34" y="303" font-size="8" fill="#475569">4 Kelas: obstacle, tangan, tongkat, clear</text>

        <rect x="24" y="324" width="217" height="44" rx="6" fill="#FEF2F2" stroke="#DC2626" stroke-width="1.5"/>
        <text x="34" y="343" font-size="10" font-weight="700" fill="#991B1B">Motor Getar PWM Adaptif</text>
        <text x="34" y="358" font-size="8.5" fill="#7F1D1D">Hanya aktif jika CV == obstacle</text>

        <!-- Panah internal Lapisan 1 (routing di tepi agar tidak menembus kotak GPS) -->
        <path d="M 24 71 L 16 71 L 16 196 L 22 196" fill="none" stroke="#0F2744" stroke-width="1.5" marker-end="url(#arrow)"/>
        <path d="M 241 133 L 249 133 L 249 190 L 243 190" fill="none" stroke="#0F2744" stroke-width="1.5" marker-end="url(#arrow)"/>
        <line x1="75" y1="237" x2="75" y2="253" stroke="#0D9488" stroke-width="1.5" marker-end="url(#arrowTeal)"/>
        <line x1="185" y1="255" x2="185" y2="239" stroke="#0D9488" stroke-width="1.5" marker-end="url(#arrowTeal)"/>
        <path d="M 241 215 L 249 215 L 249 346 L 243 346" fill="none" stroke="#DC2626" stroke-width="1.8" marker-end="url(#arrowRed)"/>

        <!-- Lapisan 2: EMQX Broker -->
        <rect x="282" y="55" width="168" height="270" rx="10" fill="#F0FDFA" stroke="#0D9488" stroke-width="1.5"/>
        <text x="294" y="76" font-size="11" font-weight="800" fill="#115E59">2. EMQX BROKER</text>
        <text x="294" y="90" font-size="8.2" fill="#475569">Cloud TLS 8883 / Lokal 1883</text>

        <rect x="294" y="106" width="144" height="46" rx="5" fill="#FFFFFF" stroke="#99F6E4"/>
        <text x="301" y="124" font-size="9" font-weight="700" fill="#0F2744">.../telemetry</text>
        <text x="301" y="139" font-size="8" fill="#475569">JSON jarak, GPS, CV, getar</text>

        <rect x="294" y="162" width="144" height="46" rx="5" fill="#FFFFFF" stroke="#99F6E4"/>
        <text x="301" y="180" font-size="9" font-weight="700" fill="#0F2744">.../frame/{event_id}</text>
        <text x="301" y="195" font-size="8" fill="#475569">Biner JPEG QVGA (5-12 KB)</text>

        <rect x="294" y="218" width="144" height="44" rx="5" fill="#FFFFFF" stroke="#99F6E4"/>
        <text x="301" y="236" font-size="9" font-weight="700" fill="#0F2744">.../phone_gps</text>
        <text x="301" y="250" font-size="8" fill="#475569">Fallback lokasi indoor HP</text>

        <rect x="294" y="272" width="144" height="40" rx="5" fill="#FFFFFF" stroke="#99F6E4"/>
        <text x="301" y="290" font-size="9" font-weight="700" fill="#0F2744">.../status (LWT)</text>
        <text x="301" y="303" font-size="8" fill="#475569">Online / Offline otomatis</text>

        <!-- Lapisan 3: Python Backend & Storage -->
        <rect x="478" y="55" width="182" height="270" rx="10" fill="#FFFFFF" stroke="#0F2744" stroke-width="1.5"/>
        <text x="490" y="76" font-size="11" font-weight="800" fill="#0F2744">3. BACKEND &amp; ML</text>

        <rect x="490" y="96" width="158" height="58" rx="6" fill="#F8FAFC" stroke="#CBD5E1"/>
        <text x="499" y="115" font-size="9.5" font-weight="700" fill="#0F2744">emqx_worker.py</text>
        <text x="499" y="130" font-size="8" fill="#475569">Join by event_id + approach speed</text>
        <text x="499" y="143" font-size="8" fill="#475569">Indoor GPS fallback resolver</text>

        <rect x="490" y="168" width="158" height="62" rx="6" fill="#EFF6FF" stroke="#93C5FD"/>
        <text x="499" y="187" font-size="9.5" font-weight="700" fill="#1E3A8A">Scikit-learn Risk Fusion</text>
        <text x="499" y="202" font-size="8" fill="#334155">Pipeline StandardScaler + RF</text>
        <text x="499" y="216" font-size="8" fill="#334155">Kelas: Aman / Waspada / Bahaya</text>

        <rect x="490" y="244" width="158" height="68" rx="6" fill="#F8FAFC" stroke="#0F2744"/>
        <text x="499" y="264" font-size="9.5" font-weight="700" fill="#0F2744">SQLite WAL + Disk .jpg</text>
        <text x="499" y="280" font-size="8" fill="#475569">telemetry_events &amp; sessions</text>
        <text x="499" y="294" font-size="8" fill="#475569">Out-of-order UPSERT aman</text>

        <!-- Lapisan 4 & 5: Dashboard & LLM -->
        <rect x="688" y="15" width="182" height="215" rx="10" fill="#FFFFFF" stroke="#0D9488" stroke-width="1.5"/>
        <text x="700" y="36" font-size="11" font-weight="800" fill="#0F2744">4. STREAMLIT UI</text>

        <rect x="700" y="48" width="158" height="36" rx="5" fill="#F8FAFC" stroke="#CBD5E1"/>
        <text x="708" y="64" font-size="8.8" font-weight="700" fill="#0F2744">Tab 1: Live Monitor</text>
        <text x="708" y="77" font-size="7.7" fill="#475569">Foto, Jarak, CV, Getar, Grafik</text>

        <rect x="700" y="90" width="158" height="40" rx="5" fill="#F0FDFA" stroke="#0D9488"/>
        <text x="708" y="106" font-size="8.8" font-weight="700" fill="#115E59">Tab 2: Timeline Keluarga</text>
        <text x="708" y="119" font-size="7.7" fill="#475569">Peta Folium + Foto per Titik</text>

        <rect x="700" y="136" width="158" height="36" rx="5" fill="#F8FAFC" stroke="#CBD5E1"/>
        <text x="708" y="152" font-size="8.8" font-weight="700" fill="#0F2744">Tab 3: Asisten LLM</text>
        <text x="708" y="165" font-size="7.7" fill="#475569">Tanya kondisi &amp; foto obstacle</text>

        <rect x="700" y="178" width="158" height="38" rx="5" fill="#F8FAFC" stroke="#CBD5E1"/>
        <text x="708" y="194" font-size="8.8" font-weight="700" fill="#0F2744">Tab 4: Evaluasi &amp; Simulasi</text>
        <text x="708" y="207" font-size="7.7" fill="#475569">4 Metrik + Demo Tanpa Hardware</text>

        <!-- Lapisan 5: LLM Sidecar -->
        <rect x="688" y="246" width="182" height="124" rx="10" fill="#FFFBEB" stroke="#D97706" stroke-width="1.5"/>
        <text x="700" y="266" font-size="10.5" font-weight="800" fill="#92400E">5. LLM SIDECAR</text>
        <text x="700" y="284" font-size="8.3" fill="#78350F">Google Gemini Multimodal</text>
        <text x="700" y="298" font-size="8.3" fill="#78350F">+ Fallback Ollama Lokal</text>
        <text x="700" y="316" font-size="8" font-weight="700" fill="#0F2744">Grounded Context +</text>
        <text x="700" y="329" font-size="8" font-weight="700" fill="#0F2744">Circuit Breaker (Timeout 12s)</text>
        <text x="700" y="346" font-size="7.6" fill="#991B1B">Anti-Halusinasi + Disclaimer</text>

        <!-- Panah Antar Lapisan -->
        <line x1="241" y1="195" x2="292" y2="132" stroke="#0F2744" stroke-width="1.5" marker-end="url(#arrow)"/>
        <line x1="241" y1="283" x2="292" y2="188" stroke="#0D9488" stroke-width="1.5" marker-end="url(#arrowTeal)"/>
        <line x1="438" y1="129" x2="488" y2="120" stroke="#0F2744" stroke-width="1.5" marker-end="url(#arrow)"/>
        <line x1="438" y1="185" x2="488" y2="275" stroke="#0D9488" stroke-width="1.5" marker-end="url(#arrowTeal)"/>
        <line x1="569" y1="154" x2="569" y2="166" stroke="#0F2744" stroke-width="1.5" marker-end="url(#arrow)"/>
        <line x1="569" y1="230" x2="569" y2="242" stroke="#0F2744" stroke-width="1.5" marker-end="url(#arrow)"/>
        <line x1="648" y1="270" x2="686" y2="115" stroke="#0D9488" stroke-width="1.6" marker-end="url(#arrowTeal)"/>
        <line x1="648" y1="290" x2="686" y2="305" stroke="#D97706" stroke-width="1.5" marker-end="url(#arrow)"/>
        <line x1="779" y1="244" x2="779" y2="232" stroke="#D97706" stroke-width="1.5" marker-end="url(#arrow)"/>
      </svg>
    </div>

    <div class="grid-3">
      <div class="card">
        <h3>1. Dual-Board Separation</h3>
        <p>
          ESP32 Main khusus membaca HC-SR04, GPS, dan motor getar PWM tanpa blokir; ESP32-CAM tetap dalam
          <strong>Warm Standby</strong> (&lt;300 ms siap jepret) agar tidak membuang 2-3 detik untuk inisialisasi ulang kamera.
        </p>
      </div>
      <div class="card">
        <h3>2. Zero JPEG over UART</h3>
        <p>
          Kabel UART hanya mengirim JSON pemicu dan hasil prediksi (~120 byte). Biner foto JPEG (5-12 KB) diunggah
          langsung oleh ESP32-CAM ke EMQX menggunakan <code>event_id</code> yang sama agar respons getar &lt;500 ms.
        </p>
      </div>
      <div class="card">
        <h3>3. Isolasi &amp; Ketahanan Offline</h3>
        <p>
          Pemicu getar berjalan 100% di sabuk tanpa internet. Jika WiFi/EMQX putus, ESP32 tetap memancarkan NDJSON ke
          USB Serial; jika Gemini API gagal, LLM Sidecar turun ke Ollama lokal atau ringkasan SQLite.
        </p>
      </div>
    </div>

    <div class="card-white">
      <p>
        <strong>Fallback Lokasi Indoor (Hybrid GPS):</strong> Modul NEO-6M sering tidak mendapat sinyal satelit di dalam ruangan.
        Saat <code>gps_fix == false</code>, <code>emqx_worker.py</code> otomatis mengambil koordinat segar dari topik
        <code>smartbelt/{id}/phone_gps</code> atau <em>Injektor GPS HP</em> di dashboard dan memberi label transparan
        <code>location_source = "phone_gps"</code> sehingga peta timeline keluarga tetap utuh.
      </p>
    </div>
  </div>
  <div class="footer">
    <span>Smart Assistance Wearable Belt - Arsitektur 5 Lapisan</span>
    <span>Halaman 2 dari 6</span>
  </div>
</section>

<!-- ==================== HALAMAN 3: HARDWARE, GEOMETRI 30 DEG & BOM ==================== -->
<section class="page">
  <div class="content">
    <div class="section-header">
      <div class="section-num">02</div>
      <h2>Rekayasa Hardware, Geometri Sapuan 30° &amp; Anggaran</h2>
    </div>
    <p class="lead">
      Penempatan sensor miring ~30 derajat di gesper ikat pinggang mengarahkan kerucut ultrasonik dan lensa OV2640 tepat ke koridor dada-kepala di depan pengguna.
    </p>

    <div class="svg-box">
      <svg viewBox="0 0 880 235" xmlns="http://www.w3.org/2000/svg">
        <!-- Lantai & Skala Ketinggian -->
        <line x1="25" y1="210" x2="540" y2="210" stroke="#64748B" stroke-width="2"/>
        <text x="30" y="224" font-size="8.5" fill="#475569">Permukaan Tanah (0 cm - zona tongkat putih)</text>

        <!-- Siluet Pengguna Tunanetra -->
        <circle cx="95" cy="48" r="16" fill="#CBD5E1" stroke="#0F2744" stroke-width="1.8"/>
        <rect x="80" y="68" width="30" height="68" rx="8" fill="#E2E8F0" stroke="#0F2744" stroke-width="1.8"/>
        <line x1="88" y1="136" x2="82" y2="208" stroke="#0F2744" stroke-width="5" stroke-linecap="round"/>
        <line x1="102" y1="136" x2="110" y2="208" stroke="#0F2744" stroke-width="5" stroke-linecap="round"/>

        <!-- Ikat Pinggang di Pinggang (~95 cm) -->
        <rect x="78" y="120" width="36" height="11" rx="3" fill="#0D9488" stroke="#0F2744" stroke-width="1.5"/>
        <text x="15" y="129" font-size="8.2" font-weight="700" fill="#115E59">Sabuk</text>

        <!-- Tongkat Putih di Zona Bawah -->
        <line x1="108" y1="112" x2="205" y2="209" stroke="#1D4ED8" stroke-width="3" stroke-dasharray="4,2"/>
        <text x="120" y="198" font-size="8" font-weight="700" fill="#1D4ED8">Zona Tongkat</text>

        <!-- Kerucut Sapuan 30 Derajat ke Atas -->
        <polygon points="114,125 468,20 468,118" fill="#0D9488" fill-opacity="0.14" stroke="#0D9488" stroke-width="1.4" stroke-dasharray="5,3"/>
        <line x1="114" y1="125" x2="468" y2="125" stroke="#94A3B8" stroke-width="1" stroke-dasharray="3,3"/>
        <rect x="130" y="109" width="136" height="14" rx="2" fill="#F8FAFC" fill-opacity="0.88"/>
        <text x="134" y="119" font-size="8.1" font-weight="700" fill="#0F2744">Sudut ~30 deg (30-180 cm)</text>

        <!-- Garis Zona 80 cm & 180 cm -->
        <line x1="275" y1="32" x2="275" y2="208" stroke="#DC2626" stroke-width="1.3" stroke-dasharray="4,3"/>
        <rect x="216" y="164" width="118" height="14" rx="2" fill="#F8FAFC" fill-opacity="0.92"/>
        <text x="220" y="174" font-size="8" font-weight="700" fill="#DC2626">&lt; 80 cm (Getar Cepat 95%)</text>
        <line x1="468" y1="20" x2="468" y2="208" stroke="#D97706" stroke-width="1.3" stroke-dasharray="4,3"/>
        <rect x="348" y="143" width="136" height="14" rx="2" fill="#F8FAFC" fill-opacity="0.92"/>
        <text x="352" y="153" font-size="8" font-weight="700" fill="#B45309">80-180 cm (Getar Sedang 55%)</text>

        <!-- Obstacle Mengambang Dada-Kepala -->
        <rect x="330" y="34" width="66" height="40" rx="5" fill="#FEE2E2" stroke="#DC2626" stroke-width="2"/>
        <text x="339" y="52" font-size="8.8" font-weight="800" fill="#991B1B">OBSTACLE</text>
        <text x="336" y="65" font-size="7.6" fill="#7F1D1D">Ranting / Kanopi</text>

        <!-- Sisi Kanan: Proteksi Kelistrikan Kritis (Vektor presisi) -->
        <rect x="550" y="10" width="320" height="100" rx="7" fill="#FFFFFF" stroke="#DC2626" stroke-width="1.4"/>
        <text x="562" y="27" font-size="9.2" font-weight="800" fill="#991B1B">Proteksi 1: Voltage Divider ECHO (5V -&gt; 3.3V)</text>
        <text x="562" y="51" font-family="Consolas, monospace" font-size="8.1" fill="#0F2744">ECHO 5V</text>
        <line x1="604" y1="48" x2="624" y2="48" stroke="#0F2744" stroke-width="1.4"/>
        <rect x="624" y="40" width="54" height="15" rx="2" fill="#FEF2F2" stroke="#DC2626"/>
        <text x="631" y="51" font-family="Consolas, monospace" font-size="7.5" fill="#991B1B">R1 1k ohm</text>
        <line x1="678" y1="48" x2="736" y2="48" stroke="#0F2744" stroke-width="1.4"/>
        <text x="740" y="51" font-family="Consolas, monospace" font-size="8.1" font-weight="700" fill="#0D9488">GPIO 19 (3.33V)</text>
        <circle cx="705" cy="48" r="2.5" fill="#0F2744"/>
        <line x1="705" y1="48" x2="705" y2="61" stroke="#0F2744" stroke-width="1.4"/>
        <rect x="678" y="61" width="54" height="15" rx="2" fill="#FEF2F2" stroke="#DC2626"/>
        <text x="685" y="72" font-family="Consolas, monospace" font-size="7.5" fill="#991B1B">R2 2k ohm</text>
        <line x1="705" y1="76" x2="705" y2="87" stroke="#0F2744" stroke-width="1.4"/>
        <text x="713" y="88" font-family="Consolas, monospace" font-size="8.1" fill="#0F2744">GND</text>
        <text x="562" y="102" font-size="7.6" fill="#475569">Mencegah kerusakan pin input 3.3V pada ESP32 Main.</text>

        <rect x="550" y="120" width="320" height="102" rx="7" fill="#FFFFFF" stroke="#0D9488" stroke-width="1.4"/>
        <text x="562" y="138" font-size="9.2" font-weight="800" fill="#115E59">Proteksi 2: Driver Motor Getar + Dioda 1N4007</text>
        <text x="562" y="156" font-size="8.2" fill="#334155">GPIO 25 -&gt; Resistor 1k ohm -&gt; Base 2N2222 / MOSFET</text>
        <text x="562" y="173" font-size="8.2" fill="#334155">Motor Getar (+) ke 5V, (-) ke Collector + Dioda 1N4007</text>
        <text x="562" y="190" font-size="8.2" fill="#334155">terpasang paralel terbalik (katoda ke 5V) redam back-EMF.</text>
        <text x="562" y="210" font-size="7.6" fill="#475569">Seluruh modul wajib berbagi Common GND dengan Power Bank.</text>
      </svg>
    </div>

    <div class="grid-2" style="margin-bottom: 6px;">
      <div>
        <table>
          <thead>
            <tr>
              <th>Papan &amp; Modul</th>
              <th>Pin GPIO</th>
              <th>Keterangan Teknis</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>ESP32 Main: HC-SR04</td>
              <td><code>TRIG 18</code> / <code>ECHO 19</code></td>
              <td>ECHO wajib via divider 1k + 2k ohm</td>
            </tr>
            <tr>
              <td>ESP32 Main: GPS NEO-6M</td>
              <td><code>RX2 16</code> / <code>TX2 17</code></td>
              <td>UART2 9600 baud (NMEA TinyGPS++)</td>
            </tr>
            <tr>
              <td>ESP32 Main: Motor Getar</td>
              <td><code>PWM GPIO 25</code></td>
              <td>LEDC 5 kHz via 2N2222 + 1N4007</td>
            </tr>
            <tr>
              <td>UART Link Antar-Board</td>
              <td><code>Main 26/27</code> &lt;-&gt; <code>CAM 13/14</code></td>
              <td>115200 baud silang (TX-RX)</td>
            </tr>
            <tr>
              <td>ESP32-CAM Power</td>
              <td><code>Pin 5V</code> / <code>GND</code></td>
              <td>Dari Power Bank 2A (hindari 3V3)</td>
            </tr>
          </tbody>
        </table>
      </div>
      <div>
        <table>
          <thead>
            <tr>
              <th>Komponen Tambahan</th>
              <th>Qty</th>
              <th>Estimasi (IDR)</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>ESP32-CAM (OV2640 + MB)</td>
              <td>1</td>
              <td>Rp110.000 - 160.000</td>
            </tr>
            <tr>
              <td>Ultrasonik HC-SR04 / JSN</td>
              <td>1</td>
              <td>Rp15.000 - 45.000</td>
            </tr>
            <tr>
              <td>GPS NEO-6M + Antena</td>
              <td>1</td>
              <td>Rp65.000 - 95.000</td>
            </tr>
            <tr>
              <td>Coin Motor + 2N2222 + 1N4007</td>
              <td>1 set</td>
              <td>Rp25.000 - 35.000</td>
            </tr>
            <tr>
              <td>Power Bank 2A + Sabuk + Kabel</td>
              <td>1 set</td>
              <td>Rp100.000 - 170.000</td>
            </tr>
            <tr>
              <td><strong>Total Tambahan</strong></td>
              <td>-</td>
              <td><strong>Rp315.000 - 505.000</strong></td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <div class="card-teal">
      <p>
        <strong>Kesiapan Anggaran &amp; Pin:</strong> Total estimasi Rp315.000 - Rp505.000 berada jauh di bawah pagu maksimal
        <strong>Rp1.000.000,-</strong> pada panduan SIC Batch 8. Pemilihan GPIO 16, 17, 18, 19, 25, 26, 27 (ESP32 Main)
        serta GPIO 13, 14 (ESP32-CAM) aman dari konflik pin strapping boot maupun blok ADC2 saat WiFi aktif.
      </p>
    </div>
  </div>
  <div class="footer">
    <span>Smart Assistance Wearable Belt - Hardware &amp; Pinout Dual-Board</span>
    <span>Halaman 3 dari 6</span>
  </div>
</section>

<!-- ==================== HALAMAN 4: DUAL-AI PIPELINE ==================== -->
<section class="page">
  <div class="content">
    <div class="section-header">
      <div class="section-num">03</div>
      <h2>Pipeline Dual-AI: Edge Impulse Vision &amp; Scikit-learn Risk Fusion</h2>
    </div>
    <p class="lead">
      Arsitektur menggabungkan inferensi Computer Vision on-device untuk aksi getar berlatensi rendah dan model Scikit-learn untuk penilaian risiko serta evaluasi 4 metrik wajib SIC Batch 8.
    </p>

    <div class="svg-box">
      <svg viewBox="0 0 880 218" xmlns="http://www.w3.org/2000/svg">
        <defs>
          <marker id="arr4" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
            <path d="M 0 1 L 10 5 L 0 9 z" fill="#0F2744"/>
          </marker>
        </defs>

        <!-- Jalur A: Edge Impulse Vision -->
        <rect x="10" y="10" width="860" height="92" rx="8" fill="#F0FDFA" stroke="#0D9488" stroke-width="1.4"/>
        <text x="22" y="29" font-size="10" font-weight="800" fill="#115E59">JALUR A: EDGE IMPULSE VISION (ON-DEVICE ESP32-CAM)</text>

        <rect x="22" y="40" width="150" height="48" rx="5" fill="#FFFFFF" stroke="#99F6E4"/>
        <text x="30" y="59" font-size="8.8" font-weight="700" fill="#0F2744">1. Foto Nyata Sudut 30°</text>
        <text x="30" y="74" font-size="7.8" fill="#475569">&gt;= 400 foto (4 kelas)</text>

        <rect x="194" y="40" width="150" height="48" rx="5" fill="#FFFFFF" stroke="#99F6E4"/>
        <text x="202" y="59" font-size="8.8" font-weight="700" fill="#0F2744">2. Impulse 96x96</text>
        <text x="202" y="74" font-size="7.8" fill="#475569">MobileNet / FOMO</text>

        <rect x="366" y="40" width="150" height="48" rx="5" fill="#FFFFFF" stroke="#99F6E4"/>
        <text x="374" y="59" font-size="8.8" font-weight="700" fill="#0F2744">3. EON Quantized int8</text>
        <text x="374" y="74" font-size="7.8" fill="#475569">Hemat RAM &amp; Flash ESP32</text>

        <rect x="538" y="40" width="150" height="48" rx="5" fill="#FFFFFF" stroke="#99F6E4"/>
        <text x="546" y="59" font-size="8.8" font-weight="700" fill="#0F2744">4. Arduino Library (.zip)</text>
        <text x="546" y="74" font-size="7.8" fill="#475569">run_classifier() di CAM</text>

        <rect x="710" y="40" width="146" height="48" rx="5" fill="#FEF2F2" stroke="#DC2626"/>
        <text x="718" y="59" font-size="8.8" font-weight="700" fill="#991B1B">5. Haptic Adaptif</text>
        <text x="718" y="74" font-size="7.8" fill="#7F1D1D">Aktif HANYA jika obstacle</text>

        <line x1="172" y1="64" x2="192" y2="64" stroke="#0F2744" stroke-width="1.5" marker-end="url(#arr4)"/>
        <line x1="344" y1="64" x2="364" y2="64" stroke="#0F2744" stroke-width="1.5" marker-end="url(#arr4)"/>
        <line x1="516" y1="64" x2="536" y2="64" stroke="#0F2744" stroke-width="1.5" marker-end="url(#arr4)"/>
        <line x1="688" y1="64" x2="708" y2="64" stroke="#0F2744" stroke-width="1.5" marker-end="url(#arr4)"/>

        <!-- Jalur B: Scikit-learn Risk Fusion -->
        <rect x="10" y="116" width="860" height="92" rx="8" fill="#EFF6FF" stroke="#1D4ED8" stroke-width="1.4"/>
        <text x="22" y="135" font-size="10" font-weight="800" fill="#1E3A8A">JALUR B: SCIKIT-LEARN RISK FUSION (HOST PYTHON)</text>

        <rect x="22" y="146" width="150" height="48" rx="5" fill="#FFFFFF" stroke="#93C5FD"/>
        <text x="30" y="165" font-size="8.8" font-weight="700" fill="#0F2744">1. dataset_logger.py</text>
        <text x="30" y="180" font-size="7.8" fill="#475569">&gt;= 150 baris CSV nyata</text>

        <rect x="194" y="146" width="150" height="48" rx="5" fill="#FFFFFF" stroke="#93C5FD"/>
        <text x="202" y="165" font-size="8.8" font-weight="700" fill="#0F2744">2. Cleaning &amp; Split 80:20</text>
        <text x="202" y="180" font-size="7.8" fill="#475569">2-400 cm | Stratified y</text>

        <rect x="366" y="146" width="150" height="48" rx="5" fill="#FFFFFF" stroke="#93C5FD"/>
        <text x="374" y="165" font-size="8.8" font-weight="700" fill="#0F2744">3. Seleksi 4 Kandidat</text>
        <text x="374" y="180" font-size="7.8" fill="#475569">RF, DT, KNN, LogReg</text>

        <rect x="538" y="146" width="150" height="48" rx="5" fill="#FFFFFF" stroke="#93C5FD"/>
        <text x="546" y="165" font-size="8.8" font-weight="700" fill="#0F2744">4. Evaluasi 4 Metrik</text>
        <text x="546" y="180" font-size="7.8" fill="#475569">Acc, Prec, Rec/F1, CM</text>

        <rect x="710" y="146" width="146" height="48" rx="5" fill="#FFFFFF" stroke="#0F2744"/>
        <text x="718" y="165" font-size="8.8" font-weight="700" fill="#0F2744">5. risk_model.joblib</text>
        <text x="718" y="180" font-size="7.8" fill="#475569">Aman / Waspada / Bahaya</text>

        <line x1="172" y1="170" x2="192" y2="170" stroke="#0F2744" stroke-width="1.5" marker-end="url(#arr4)"/>
        <line x1="344" y1="170" x2="364" y2="170" stroke="#0F2744" stroke-width="1.5" marker-end="url(#arr4)"/>
        <line x1="516" y1="170" x2="536" y2="170" stroke="#0F2744" stroke-width="1.5" marker-end="url(#arr4)"/>
        <line x1="688" y1="170" x2="708" y2="170" stroke="#0F2744" stroke-width="1.5" marker-end="url(#arr4)"/>
      </svg>
    </div>

    <div class="grid-2" style="margin-bottom: 8px;">
      <div class="card">
        <h3>Pemetaan 4 Kelas CV ke Getar PWM Adaptif</h3>
        <table style="margin-bottom: 0;">
          <thead>
            <tr>
              <th>Prediksi CV</th>
              <th>Syarat Jarak &amp; Conf</th>
              <th>Aksi Motor Getar</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td><span class="badge b-red">obstacle</span></td>
              <td><code>&lt; 80 cm</code>, conf &gt;= 0.60</td>
              <td><strong>Fast Pulse</strong> (PWM 95%, 120/80 ms)</td>
            </tr>
            <tr>
              <td><span class="badge b-amber">obstacle</span></td>
              <td><code>80-180 cm</code>, conf &gt;= 0.60</td>
              <td><strong>Medium Pulse</strong> (PWM 55%, 200/200 ms)</td>
            </tr>
            <tr>
              <td><span class="badge b-blue">tangan</span></td>
              <td>Semua jarak</td>
              <td><strong>MATI (0%)</strong> - Abaikan tangan sendiri</td>
            </tr>
            <tr>
              <td><span class="badge b-teal">tongkat</span></td>
              <td>Semua jarak</td>
              <td><strong>MATI (0%)</strong> - Abaikan tongkat putih</td>
            </tr>
            <tr>
              <td><span class="badge b-green">clear</span></td>
              <td>Semua jarak</td>
              <td><strong>MATI (0%)</strong> - Jalur aman</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="card">
        <h3>Kontrak Scikit-learn Risk Fusion (6 Fitur -&gt; 3 Kelas)</h3>
        <ul>
          <li><strong>Fitur Input:</strong> <code>distance_cm</code>, <code>approach_speed_cm_s</code>, <code>prob_obstacle</code>, <code>prob_tangan</code>, <code>prob_tongkat</code>, <code>prob_clear</code>.</li>
          <li><strong>Target 3 Kelas:</strong> <code>Aman</code>, <code>Waspada</code>, <code>Bahaya</code>.</li>
          <li><strong>Artefak Wajib (<code>ml/artifacts/</code>):</strong>
            <ul>
              <li><code>risk_model.joblib</code> (Pipeline <code>StandardScaler</code> + pemenang Macro F1).</li>
              <li><code>metrics.json</code> (Accuracy, Precision macro/weighted, Recall macro/weighted, F1-Score, &amp; perbandingan 4 algoritma).</li>
              <li><code>confusion_matrix.png</code> (Heatmap siap sisip laporan <code>.docx</code>).</li>
            </ul>
          </li>
        </ul>
      </div>
    </div>

    <div class="card-danger">
      <p>
        <strong>Kebijakan Anti Rule-Based &amp; Kejujuran Model:</strong> Kode tidak boleh menentukan kelas risiko atau kelas objek memakai <code>if distance &lt; 80</code> secara manual. Apabila berkas <code>risk_model.joblib</code> belum dilatih dari data nyata, <code>RiskPredictor</code> melapor jujur <code>risk_source = "model_not_trained"</code> dan Tab Evaluasi menampilkan instruksi pengumpulan data nyata.
      </p>
    </div>
  </div>
  <div class="footer">
    <span>Smart Assistance Wearable Belt - Dual-AI (Edge Impulse + Scikit-learn)</span>
    <span>Halaman 4 dari 6</span>
  </div>
</section>

<!-- ==================== HALAMAN 5: EMQX PROTOCOL & DUAL-CADENCE ==================== -->
<section class="page">
  <div class="content">
    <div class="section-header">
      <div class="section-num">04</div>
      <h2>Protokol EMQX Cloud Serverless, Dual-Cadence &amp; Sinkronisasi</h2>
    </div>
    <p class="lead">
      Sistem mengirimkan paket data setiap 3 detik dalam kondisi normal dan beralih ke pengiriman otomatis instan (cooldown 500 ms) segera setelah objek terdeteksi, lalu menggabungkan foto JPEG dan telemetri melalui event_id.
    </p>

    <div class="svg-box">
      <svg viewBox="0 0 880 250" xmlns="http://www.w3.org/2000/svg">
        <defs>
          <marker id="arr5" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
            <path d="M 0 1 L 10 5 L 0 9 z" fill="#0F2744"/>
          </marker>
          <marker id="arr5r" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
            <path d="M 0 1 L 10 5 L 0 9 z" fill="#DC2626"/>
          </marker>
        </defs>

        <!-- Header Aktor -->
        <rect x="20" y="10" width="110" height="28" rx="5" fill="#0F2744"/>
        <text x="34" y="28" font-size="9" font-weight="700" fill="#FFFFFF">HC-SR04 (30°)</text>
        <rect x="175" y="10" width="110" height="28" rx="5" fill="#0F2744"/>
        <text x="197" y="28" font-size="9" font-weight="700" fill="#FFFFFF">ESP32 Main</text>
        <rect x="330" y="10" width="120" height="28" rx="5" fill="#0D9488"/>
        <text x="344" y="28" font-size="9" font-weight="700" fill="#FFFFFF">ESP32-CAM (EI)</text>
        <rect x="495" y="10" width="110" height="28" rx="5" fill="#1D4ED8"/>
        <text x="515" y="28" font-size="9" font-weight="700" fill="#FFFFFF">EMQX TLS</text>
        <rect x="650" y="10" width="210" height="28" rx="5" fill="#0F2744"/>
        <text x="668" y="28" font-size="9" font-weight="700" fill="#FFFFFF">Worker + SQLite + Streamlit</text>

        <!-- Garis Lifelines -->
        <line x1="75" y1="38" x2="75" y2="238" stroke="#CBD5E1" stroke-width="1.5"/>
        <line x1="230" y1="38" x2="230" y2="238" stroke="#CBD5E1" stroke-width="1.5"/>
        <line x1="390" y1="38" x2="390" y2="238" stroke="#CBD5E1" stroke-width="1.5"/>
        <line x1="550" y1="38" x2="550" y2="238" stroke="#CBD5E1" stroke-width="1.5"/>
        <line x1="755" y1="38" x2="755" y2="238" stroke="#CBD5E1" stroke-width="1.5"/>

        <!-- Skenario A: Instan Object Event -->
        <rect x="15" y="45" width="850" height="110" rx="6" fill="#FEF2F2" fill-opacity="0.45" stroke="#FECACA"/>
        <text x="24" y="61" font-size="8.5" font-weight="800" fill="#991B1B">SKENARIO A: OBJEK TERDETEKSI (OTOMATIS INSTAN, COOLDOWN 500 ms)</text>

        <line x1="75" y1="76" x2="226" y2="76" stroke="#DC2626" stroke-width="1.5" marker-end="url(#arr5r)"/>
        <text x="90" y="72" font-size="7.8" fill="#991B1B" font-weight="700">Jarak 72 cm (&lt;=180 cm)</text>

        <line x1="230" y1="93" x2="386" y2="93" stroke="#0F2744" stroke-width="1.5" marker-end="url(#arr5)"/>
        <text x="242" y="89" font-size="7.8" fill="#0F2744">UART SCAN + event_id</text>

        <line x1="390" y1="111" x2="234" y2="111" stroke="#0D9488" stroke-width="1.5" marker-end="url(#arr5)"/>
        <text x="242" y="107" font-size="7.8" fill="#115E59" font-weight="700">RES: obstacle (0.92) -&gt; GETAR!</text>

        <line x1="230" y1="130" x2="546" y2="130" stroke="#0F2744" stroke-width="1.5" marker-end="url(#arr5)"/>
        <text x="275" y="126" font-size="7.8" fill="#0F2744">Publish JSON telemetry (object_event)</text>

        <line x1="390" y1="146" x2="546" y2="146" stroke="#0D9488" stroke-width="1.5" marker-end="url(#arr5)"/>
        <text x="404" y="142" font-size="7.8" fill="#115E59">Publish Binary JPEG ke frame/{id}</text>

        <line x1="550" y1="138" x2="751" y2="138" stroke="#DC2626" stroke-width="1.6" marker-end="url(#arr5r)"/>
        <text x="565" y="133" font-size="7.8" font-weight="700" fill="#991B1B">UPSERT Join + Pin Merah Timeline</text>

        <!-- Skenario B: Heartbeat Normal 3 Detik -->
        <rect x="15" y="164" width="850" height="74" rx="6" fill="#F0FDF4" fill-opacity="0.55" stroke="#BBF7D0"/>
        <text x="24" y="179" font-size="8.5" font-weight="800" fill="#166534">SKENARIO B: KONDISI NORMAL (PERIODIK SETIAP 3 DETIK)</text>

        <line x1="230" y1="196" x2="386" y2="196" stroke="#0F2744" stroke-width="1.4" marker-end="url(#arr5)"/>
        <text x="242" y="192" font-size="7.8" fill="#0F2744">UART SCAN (periodic_3s)</text>

        <line x1="390" y1="212" x2="234" y2="212" stroke="#15803D" stroke-width="1.4" marker-end="url(#arr5)"/>
        <text x="242" y="208" font-size="7.8" fill="#166534">RES: clear (0.96) -&gt; Motor OFF</text>

        <line x1="230" y1="227" x2="751" y2="227" stroke="#15803D" stroke-width="1.4" marker-end="url(#arr5)"/>
        <rect x="405" y="213" width="182" height="12" rx="2" fill="#F0FDF4"/>
        <text x="410" y="222" font-size="7.8" fill="#166534">JSON + JPEG via EMQX -&gt; Titik Hijau Timeline</text>
      </svg>
    </div>

    <table>
      <thead>
        <tr>
          <th style="width:28%;">Topik EMQX</th>
          <th style="width:18%;">Arah</th>
          <th style="width:10%;">QoS / Ret</th>
          <th style="width:44%;">Muatan &amp; Fungsi Sinkronisasi</th>
        </tr>
      </thead>
      <tbody>
        <tr>
          <td><code>smartbelt/{id}/telemetry</code></td>
          <td>ESP32 Main -&gt; Worker</td>
          <td>QoS 1 / F</td>
          <td>JSON jarak, pemicu (<code>periodic_3s</code>/<code>object_event</code>), GPS, hasil CV, dan status getar PWM.</td>
        </tr>
        <tr>
          <td><code>smartbelt/{id}/frame/{event_id}</code></td>
          <td>ESP32-CAM -&gt; Worker</td>
          <td>QoS 0 / F</td>
          <td>Biner JPEG QVGA (5-12 KB). Digabung ke baris <code>telemetry_events</code> dengan <code>UPSERT</code>.</td>
        </tr>
        <tr>
          <td><code>smartbelt/{id}/phone_gps</code></td>
          <td>HP / UI -&gt; Worker</td>
          <td>QoS 1 / T</td>
          <td>Koordinat fallback saat pengguna berjalan di dalam ruangan (<code>gps_fix = false</code>).</td>
        </tr>
        <tr>
          <td><code>smartbelt/{id}/status</code></td>
          <td>ESP32 LWT -&gt; UI</td>
          <td>QoS 1 / T</td>
          <td>Status <code>online</code> saat konek dan otomatis <code>offline</code> via broker LWT jika koneksi putus.</td>
        </tr>
      </tbody>
    </table>

    <div class="grid-2" style="margin-bottom: 0;">
      <div>
        <div style="font-weight:700; font-size:8.6pt; margin-bottom:2px; color:#0F2744;">Contoh Payload JSON <code>.../telemetry</code></div>
        <pre>{
  "event_id": "belt01-000142",
  "device_id": "belt-01",
  "trigger_type": "object_event",
  "distance_cm": 72.4,
  "gps_fix": true,
  "lat": -6.89148, "lon": 107.61066,
  "cv_label": "obstacle",
  "cv_confidence": 0.92,
  "vibrating": true,
  "pwm_duty": 242,
  "haptic_pattern": "fast_pulse"
}</pre>
      </div>
      <div class="card">
        <h3>Mekanisme Out-of-Order UPSERT (SQLite WAL)</h3>
        <p style="margin-bottom:6px;">
          Karena jalur JSON (ESP32 Main) dan biner JPEG (ESP32-CAM) berjalan paralel ke EMQX, foto bisa tiba lebih cepat atau lebih lambat daripada JSON telemetri.
        </p>
        <ul>
          <li><code>upsert_frame()</code> menyimpan file <code>.jpg</code> ke disk lalu mengisi <code>frame_path</code> pada <code>event_id</code> terkait.</li>
          <li><code>upsert_telemetry()</code> memakai klausa SQL <code>COALESCE(telemetry_events.frame_path, excluded.frame_path)</code> agar foto yang datang lebih dulu tidak pernah tertimpa.</li>
          <li>Mode <code>PRAGMA journal_mode=WAL</code> memastikan pembacaan Streamlit tidak pernah memblokir penulisan Worker.</li>
        </ul>
      </div>
    </div>
  </div>
  <div class="footer">
    <span>Smart Assistance Wearable Belt - Protokol EMQX &amp; Sinkronisasi</span>
    <span>Halaman 5 dari 6</span>
  </div>
</section>

<!-- ==================== HALAMAN 6: DASHBOARD, LLM & RUBRIK ==================== -->
<section class="page">
  <div class="content">
    <div class="section-header">
      <div class="section-num">05</div>
      <h2>Dashboard Keluarga, Asisten LLM Multimodal &amp; Rubrik SIC Batch 8</h2>
    </div>
    <p class="lead">
      Antarmuka Streamlit 4-tab menyajikan pemantauan real-time, peta timeline perjalanan keluarga, tanya-jawab LLM yang terisolasi aman, serta evaluasi model ML yang langsung mendukung laporan .docx dan video demo .mp4.
    </p>

    <div class="grid-4">
      <div class="card-white">
        <div class="badge b-red" style="margin-bottom:4px;">TAB 1</div>
        <h3 style="font-size:9pt; margin:0 0 3px 0;">Live Monitor</h3>
        <p style="font-size:8pt;">Foto terbaru, status banner (Obstacle/Tangan/Tongkat/Clear), jarak, PWM getar, dan grafik jarak Plotly.</p>
      </div>
      <div class="card-white">
        <div class="badge b-teal" style="margin-bottom:4px;">TAB 2</div>
        <h3 style="font-size:9pt; margin:0 0 3px 0;">Timeline Keluarga</h3>
        <p style="font-size:8pt;">Peta rute Folium (polyline + pin merah pada obstacle) serta penjelajah foto &amp; status tiap titik jalan.</p>
      </div>
      <div class="card-white">
        <div class="badge b-amber" style="margin-bottom:4px;">TAB 3</div>
        <h3 style="font-size:9pt; margin:0 0 3px 0;">Asisten LLM</h3>
        <p style="font-size:8pt;">Tanya kondisi perjalanan &amp; analisis foto obstacle terakhir dengan transparansi JSON konteks.</p>
      </div>
      <div class="card-white">
        <div class="badge b-blue" style="margin-bottom:4px;">TAB 4</div>
        <h3 style="font-size:9pt; margin:0 0 3px 0;">Evaluasi &amp; Simulasi</h3>
        <p style="font-size:8pt;">4 Metrik Scikit-learn + Confusion Matrix serta Simulation Mode 16 titik rute tanpa hardware.</p>
      </div>
    </div>

    <div class="svg-box">
      <svg viewBox="0 0 880 128" xmlns="http://www.w3.org/2000/svg">
        <defs>
          <marker id="arr6" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
            <path d="M 0 1 L 10 5 L 0 9 z" fill="#0F2744"/>
          </marker>
        </defs>
        <rect x="8" y="8" width="864" height="112" rx="8" fill="#FFFBEB" stroke="#D97706" stroke-width="1.3"/>
        <text x="20" y="27" font-size="9.5" font-weight="800" fill="#92400E">ALUR GUARDRAILS ASISTEN LLM MULTIMODAL (ISOLATED SIDECAR)</text>

        <rect x="20" y="38" width="160" height="66" rx="5" fill="#FFFFFF" stroke="#CBD5E1"/>
        <text x="28" y="56" font-size="8.6" font-weight="700" fill="#0F2744">1. Context Builder</text>
        <text x="28" y="70" font-size="7.6" fill="#475569">SQLite + Foto JPEG Obstacle</text>
        <text x="28" y="84" font-size="7.6" fill="#DC2626">Jika kosong: blok halusinasi</text>

        <rect x="205" y="38" width="165" height="66" rx="5" fill="#FFFFFF" stroke="#0D9488"/>
        <text x="213" y="56" font-size="8.6" font-weight="700" fill="#115E59">2. Gemini Multimodal</text>
        <text x="213" y="70" font-size="7.6" fill="#475569">gemini-2.5-flash (free tier)</text>
        <text x="213" y="84" font-size="7.6" fill="#475569">Circuit Breaker (timeout 12s)</text>

        <rect x="395" y="38" width="155" height="66" rx="5" fill="#FFFFFF" stroke="#1D4ED8"/>
        <text x="403" y="56" font-size="8.6" font-weight="700" fill="#1E3A8A">3. Fallback Ollama</text>
        <text x="403" y="70" font-size="7.6" fill="#475569">localhost:11434 (offline)</text>
        <text x="403" y="84" font-size="7.6" fill="#475569">Jika API error/kuota habis</text>

        <rect x="575" y="38" width="140" height="66" rx="5" fill="#FFFFFF" stroke="#64748B"/>
        <text x="583" y="56" font-size="8.6" font-weight="700" fill="#0F2744">4. Fallback Lokal</text>
        <text x="583" y="70" font-size="7.6" fill="#475569">Ringkasan deterministik</text>
        <text x="583" y="84" font-size="7.6" fill="#475569">Sistem inti 100% aman</text>

        <rect x="740" y="38" width="120" height="66" rx="5" fill="#FEF2F2" stroke="#DC2626"/>
        <text x="748" y="56" font-size="8.4" font-weight="700" fill="#991B1B">5. Safety Banner</text>
        <text x="748" y="70" font-size="7.5" fill="#7F1D1D">Bukan pengganti</text>
        <text x="748" y="84" font-size="7.5" fill="#7F1D1D">sabuk keselamatan</text>

        <line x1="180" y1="71" x2="203" y2="71" stroke="#0F2744" stroke-width="1.4" marker-end="url(#arr6)"/>
        <line x1="370" y1="71" x2="393" y2="71" stroke="#0F2744" stroke-width="1.4" marker-end="url(#arr6)"/>
        <line x1="550" y1="71" x2="573" y2="71" stroke="#0F2744" stroke-width="1.4" marker-end="url(#arr6)"/>
        <line x1="715" y1="71" x2="738" y2="71" stroke="#0F2744" stroke-width="1.4" marker-end="url(#arr6)"/>
      </svg>
    </div>

    <table>
      <thead>
        <tr>
          <th style="width:24%;">Rubrik SIC Batch 8</th>
          <th style="width:10%;">Bobot</th>
          <th style="width:66%;">Bukti Pemenuhan pada Proyek Ini</th>
        </tr>
      </thead>
      <tbody>
        <tr>
          <td><strong>Project Structure</strong></td>
          <td><strong>10%</strong></td>
          <td>Masalah spesifik tunanetra (dada ke atas) + BOM tambahan Rp315rb-505rb (&lt;= Rp1jt).</td>
        </tr>
        <tr>
          <td><strong>Implementation: Hardware</strong></td>
          <td><strong>20%</strong></td>
          <td>Dual-Board pinout aman, voltage divider 1k/2k, driver MOSFET + dioda 1N4007, wiring rapi.</td>
        </tr>
        <tr>
          <td><strong>Implementation: AI + IoT</strong></td>
          <td><strong>30%</strong></td>
          <td>Edge Impulse 4 kelas + Scikit-learn 4 metrik, EMQX dual-cadence, Streamlit Timeline + Simulation + LLM.</td>
        </tr>
        <tr>
          <td><strong>Laporan (.docx) &amp; Tim</strong></td>
          <td><strong>20%</strong></td>
          <td>Laporan Word 14 bagian lengkap (tanpa slide), diagram alur, matriks uji T-01..T-08, pembagian 4 peran tim.</td>
        </tr>
        <tr>
          <td><strong>Video Demo (.mp4)</strong></td>
          <td><strong>20%</strong></td>
          <td>Video 3-7 menit demonstrasi nyata: tangan (diam), tongkat (diam), obstacle (getar + EMQX + Timeline + LLM).</td>
        </tr>
      </tbody>
    </table>

    <div class="card">
      <h3>Perintah Cepat Eksekusi Proyek</h3>
      <pre>python -m pytest -v tests/                        # Jalankan seluruh uji otomatis unit &amp; integrasi
streamlit run dashboard/app.py                    # Buka Dashboard 4-Tab + Simulation Mode
python -m iot_bridge.emqx_worker                  # Jalankan Worker EMQX Cloud TLS &amp; SQLite
python -m iot_bridge.dataset_logger --label Aman  # Rekam dataset nyata CSV (min. 150 baris)
python -m ml.src.train_risk_model                 # Latih Scikit-learn (4 metrik &amp; CM PNG)</pre>
    </div>
  </div>
  <div class="footer">
    <span>Smart Assistance Wearable Belt - Dashboard, LLM &amp; Ketertelusuran Rubrik</span>
    <span>Halaman 6 dari 6</span>
  </div>
</section>

</body>
</html>
"""


def generate_pdf() -> Path:
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    html_content = _build_html()
    assert "\u2014" not in html_content, "Karakter em-dash dilarang dalam HTML panduan."
    HTML_PATH.write_text(html_content, encoding="utf-8")

    browser = _find_browser_executable()
    file_url = HTML_PATH.resolve().as_uri()
    cmd = [
        str(browser),
        "--headless=new",
        "--disable-gpu",
        "--no-pdf-header-footer",
        f"--print-to-pdf={PDF_PATH.resolve()}",
        file_url,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if res.returncode != 0 or not PDF_PATH.exists():
        raise RuntimeError(f"Gagal membuat PDF: rc={res.returncode}, stderr={res.stderr}")

    # Bersihkan file HTML sementara agar folder docs tetap rapi
    if HTML_PATH.exists():
        HTML_PATH.unlink()
    return PDF_PATH


if __name__ == "__main__":
    out_pdf = generate_pdf()
    print(f"PDF berhasil dibuat: {out_pdf} ({out_pdf.stat().st_size} byte)")
