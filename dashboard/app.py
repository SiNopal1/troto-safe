"""
Dashboard Monitoring Keluarga & Asisten LLM - Smart Assistance Belt
===================================================================
Menyediakan 4 tab terpadu:
1. Live Monitor (foto kamera, jarak, aksi CV, motor getar PWM, lokasi, grafik jarak real-time)
2. Timeline & Peta Perjalanan Keluarga (peta rute Folium + penjelajah kejadian per titik)
3. Asisten LLM Keluarga (Gemini Multimodal / Ollama Fallback dengan Guardrails)
4. Evaluasi Model AI (4 metrik wajib Scikit-learn, Confusion Matrix, & panduan Edge Impulse)
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from typing import Any

import folium
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from streamlit_folium import st_folium

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from dashboard.simulator import WalkingSimulator
from iot_bridge.config import Settings, load_settings
from iot_bridge.storage import BeltStorage
from llm_assistant.context_builder import build_grounded_context
from llm_assistant.guardrails import SAFETY_DISCLAIMER, CircuitBreaker, SafeLLMAssistant
from llm_assistant.providers import GeminiProvider, OllamaProvider
from ml.src.risk_predictor import RiskPredictor


def _read_secret(key: str, default: str = "") -> str:
    """Membaca kredensial dari environment variable atau st.secrets secara aman."""
    env_val = os.getenv(key)
    if env_val:
        return env_val
    try:
        if key in st.secrets:
            return str(st.secrets[key])
    except Exception:
        pass
    return default


def _inject_styles() -> None:
    st.markdown(
        """
        <style>
            .stApp {
                background-color: #F4F7FA;
                color: #0F2744;
            }
            .belt-hero {
                padding: 16px 20px;
                border-radius: 10px;
                border-left: 6px solid #0D9488;
                background-color: #FFFFFF;
                border-top: 1px solid #E2E8F0;
                border-right: 1px solid #E2E8F0;
                border-bottom: 1px solid #E2E8F0;
                margin-bottom: 16px;
            }
            .belt-banner-danger {
                background-color: #FEF2F2;
                border: 1px solid #FECACA;
                border-left: 6px solid #DC2626;
                color: #991B1B;
                padding: 14px 18px;
                border-radius: 8px;
                font-weight: 600;
                margin-bottom: 14px;
            }
            .belt-banner-info {
                background-color: #EFF6FF;
                border: 1px solid #BFDBFE;
                border-left: 6px solid #1D4ED8;
                color: #1E3A8A;
                padding: 14px 18px;
                border-radius: 8px;
                font-weight: 600;
                margin-bottom: 14px;
            }
            .belt-banner-safe {
                background-color: #F0FDF4;
                border: 1px solid #BBF7D0;
                border-left: 6px solid #15803D;
                color: #14532D;
                padding: 14px 18px;
                border-radius: 8px;
                font-weight: 600;
                margin-bottom: 14px;
            }
            .belt-banner-warn {
                background-color: #FFFBEB;
                border: 1px solid #FDE68A;
                border-left: 6px solid #D97706;
                color: #92400E;
                padding: 14px 18px;
                border-radius: 8px;
                font-weight: 600;
                margin-bottom: 14px;
            }
            .belt-kpi-card {
                background-color: #FFFFFF;
                border: 1px solid #CBD5E1;
                border-radius: 8px;
                padding: 12px 14px;
                margin-bottom: 10px;
            }
            .belt-kpi-label {
                font-size: 0.78rem;
                color: #475569;
                font-weight: 600;
                text-transform: uppercase;
                letter-spacing: 0.03em;
            }
            .belt-kpi-value {
                font-size: 1.35rem;
                color: #0F2744;
                font-weight: 700;
                margin-top: 2px;
            }
            .belt-kpi-sub {
                font-size: 0.82rem;
                color: #334155;
                margin-top: 2px;
            }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _render_kpi_card(label: str, value: str, subtext: str = "") -> None:
    st.markdown(
        f"""
        <div class="belt-kpi-card">
            <div class="belt-kpi-label">{label}</div>
            <div class="belt-kpi-value">{value}</div>
            <div class="belt-kpi-sub">{subtext}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _build_assistant(settings: Settings) -> SafeLLMAssistant:
    api_key = _read_secret("GEMINI_API_KEY", settings.gemini_api_key)
    gemini_model = _read_secret("GEMINI_MODEL", settings.gemini_model)
    ollama_url = _read_secret("OLLAMA_BASE_URL", settings.ollama_base_url)
    ollama_model = _read_secret("OLLAMA_MODEL", settings.ollama_model)

    if "llm_circuit_breaker" not in st.session_state:
        st.session_state["llm_circuit_breaker"] = CircuitBreaker(
            failure_threshold=2, recovery_seconds=60
        )

    has_gemini = bool(api_key and api_key != "your_gemini_api_key_here")
    llm_enabled = settings.llm_enabled or has_gemini

    primary = GeminiProvider(
        api_key=api_key,
        model=gemini_model,
        timeout_sec=settings.llm_timeout_seconds,
    )
    fallback = OllamaProvider(
        base_url=ollama_url,
        model=ollama_model,
        timeout_sec=settings.llm_timeout_seconds,
    )

    return SafeLLMAssistant(
        primary_provider=primary,
        fallback_provider=fallback,
        enabled=llm_enabled,
        include_image=settings.llm_include_image,
        circuit_breaker=st.session_state["llm_circuit_breaker"],
    )


def _render_live_tab(
    latest: dict[str, Any] | None,
    session_events: list[dict[str, Any]],
) -> None:
    if latest is None:
        st.info(
            "Belum ada data telemetri yang masuk ke SQLite. "
            "Jalankan 'python -m iot_bridge.emqx_worker' untuk perangkat fisik, "
            "atau aktifkan 'Simulation Mode' di sidebar kiri untuk mencoba langsung."
        )
        return

    cv_label = str(latest.get("cv_label", "unknown"))
    cv_conf = float(latest.get("cv_confidence") or 0.0) * 100.0
    dist_cm = latest.get("distance_cm")
    vibrating = bool(latest.get("vibrating", False))
    pattern = str(latest.get("haptic_pattern", "off"))
    pwm_duty = int(latest.get("pwm_duty") or 0)
    trigger_type = str(latest.get("trigger_type", "periodic_3s"))

    if cv_label == "obstacle" and vibrating:
        st.markdown(
            f'<div class="belt-banner-danger">PERINGATAN OBSTACLE DADA-KEPALA ({dist_cm} cm) | '
            f'Motor Getar AKTIF ({pattern}, PWM {round(pwm_duty * 100 / 255)}%) | Pemicu: {trigger_type}</div>',
            unsafe_allow_html=True,
        )
    elif cv_label in {"tangan", "tongkat"}:
        st.markdown(
            f'<div class="belt-banner-info">TERIDENTIFIKASI {cv_label.upper()} PENGGUNA ({cv_conf:.1f}%) | '
            f'Motor Getar MATI (Diabaikan agar tidak mengganggu pengguna) | Pemicu: {trigger_type}</div>',
            unsafe_allow_html=True,
        )
    elif cv_label in {"camera_error", "camera_timeout", "ei_error", "untrained_capture", "unknown"}:
        st.markdown(
            f'<div class="belt-banner-warn">PERINGATAN KAMERA / CV ({cv_label.upper()}) | '
            f'Jarak terukur: {dist_cm} cm | Motor Getar MATI | Pemicu: {trigger_type}</div>',
            unsafe_allow_html=True,
        )
    else:
        st.markdown(
            f'<div class="belt-banner-safe">JALUR DADA KE ATAS AMAN ({cv_label.upper()}, {cv_conf:.1f}%) | '
            f'Motor Getar MATI | Pemicu: {trigger_type}</div>',
            unsafe_allow_html=True,
        )

    col_img, col_kpi = st.columns([1.05, 1.35], gap="medium")

    with col_img:
        st.subheader("Tangkapan Kamera ESP32-CAM")
        frame_path = latest.get("frame_path")
        if frame_path and Path(str(frame_path)).exists():
            st.image(
                str(frame_path),
                caption=f"Event: {latest.get('event_id')} | Waktu: {latest.get('timestamp')}",
                width="stretch",
            )
        else:
            st.warning("Frame JPEG untuk event terbaru belum tiba atau belum tersedia.")

        probs = latest.get("cv_probs") or {}
        if probs:
            prob_df = pd.DataFrame(
                [
                    {"Kelas": k.capitalize(), "Probabilitas (%)": round(float(v) * 100.0, 1)}
                    for k, v in probs.items()
                ]
            )
            st.dataframe(prob_df, hide_index=True, width="stretch")

    with col_kpi:
        st.subheader("Telemetri & Aksi Real-Time")
        k1, k2 = st.columns(2)
        with k1:
            dist_txt = f"{dist_cm:.1f} cm" if dist_cm is not None else "-"
            speed = float(latest.get("approach_speed_cm_s") or 0.0)
            _render_kpi_card("Jarak Ultrasonik (30 deg)", dist_txt, f"Laju mendekat: {speed:.1f} cm/dtk")

            haptic_txt = "BERGETAR" if vibrating else "MATI (0%)"
            _render_kpi_card(
                "Aksi Motor Getar",
                haptic_txt,
                f"Pola: {pattern} | PWM: {pwm_duty}/255",
            )
        with k2:
            _render_kpi_card(
                "Hasil Computer Vision",
                f"{cv_label.upper()}",
                f"Confidence: {cv_conf:.1f}% | Mode: {trigger_type}",
            )

            risk_lbl = str(latest.get("risk_label", "untrained")).upper()
            risk_src = str(latest.get("risk_source", "model_not_trained"))
            _render_kpi_card(
                "Risiko (Scikit-learn)",
                risk_lbl,
                f"Sumber: {risk_src}",
            )

        lat = latest.get("lat")
        lon = latest.get("lon")
        loc_src = str(latest.get("location_source", "no_fix"))
        loc_txt = f"{lat:.5f}, {lon:.5f}" if (lat is not None and lon is not None) else "Koordinat belum terkunci"
        _render_kpi_card(
            "Lokasi Terkini",
            loc_txt,
            f"Sumber lokasi: {loc_src} | Perangkat: {latest.get('device_id')}",
        )

    st.subheader("Grafik Historis Jarak Sensor (cm)")
    if session_events:
        df_chart = pd.DataFrame(session_events)
        df_chart["waktu_label"] = pd.to_datetime(df_chart["timestamp"], errors="coerce").dt.strftime("%H:%M:%S")
        fig = go.Figure()
        fig.add_trace(
            go.Scatter(
                x=df_chart["waktu_label"],
                y=df_chart["distance_cm"],
                mode="lines+markers",
                name="Jarak Terukur (cm)",
                line=dict(color="#0F2744", width=2.5),
                marker=dict(
                    size=9,
                    color=[
                        "#DC2626" if str(lbl) == "obstacle" else "#0D9488"
                        for lbl in df_chart["cv_label"]
                    ],
                ),
            )
        )
        fig.add_hline(y=180, line_dash="dash", line_color="#D97706", annotation_text="Batas Deteksi (180 cm)")
        fig.add_hline(y=80, line_dash="dot", line_color="#DC2626", annotation_text="Zona Dekat Getar Cepat (80 cm)")
        fig.update_layout(
            height=300,
            margin=dict(l=20, r=20, t=20, b=30),
            xaxis_title="Waktu Pengamatan",
            yaxis_title="Jarak (cm)",
            plot_bgcolor="#FFFFFF",
            paper_bgcolor="#FFFFFF",
        )
        st.plotly_chart(fig, width="stretch")


def _render_timeline_tab(
    storage: BeltStorage,
    sessions: list[dict[str, Any]],
    selected_session_id: str | None,
) -> None:
    st.subheader("Timeline & Peta Perjalanan Keluarga")
    if not sessions or not selected_session_id:
        st.info("Belum ada sesi perjalanan tersimpan. Jalankan Simulation Mode atau hubungkan perangkat terlebih dahulu.")
        return

    only_obs = st.checkbox("Tampilkan hanya kejadian Obstacle & Getar", value=False)
    events = storage.get_session_events(selected_session_id, only_obstacles=only_obs)
    if not events:
        st.warning("Tidak ada event pada filter yang dipilih untuk sesi ini.")
        return

    geo_events = [e for e in events if e.get("lat") is not None and e.get("lon") is not None]

    col_map, col_detail = st.columns([1.2, 1.0], gap="medium")
    with col_map:
        st.markdown("**Peta Rute Perjalanan**")
        if geo_events:
            center_lat = float(geo_events[-1]["lat"])
            center_lon = float(geo_events[-1]["lon"])
            m = folium.Map(location=[center_lat, center_lon], zoom_start=17, control_scale=True)

            coords = [[float(e["lat"]), float(e["lon"])] for e in geo_events]
            if len(coords) >= 2:
                folium.PolyLine(coords, color="#0F2744", weight=4, opacity=0.8).add_to(m)

            for idx, ev in enumerate(geo_events, start=1):
                lbl = str(ev.get("cv_label", "unknown"))
                vib = bool(ev.get("vibrating", False))
                color = "red" if lbl == "obstacle" else ("blue" if lbl in {"tangan", "tongkat"} else "green")
                popup_txt = (
                    f"#{idx} {ev.get('waypoint_name') or ev.get('event_id')}<br>"
                    f"CV: {lbl} ({float(ev.get('cv_confidence') or 0)*100:.0f}%)<br>"
                    f"Jarak: {ev.get('distance_cm')} cm | Getar: {'YA' if vib else 'TIDAK'}"
                )
                folium.CircleMarker(
                    location=[float(ev["lat"]), float(ev["lon"])],
                    radius=8 if lbl == "obstacle" else 5,
                    color=color,
                    fill=True,
                    fill_color=color,
                    fill_opacity=0.85,
                    popup=folium.Popup(popup_txt, max_width=240),
                    tooltip=f"#{idx} {lbl.upper()} ({ev.get('distance_cm')} cm)",
                ).add_to(m)

            st_folium(m, width=None, height=400, use_container_width=True, returned_objects=[])
        else:
            st.warning(
                "Belum ada koordinat GPS pada sesi ini. Jika menguji di dalam ruangan (indoor), "
                "gunakan form 'Injektor GPS Smartphone Fallback' di sidebar kiri."
            )

    with col_detail:
        st.markdown("**Penjelajah Kejadian Kronologis (Pilih Titik untuk Melihat Foto)**")
        options = {
            f"{i:02d}. [{str(ev.get('timestamp'))[11:19]}] {str(ev.get('cv_label')).upper()} "
            f"({ev.get('distance_cm')} cm) - {'GETAR' if ev.get('vibrating') else 'AMAN'}": ev
            for i, ev in enumerate(events, start=1)
        }
        selected_label = st.selectbox("Pilih titik timeline:", list(options.keys()), index=len(options) - 1)
        chosen = options[selected_label]

        f_path = chosen.get("frame_path")
        if f_path and Path(str(f_path)).exists():
            st.image(str(f_path), caption=f"Dokumentasi titik: {chosen.get('waypoint_name') or chosen.get('event_id')}", width="stretch")
        else:
            st.info("Tidak ada foto JPEG tersimpan untuk titik timeline ini.")

        st.markdown(
            f"- **Event ID**: `{chosen.get('event_id')}` (`{chosen.get('trigger_type')}`)\n"
            f"- **Jarak & Laju**: `{chosen.get('distance_cm')} cm` (kecepatan mendekat `{chosen.get('approach_speed_cm_s')} cm/s`)\n"
            f"- **Hasil CV**: `{chosen.get('cv_label')}` (`{float(chosen.get('cv_confidence') or 0)*100:.1f}%`)\n"
            f"- **Aksi Motor Getar**: `{'BERGETAR (' + str(chosen.get('haptic_pattern')) + ')' if chosen.get('vibrating') else 'MATI'}`\n"
            f"- **Koordinat**: `{chosen.get('lat')}, {chosen.get('lon')}` (`{chosen.get('location_source')}`)"
        )

    st.markdown("**Tabel Lengkap Log Perjalanan Sesi Ini**")
    table_rows = [
        {
            "Waktu": str(e.get("timestamp"))[:19].replace("T", " "),
            "Titik": e.get("waypoint_name") or e.get("event_id"),
            "Pemicu": e.get("trigger_type"),
            "Jarak (cm)": e.get("distance_cm"),
            "Hasil CV": e.get("cv_label"),
            "Conf (%)": round(float(e.get("cv_confidence") or 0.0) * 100.0, 1),
            "Bergetar": "Ya" if e.get("vibrating") else "Tidak",
            "Pola PWM": e.get("haptic_pattern"),
            "Sumber Lokasi": e.get("location_source"),
        }
        for e in events
    ]
    st.dataframe(pd.DataFrame(table_rows), hide_index=True, width="stretch")


def _render_llm_tab(
    storage: BeltStorage,
    settings: Settings,
    selected_session_id: str | None,
) -> None:
    st.subheader("Customer Service AI Smart Belt (Konteks 50 Data Terakhir)")
    st.warning(SAFETY_DISCLAIMER)

    context = build_grounded_context(
        storage,
        session_id=selected_session_id,
        stale_after_sec=45,
        history_limit=50,
    )
    assistant = _build_assistant(settings)

    n50 = int(context.get("last_50_count") or 0)
    stats50 = context.get("last_50_stats") or {}
    st.info(
        f"Konteks aktif: **{n50}/50 data terakhir** dari EMQX -> SQLite | "
        f"Obstacle: **{stats50.get('obstacle_count', 0)}** | "
        f"Getar D22: **{stats50.get('vibrating_count', 0)}** | "
        f"Jarak Min/Rata: **{stats50.get('min_distance_cm', '-')} / {stats50.get('avg_distance_cm', '-')} cm** "
        f"(Tren: **{stats50.get('distance_trend', 'stabil')}**)"
    )

    tail_rows = context.get("timeline_tail") or []
    ctrl_col1, ctrl_col2 = st.columns([2, 1])
    with ctrl_col1:
        attach_img = st.checkbox(
            "Sertakan foto obstacle terakhir untuk analisis visual (Gemini Multimodal)",
            value=settings.llm_include_image,
        )
    with ctrl_col2:
        if tail_rows:
            csv_bytes = pd.DataFrame(tail_rows).to_csv(index=False).encode("utf-8")
            st.download_button(
                "Unduh 50 Data Terakhir (.csv)",
                data=csv_bytes,
                file_name="smartbelt_last_50_events.csv",
                mime="text/csv",
                use_container_width=True,
            )

    q_cols = st.columns(3)
    quick_question: str | None = None
    if q_cols[0].button("Cek kondisi sabuk saya sekarang", use_container_width=True):
        quick_question = (
            "Sebagai Customer Service Smart Belt, cek dan jelaskan kondisi sabuk saya saat ini "
            "termasuk jarak HC-SR04, hasil kamera CV, status getaran D22, dan GPS."
        )
    if q_cols[1].button("Analisis tren 50 data terakhir", use_container_width=True):
        quick_question = (
            "Analisis tren 50 data terakhir dari sabuk saya: berapa obstacle yang muncul, "
            "jarak terdekat, rata-rata jarak, dan apakah objek cenderung mendekat atau menjauh?"
        )
    if q_cols[2].button("Kenapa sensor, D22, atau GPS bermasalah?", use_container_width=True):
        quick_question = (
            "Sebagai Customer Service teknis, periksa apakah ada kendala pada sensor HC-SR04, "
            "kamera CV, getaran D22, atau GPS pada 50 data terakhir dan beri saran perbaikannya."
        )

    if "llm_chat_history" not in st.session_state:
        st.session_state["llm_chat_history"] = []

    user_input = st.chat_input("Hubungi Customer Service AI (tanyakan kondisi 50 data terakhir, sensor, D22, GPS)...")
    active_question = quick_question or user_input

    if active_question:
        res = assistant.answer_question(
            question=active_question,
            context=context,
            attach_obstacle_image=attach_img,
        )
        st.session_state["llm_chat_history"].append(
            {
                "question": active_question,
                "response": res,
            }
        )

    for item in reversed(st.session_state["llm_chat_history"]):
        res = item["response"]
        with st.container(border=True):
            st.markdown(f"**Pertanyaan Pengguna:** {item['question']}")
            st.markdown(f"**Customer Service AI:**\n\n{res.answer}")
            st.caption(
                f"Provider: `{res.provider_used}` | Konteks: `{n50} data terakhir` | Foto dianalisis: `{'Ya' if res.used_image else 'Tidak'}`"
                + (f" | Fallback catatan: {res.error_note}" if res.error_note else "")
            )

    with st.expander("Inspeksi Konteks 50 Data Nyata (Anti-Halusinasi Payload)"):
        st.json(context)


def _render_eval_tab(settings: Settings) -> None:
    st.subheader("Evaluasi Model AI (Standar Wajib SIC Batch 8)")
    metrics_path = settings.risk_model_path.parent / "metrics.json"
    cm_path = settings.risk_model_path.parent / "confusion_matrix.png"

    st.markdown("#### 1. Model Risk Fusion Tabular (Scikit-learn: Aman / Waspada / Bahaya)")
    if metrics_path.exists():
        metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
        c1, c2, c3, c4 = st.columns(4)
        with c1:
            _render_kpi_card("Accuracy", f"{metrics['accuracy'] * 100:.1f}%", f"Model: {metrics['selected_model']}")
        with c2:
            _render_kpi_card("Precision (Macro)", f"{metrics['precision_macro'] * 100:.1f}%", f"Weighted: {metrics['precision_weighted'] * 100:.1f}%")
        with c3:
            _render_kpi_card("Recall (Macro)", f"{metrics['recall_macro'] * 100:.1f}%", f"Weighted: {metrics['recall_weighted'] * 100:.1f}%")
        with c4:
            _render_kpi_card("F1-Score (Macro)", f"{metrics['f1_macro'] * 100:.1f}%", f"Sampel: {metrics['dataset_rows']} baris")

        col_tbl, col_cm = st.columns([1.15, 1.0], gap="medium")
        with col_tbl:
            st.markdown("**Perbandingan Kandidat Algoritma (Stratified 80:20)**")
            st.dataframe(pd.DataFrame(metrics.get("model_comparison", [])), hide_index=True, width="stretch")
        with col_cm:
            if cm_path.exists():
                st.image(str(cm_path), caption="Confusion Matrix Model Terpilih", width="stretch")
    else:
        st.info(
            "Model Scikit-learn belum dilatih dari data sensor nyata (`ml/artifacts/metrics.json` belum ada). "
            "Kumpulkan minimal 150 baris data asli terlebih dahulu dengan `python -m iot_bridge.dataset_logger`, "
            "lalu jalankan `python -m ml.src.train_risk_model`."
        )

    st.divider()
    st.markdown("#### 2. Model Computer Vision On-Device (Edge Impulse di ESP32-CAM)")
    st.markdown(
        "- **Kelas Target (4 Kelas)**: `obstacle` (picu getar), `tangan` (tidak getar), `tongkat` (tidak getar), `clear` (tidak getar).\n"
        "- **Arsitektur Edge**: Input `96x96`, kuantisasi `int8` via EON Compiler, diekspor sebagai Arduino Library ke `firmware/esp32_cam/esp32_cam.ino`.\n"
        "- **Kolektor Data Nyata**: Gunakan `firmware/esp32_cam_dataset_collector/esp32_cam_dataset_collector.ino` untuk mengambil >= 400 foto lapangan dari sudut ikat pinggang 30 derajat."
    )


def main() -> None:
    st.set_page_config(
        page_title="Smart Assistance Belt - Dashboard Keluarga",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    _inject_styles()

    settings = load_settings()
    storage = BeltStorage(db_path=settings.sqlite_db_path, frames_dir=settings.frames_dir)
    predictor = RiskPredictor(model_path=settings.risk_model_path)
    simulator = WalkingSimulator(storage=storage, predictor=predictor, device_id=settings.device_id)

    with st.sidebar:
        st.title("Kendali Smart Belt")
        mode = st.radio(
            "Sumber Data",
            ["Live (EMQX / SQLite)", "Simulation Mode (Tanpa Hardware)"],
            index=1 if storage.get_latest_event() is None else 0,
            key="data_source_mode",
        )
        is_live_mode = mode.startswith("Live")

        dev_status = storage.get_device_status(settings.device_id)
        status_label = str(dev_status.get("status", "offline")).upper() if dev_status else "BELUM TERHUBUNG"
        if is_live_mode and status_label == "SIMULATED":
            status_label = "MENUNGGU DATA LIVE"
        st.caption(f"Broker EMQX: `{settings.emqx_host}:{settings.emqx_port}` | Status Sabuk: **{status_label}**")

        if mode.startswith("Simulation"):
            st.markdown("---")
            st.markdown("**Kontrol Simulasi Perjalanan**")
            if st.button("Buat Sesi Demo Lengkap (16 Titik)", type="primary", use_container_width=True):
                sid = simulator.run_full_demo_session()
                st.session_state["active_session_id"] = sid
                st.rerun()

            sim_cols = st.columns(2)
            if sim_cols[0].button("Obstacle <80 cm", use_container_width=True):
                ev = simulator.inject_single_event("obstacle_close", st.session_state.get("active_session_id"))
                st.session_state["active_session_id"] = ev["session_id"]
                st.rerun()
            if sim_cols[1].button("Obstacle 124 cm", use_container_width=True):
                ev = simulator.inject_single_event("obstacle_mid", st.session_state.get("active_session_id"))
                st.session_state["active_session_id"] = ev["session_id"]
                st.rerun()

            sim_cols2 = st.columns(2)
            if sim_cols2[0].button("Tangan (Aman)", use_container_width=True):
                ev = simulator.inject_single_event("tangan", st.session_state.get("active_session_id"))
                st.session_state["active_session_id"] = ev["session_id"]
                st.rerun()
            if sim_cols2[1].button("Tongkat (Aman)", use_container_width=True):
                ev = simulator.inject_single_event("tongkat", st.session_state.get("active_session_id"))
                st.session_state["active_session_id"] = ev["session_id"]
                st.rerun()

            if st.button("Heartbeat Aman (3 Detik)", use_container_width=True):
                ev = simulator.inject_single_event("clear", st.session_state.get("active_session_id"))
                st.session_state["active_session_id"] = ev["session_id"]
                st.rerun()

        st.markdown("---")
        with st.expander("Injektor GPS Smartphone (Fallback Indoor)"):
            in_lat = st.number_input("Latitude", value=-6.89148, format="%.5f")
            in_lon = st.number_input("Longitude", value=107.61066, format="%.5f")
            if st.button("Simpan Lokasi HP Fallback", use_container_width=True):
                storage.update_phone_gps(settings.device_id, lat=float(in_lat), lon=float(in_lon), accuracy_m=8.0)
                st.success("Koordinat fallback tersimpan di cache SQLite.")

        sessions = storage.list_sessions(include_simulated=not is_live_mode)
        selected_session_id: str | None = None
        if sessions:
            sess_map = {
                f"{s['session_id']} ({s['total_events']} ev, {s['obstacle_events'] or 0} obs)": s["session_id"]
                for s in sessions
            }
            default_idx = 0
            if "active_session_id" in st.session_state:
                active_val = st.session_state["active_session_id"]
                matched = False
                for idx, val in enumerate(sess_map.values()):
                    if val == active_val:
                        default_idx = idx
                        matched = True
                        break
                if not matched:
                    st.session_state.pop("active_session_id", None)
            chosen_sess_label = st.selectbox("Sesi Perjalanan Aktif", list(sess_map.keys()), index=default_idx)
            selected_session_id = sess_map[chosen_sess_label]
            st.session_state["active_session_id"] = selected_session_id
        else:
            st.session_state.pop("active_session_id", None)
            if is_live_mode:
                st.info("Mode Live aktif: menunggu telemetri nyata dari EMQX (belum ada sesi live di SQLite).")

        if st.button("Muat Ulang Data", use_container_width=True):
            st.rerun()

        auto_refresh = st.checkbox("Auto-Refresh Live (3 detik)", value=False)

        with st.expander("Panduan Bridge Serial -> EMQX"):
            st.markdown(
                "Jalankan 3 perintah terpisah di PowerShell (tutup Serial Monitor Arduino IDE dulu):\n"
                "```powershell\n"
                "python -m iot_bridge.serial_to_emqx --serial-port COM8\n"
                "python -m iot_bridge.emqx_worker\n"
                "python -m streamlit run dashboard/app.py\n"
                "```"
            )

    st.markdown(
        """
        <div class="belt-hero">
            <h2 style="margin:0; color:#0F2744;">Smart Assistance Wearable Belt - Pemantauan Tunanetra</h2>
            <p style="margin:4px 0 0 0; color:#334155;">
                Deteksi objek dada ke atas (ESP32 + HC-SR04 + Onboard CV + EMQX + Timeline Keluarga + Customer Service LLM).
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    latest_event = storage.get_latest_event(session_id=selected_session_id) if selected_session_id else None
    session_events = storage.get_session_events(selected_session_id) if selected_session_id else []

    tab_live, tab_timeline, tab_llm, tab_eval = st.tabs(
        [
            "1. Live Monitor",
            "2. Timeline & Peta Keluarga",
            "3. Customer Service AI (50 Data)",
            "4. Evaluasi Model AI",
        ]
    )

    with tab_live:
        _render_live_tab(latest_event, session_events)
    with tab_timeline:
        _render_timeline_tab(storage, sessions, selected_session_id)
    with tab_llm:
        _render_llm_tab(storage, settings, selected_session_id)
    with tab_eval:
        _render_eval_tab(settings)

    if auto_refresh:
        time.sleep(3)
        st.rerun()


if __name__ == "__main__":
    main()
