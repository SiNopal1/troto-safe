"""
Dashboard Monitoring Keluarga & Asisten AI - Smart Assistance Belt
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
from llm_assistant.guardrails import CircuitBreaker, SafeLLMAssistant
from llm_assistant.providers import GeminiProvider, OllamaProvider
from ml.src.risk_predictor import RiskPredictor


def _read_secret(key: str, default: str = "") -> str:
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
                background-color: #F1F5F9;
                color: #0B1220;
            }
            .stApp h1, .stApp h2, .stApp h3, .stApp h4,
            .stApp p, .stApp label, .stApp span {
                color: #0B1220;
            }
            /* Sidebar high-contrast dark theme */
            section[data-testid="stSidebar"] {
                background-color: #0B1220;
                border-right: 2px solid #1E293B;
            }
            section[data-testid="stSidebar"] h1,
            section[data-testid="stSidebar"] h2,
            section[data-testid="stSidebar"] h3,
            section[data-testid="stSidebar"] p,
            section[data-testid="stSidebar"] label,
            section[data-testid="stSidebar"] span,
            section[data-testid="stSidebar"] div {
                color: #F8FAFC !important;
            }
            section[data-testid="stSidebar"] code {
                background-color: #1E293B !important;
                color: #38BDF8 !important;
                padding: 2px 6px;
                border-radius: 4px;
            }
            section[data-testid="stSidebar"] button {
                background-color: #1E293B !important;
                color: #FFFFFF !important;
                border: 1px solid #475569 !important;
                font-weight: 600 !important;
            }
            section[data-testid="stSidebar"] button:hover {
                background-color: #334155 !important;
                border-color: #94A3B8 !important;
            }
            section[data-testid="stSidebar"] button[kind="primary"] {
                background-color: #0D9488 !important;
                border-color: #14B8A6 !important;
                color: #FFFFFF !important;
            }
            section[data-testid="stSidebar"] [data-baseweb="select"] > div {
                background-color: #1E293B !important;
                border: 1px solid #475569 !important;
                color: #FFFFFF !important;
            }
            /* High-contrast tabs (never invisible in browser dark mode) */
            .stTabs [data-baseweb="tab-list"] {
                gap: 8px;
                background-color: #E2E8F0;
                padding: 6px;
                border-radius: 10px;
                border: 1px solid #CBD5E1;
            }
            .stTabs [data-baseweb="tab"] {
                background-color: #FFFFFF;
                color: #0B1220 !important;
                border-radius: 8px;
                padding: 8px 16px;
                font-weight: 700;
                border: 1px solid #CBD5E1;
            }
            .stTabs [data-baseweb="tab"] p {
                color: #0B1220 !important;
                font-weight: 700 !important;
            }
            .stTabs [aria-selected="true"] {
                background-color: #0B1220 !important;
                color: #FFFFFF !important;
                border-color: #0B1220 !important;
            }
            .stTabs [aria-selected="true"] p {
                color: #FFFFFF !important;
            }
            /* Compact header bar */
            .belt-topbar {
                display: flex;
                align-items: center;
                justify-content: space-between;
                flex-wrap: wrap;
                gap: 10px;
                padding: 12px 18px;
                border-radius: 10px;
                background-color: #0B1220;
                color: #FFFFFF;
                margin-bottom: 14px;
            }
            .belt-topbar-title {
                font-size: 1.25rem;
                font-weight: 800;
                color: #FFFFFF !important;
                margin: 0;
            }
            .belt-pill {
                display: inline-block;
                padding: 4px 12px;
                border-radius: 999px;
                font-size: 0.82rem;
                font-weight: 800;
                letter-spacing: 0.04em;
            }
            .pill-online { background-color: #16A34A; color: #FFFFFF !important; }
            .pill-wait { background-color: #D97706; color: #FFFFFF !important; }
            .pill-offline { background-color: #DC2626; color: #FFFFFF !important; }
            .pill-live { background-color: #0284C7; color: #FFFFFF !important; }
            /* High-contrast status banners */
            .belt-banner {
                padding: 14px 18px;
                border-radius: 10px;
                font-size: 1.02rem;
                font-weight: 800;
                margin-bottom: 14px;
                border: 2px solid;
            }
            .banner-danger {
                background-color: #FEE2E2;
                border-color: #DC2626;
                color: #7F1D1D !important;
            }
            .banner-safe {
                background-color: #DCFCE7;
                border-color: #16A34A;
                color: #14532D !important;
            }
            .banner-info {
                background-color: #DBEAFE;
                border-color: #2563EB;
                color: #1E3A8A !important;
            }
            .banner-warn {
                background-color: #FEF3C7;
                border-color: #D97706;
                color: #78350F !important;
            }
            /* High-contrast KPI cards */
            .belt-kpi-card {
                background-color: #FFFFFF;
                border: 2px solid #94A3B8;
                border-left: 6px solid #0B1220;
                border-radius: 10px;
                padding: 12px 14px;
                margin-bottom: 10px;
            }
            .kpi-danger { border-left-color: #DC2626; }
            .kpi-safe { border-left-color: #16A34A; }
            .kpi-info { border-left-color: #2563EB; }
            .kpi-warn { border-left-color: #D97706; }
            .belt-kpi-label {
                font-size: 0.78rem;
                color: #334155 !important;
                font-weight: 800;
                text-transform: uppercase;
                letter-spacing: 0.05em;
            }
            .belt-kpi-value {
                font-size: 1.55rem;
                color: #0B1220 !important;
                font-weight: 800;
                margin-top: 2px;
                line-height: 1.2;
            }
            .belt-kpi-sub {
                font-size: 0.85rem;
                color: #1E293B !important;
                font-weight: 600;
                margin-top: 4px;
            }
            /* Alert readability override */
            [data-testid="stAlert"] {
                background-color: #FFFFFF !important;
                border: 2px solid #94A3B8 !important;
                color: #0B1220 !important;
            }
            [data-testid="stAlert"] p {
                color: #0B1220 !important;
                font-weight: 600;
            }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _render_kpi_card(label: str, value: str, subtext: str = "", tone: str = "") -> None:
    tone_cls = f" kpi-{tone}" if tone else ""
    st.markdown(
        f"""
        <div class="belt-kpi-card{tone_cls}">
            <div class="belt-kpi-label">{label}</div>
            <div class="belt-kpi-value">{value}</div>
            <div class="belt-kpi-sub">{subtext}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _resolve_location(
    latest: dict[str, Any] | None,
    session_events: list[dict[str, Any]],
    storage: BeltStorage,
    device_id: str,
) -> tuple[float | None, float | None, str, bool]:
    """Return (lat, lon, source_label, is_fallback). Falls back to last known location."""
    if latest is not None and latest.get("lat") is not None and latest.get("lon") is not None:
        return float(latest["lat"]), float(latest["lon"]), str(latest.get("location_source", "gps")), False

    for ev in reversed(session_events):
        if ev.get("lat") is not None and ev.get("lon") is not None:
            return float(ev["lat"]), float(ev["lon"]), "Lokasi sebelumnya", True

    for ev in storage.get_recent_events(limit=50, device_id=device_id):
        if ev.get("lat") is not None and ev.get("lon") is not None:
            return float(ev["lat"]), float(ev["lon"]), "Lokasi terakhir", True

    phone_gps = storage.get_fresh_phone_gps(device_id, max_age_sec=86400 * 30)
    if phone_gps and phone_gps.get("lat") is not None and phone_gps.get("lon") is not None:
        return float(phone_gps["lat"]), float(phone_gps["lon"]), "GPS HP terakhir", True

    return None, None, "Belum ada GPS", False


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
    storage: BeltStorage,
    device_id: str,
) -> None:
    if latest is None:
        st.info("Menunggu data live dari EMQX. Atau pilih Simulasi di sidebar.")
        return

    cv_label = str(latest.get("cv_label", "unknown"))
    cv_conf = float(latest.get("cv_confidence") or 0.0) * 100.0
    dist_cm = latest.get("distance_cm")
    vibrating = bool(latest.get("vibrating", False))
    pwm_duty = int(latest.get("pwm_duty") or 0)
    pwm_pct = round(pwm_duty * 100 / 255)
    dist_txt = f"{dist_cm:.1f} cm" if dist_cm is not None else "-"

    if cv_label == "obstacle" and vibrating:
        st.markdown(
            f'<div class="belt-banner banner-danger">BAHAYA OBSTACLE | {dist_txt} | GETAR {pwm_pct}%</div>',
            unsafe_allow_html=True,
        )
    elif cv_label in {"tangan", "tongkat"}:
        st.markdown(
            f'<div class="belt-banner banner-info">{cv_label.upper()} ({cv_conf:.0f}%) | GETAR MATI</div>',
            unsafe_allow_html=True,
        )
    elif cv_label in {"camera_error", "camera_timeout", "ei_error", "untrained_capture", "unknown"}:
        st.markdown(
            f'<div class="belt-banner banner-warn">KAMERA: {cv_label.upper()} | {dist_txt} | GETAR MATI</div>',
            unsafe_allow_html=True,
        )
    else:
        st.markdown(
            f'<div class="belt-banner banner-safe">JALUR AMAN | {cv_label.upper()} {cv_conf:.0f}% | GETAR MATI</div>',
            unsafe_allow_html=True,
        )

    lat, lon, loc_src, is_loc_fallback = _resolve_location(latest, session_events, storage, device_id)

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        speed = float(latest.get("approach_speed_cm_s") or 0.0)
        dist_tone = "danger" if (dist_cm is not None and dist_cm <= 80) else ("warn" if (dist_cm is not None and dist_cm <= 180) else "safe")
        _render_kpi_card("Jarak", dist_txt, f"Laju {speed:.1f} cm/s", tone=dist_tone)
    with c2:
        cv_tone = "danger" if cv_label == "obstacle" else ("safe" if cv_label == "clear" else "info")
        _render_kpi_card("Kamera", cv_label.upper(), f"Akurasi {cv_conf:.0f}%", tone=cv_tone)
    with c3:
        _render_kpi_card("Motor Getar", "AKTIF" if vibrating else "MATI", f"PWM {pwm_pct}%", tone="danger" if vibrating else "safe")
    with c4:
        loc_val = f"{lat:.5f}, {lon:.5f}" if (lat is not None and lon is not None) else "Belum ada"
        loc_tone = "warn" if is_loc_fallback else ("safe" if lat is not None else "")
        _render_kpi_card("Lokasi", loc_val, loc_src, tone=loc_tone)

    col_chart, col_cam = st.columns([1.45, 1.0], gap="medium")

    with col_chart:
        st.markdown("#### Grafik Jarak (cm)")
        if session_events:
            df_chart = pd.DataFrame(session_events[-40:])
            df_chart["waktu"] = pd.to_datetime(df_chart["timestamp"], errors="coerce").dt.strftime("%H:%M:%S")
            fig = go.Figure()
            fig.add_trace(
                go.Scatter(
                    x=df_chart["waktu"],
                    y=df_chart["distance_cm"],
                    mode="lines+markers",
                    name="Jarak",
                    line=dict(color="#0B1220", width=3),
                    marker=dict(
                        size=9,
                        color=[
                            "#DC2626" if str(lbl) == "obstacle" else "#16A34A"
                            for lbl in df_chart["cv_label"]
                        ],
                    ),
                )
            )
            fig.add_hline(y=180, line_dash="dash", line_color="#D97706", annotation_text="180 cm")
            fig.add_hline(y=80, line_dash="dot", line_color="#DC2626", annotation_text="80 cm")
            fig.update_layout(
                height=310,
                margin=dict(l=15, r=15, t=15, b=25),
                xaxis_title="Waktu",
                yaxis_title="cm",
                plot_bgcolor="#FFFFFF",
                paper_bgcolor="#FFFFFF",
                font=dict(color="#0B1220", size=12),
            )
            st.plotly_chart(fig, use_container_width=True)

    with col_cam:
        st.markdown("#### Kamera & Probabilitas")
        frame_path = latest.get("frame_path")
        if frame_path and Path(str(frame_path)).exists():
            st.image(str(frame_path), caption=str(latest.get("timestamp", ""))[11:19], use_container_width=True)
        else:
            st.info("Belum ada frame kamera.")

        probs = latest.get("cv_probs") or {}
        if probs:
            prob_df = pd.DataFrame(
                [{"Kelas": k.capitalize(), "%": round(float(v) * 100.0, 1)} for k, v in probs.items()]
            )
            st.dataframe(prob_df, hide_index=True, use_container_width=True)


def _render_timeline_tab(
    storage: BeltStorage,
    sessions: list[dict[str, Any]],
    selected_session_id: str | None,
    device_id: str,
) -> None:
    if not sessions or not selected_session_id:
        st.info("Belum ada sesi perjalanan.")
        return

    only_obs = st.checkbox("Hanya Obstacle", value=False)
    events = storage.get_session_events(selected_session_id, only_obstacles=only_obs)
    if not events:
        st.info("Tidak ada event pada filter ini.")
        return

    geo_events = [e for e in events if e.get("lat") is not None and e.get("lon") is not None]

    col_map, col_detail = st.columns([1.2, 1.0], gap="medium")
    with col_map:
        st.markdown("#### Peta Rute")
        if geo_events:
            center_lat = float(geo_events[-1]["lat"])
            center_lon = float(geo_events[-1]["lon"])
            m = folium.Map(location=[center_lat, center_lon], zoom_start=17, control_scale=True)
            coords = [[float(e["lat"]), float(e["lon"])] for e in geo_events]
            if len(coords) >= 2:
                folium.PolyLine(coords, color="#0B1220", weight=4, opacity=0.9).add_to(m)

            for idx, ev in enumerate(geo_events, start=1):
                lbl = str(ev.get("cv_label", "unknown"))
                color = "red" if lbl == "obstacle" else ("blue" if lbl in {"tangan", "tongkat"} else "green")
                folium.CircleMarker(
                    location=[float(ev["lat"]), float(ev["lon"])],
                    radius=8 if lbl == "obstacle" else 5,
                    color=color,
                    fill=True,
                    fill_color=color,
                    fill_opacity=0.9,
                    tooltip=f"#{idx} {lbl.upper()} ({ev.get('distance_cm')} cm)",
                ).add_to(m)
            st_folium(m, width=None, height=380, use_container_width=True, returned_objects=[])
        else:
            fb_lat, fb_lon, fb_src, _ = _resolve_location(events[-1], events, storage, device_id)
            if fb_lat is not None and fb_lon is not None:
                st.caption(f"Fallback: {fb_src} ({fb_lat:.5f}, {fb_lon:.5f})")
                m = folium.Map(location=[fb_lat, fb_lon], zoom_start=17, control_scale=True)
                folium.Marker([fb_lat, fb_lon], tooltip=fb_src).add_to(m)
                st_folium(m, width=None, height=360, use_container_width=True, returned_objects=[])
            else:
                st.info("Belum ada koordinat GPS.")

    with col_detail:
        st.markdown("#### Detail Titik")
        options = {
            f"{i:02d}. {str(ev.get('timestamp'))[11:19]} | {str(ev.get('cv_label')).upper()} ({ev.get('distance_cm')} cm)": ev
            for i, ev in enumerate(events, start=1)
        }
        selected_label = st.selectbox("Pilih titik", list(options.keys()), index=len(options) - 1)
        chosen = options[selected_label]

        f_path = chosen.get("frame_path")
        if f_path and Path(str(f_path)).exists():
            st.image(str(f_path), use_container_width=True)

        c_lat, c_lon, c_src, _ = _resolve_location(chosen, events, storage, device_id)
        loc_str = f"{c_lat:.5f}, {c_lon:.5f} ({c_src})" if c_lat is not None else "Belum ada"
        st.markdown(
            f"- **Jarak**: `{chosen.get('distance_cm')} cm`\n"
            f"- **Kamera**: `{chosen.get('cv_label')}` (`{float(chosen.get('cv_confidence') or 0) * 100:.0f}%`)\n"
            f"- **Getar**: `{'AKTIF' if chosen.get('vibrating') else 'MATI'}`\n"
            f"- **Lokasi**: `{loc_str}`"
        )

    st.markdown("#### Log Sesi")
    table_rows = [
        {
            "Waktu": str(e.get("timestamp"))[11:19],
            "Jarak (cm)": e.get("distance_cm"),
            "Kamera": e.get("cv_label"),
            "Conf (%)": round(float(e.get("cv_confidence") or 0.0) * 100.0, 0),
            "Getar": "Ya" if e.get("vibrating") else "Tidak",
            "Lokasi": e.get("location_source"),
        }
        for e in reversed(events[-50:])
    ]
    st.dataframe(pd.DataFrame(table_rows), hide_index=True, use_container_width=True)


def _render_llm_tab(
    storage: BeltStorage,
    settings: Settings,
    selected_session_id: str | None,
) -> None:
    context = build_grounded_context(
        storage,
        session_id=selected_session_id,
        stale_after_sec=45,
        history_limit=50,
    )
    assistant = _build_assistant(settings)

    n50 = int(context.get("last_50_count") or 0)
    stats50 = context.get("last_50_stats") or {}
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        _render_kpi_card("Data AI", f"{n50}/50", "Rekaman aktif", tone="info")
    with c2:
        _render_kpi_card("Obstacle", str(stats50.get("obstacle_count", 0)), "Dari 50 data", tone="danger")
    with c3:
        _render_kpi_card("Getar", str(stats50.get("vibrating_count", 0)), "Aktifasi D22", tone="warn")
    with c4:
        _render_kpi_card("Tren Jarak", str(stats50.get("distance_trend", "stabil")).upper(), f"Min {stats50.get('min_distance_cm', '-')} cm", tone="safe")

    tail_rows = context.get("timeline_tail") or []
    ctrl1, ctrl2 = st.columns([2, 1])
    with ctrl1:
        attach_img = st.checkbox("Sertakan foto terakhir", value=settings.llm_include_image)
    with ctrl2:
        if tail_rows:
            csv_bytes = pd.DataFrame(tail_rows).to_csv(index=False).encode("utf-8")
            st.download_button(
                "Unduh CSV (50 Data)",
                data=csv_bytes,
                file_name="smartbelt_last_50_events.csv",
                mime="text/csv",
                use_container_width=True,
            )

    q_cols = st.columns(3)
    quick_question: str | None = None
    if q_cols[0].button("Kondisi sekarang", use_container_width=True):
        quick_question = "Ringkas kondisi sabuk sekarang: jarak, kamera, getar, dan lokasi secara singkat."
    if q_cols[1].button("Tren 50 data", use_container_width=True):
        quick_question = "Ringkas tren 50 data terakhir: jumlah obstacle, jarak terdekat, dan tren."
    if q_cols[2].button("Cek kendala", use_container_width=True):
        quick_question = "Apakah ada kendala sensor, kamera, getar, atau GPS pada 50 data terakhir? Jawab singkat."

    if "llm_chat_history" not in st.session_state:
        st.session_state["llm_chat_history"] = []

    user_input = st.chat_input("Tanya AI Assistant...")
    active_question = quick_question or user_input

    if active_question:
        res = assistant.answer_question(
            question=active_question,
            context=context,
            attach_obstacle_image=attach_img,
        )
        st.session_state["llm_chat_history"].append({"question": active_question, "response": res})

    for item in reversed(st.session_state["llm_chat_history"]):
        res = item["response"]
        with st.container(border=True):
            st.markdown(f"**Anda:** {item['question']}")
            st.markdown(f"**AI:** {res.answer}")
            st.caption(f"{res.provider_used} | {n50} data")


def _render_eval_tab(settings: Settings) -> None:
    metrics_path = settings.risk_model_path.parent / "metrics.json"
    cm_path = settings.risk_model_path.parent / "confusion_matrix.png"

    if metrics_path.exists():
        metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
        c1, c2, c3, c4 = st.columns(4)
        with c1:
            _render_kpi_card("Accuracy", f"{metrics['accuracy'] * 100:.1f}%", metrics["selected_model"], tone="safe")
        with c2:
            _render_kpi_card("Precision", f"{metrics['precision_macro'] * 100:.1f}%", "Macro", tone="info")
        with c3:
            _render_kpi_card("Recall", f"{metrics['recall_macro'] * 100:.1f}%", "Macro", tone="info")
        with c4:
            _render_kpi_card("F1-Score", f"{metrics['f1_macro'] * 100:.1f}%", f"{metrics['dataset_rows']} data", tone="safe")

        col_tbl, col_cm = st.columns([1.15, 1.0], gap="medium")
        with col_tbl:
            st.dataframe(pd.DataFrame(metrics.get("model_comparison", [])), hide_index=True, use_container_width=True)
        with col_cm:
            if cm_path.exists():
                st.image(str(cm_path), caption="Confusion Matrix", use_container_width=True)
    else:
        st.info("Model belum dilatih. Jalankan `python -m ml.src.train_risk_model`.")


def _render_topbar(status_label: str, is_live_mode: bool) -> None:
    if status_label == "ONLINE":
        pill_cls = "pill-online"
    elif status_label in {"MENUNGGU", "SIMULATED"}:
        pill_cls = "pill-wait"
    else:
        pill_cls = "pill-offline"

    live_badge = '<span class="belt-pill pill-live">AUTO 3s</span>' if is_live_mode else ""
    st.markdown(
        f"""
        <div class="belt-topbar">
            <div class="belt-topbar-title">Smart Belt Monitor</div>
            <div>
                <span class="belt-pill {pill_cls}">{status_label}</span>
                {live_badge}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def main() -> None:
    st.set_page_config(
        page_title="Smart Belt Monitor",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    _inject_styles()

    settings = load_settings()
    storage = BeltStorage(db_path=settings.sqlite_db_path, frames_dir=settings.frames_dir)
    predictor = RiskPredictor(model_path=settings.risk_model_path)
    simulator = WalkingSimulator(storage=storage, predictor=predictor, device_id=settings.device_id)

    with st.sidebar:
        st.title("Smart Belt")
        mode = st.radio(
            "Mode",
            ["Live (EMQX)", "Simulasi"],
            index=0,
            key="data_source_mode",
        )
        is_live_mode = mode.startswith("Live")

        dev_status = storage.get_device_status(settings.device_id)
        raw_status = str(dev_status.get("status", "offline")).upper() if dev_status else "OFFLINE"
        status_label = "MENUNGGU" if (is_live_mode and raw_status == "SIMULATED") else raw_status
        st.caption(f"EMQX: `{settings.emqx_host}`")
        st.caption(f"Status: **{status_label}** | Live 3 detik")

        if not is_live_mode:
            st.markdown("---")
            if st.button("Demo 16 Titik", type="primary", use_container_width=True):
                st.session_state["active_session_id"] = simulator.run_full_demo_session()
                st.rerun()

            sim_cols = st.columns(2)
            if sim_cols[0].button("Obstacle <80", use_container_width=True):
                ev = simulator.inject_single_event("obstacle_close", st.session_state.get("active_session_id"))
                st.session_state["active_session_id"] = ev["session_id"]
                st.rerun()
            if sim_cols[1].button("Obstacle 124", use_container_width=True):
                ev = simulator.inject_single_event("obstacle_mid", st.session_state.get("active_session_id"))
                st.session_state["active_session_id"] = ev["session_id"]
                st.rerun()

            sim_cols2 = st.columns(2)
            if sim_cols2[0].button("Tangan", use_container_width=True):
                ev = simulator.inject_single_event("tangan", st.session_state.get("active_session_id"))
                st.session_state["active_session_id"] = ev["session_id"]
                st.rerun()
            if sim_cols2[1].button("Aman", use_container_width=True):
                ev = simulator.inject_single_event("clear", st.session_state.get("active_session_id"))
                st.session_state["active_session_id"] = ev["session_id"]
                st.rerun()

        st.markdown("---")
        sessions = storage.list_sessions(include_simulated=not is_live_mode)
        selected_session_id: str | None = None
        if sessions:
            sess_map = {
                f"{s['session_id'][-15:]} ({s['total_events']} ev)": s["session_id"]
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
            chosen_label = st.selectbox("Sesi Aktif", list(sess_map.keys()), index=default_idx)
            selected_session_id = sess_map[chosen_label]
            st.session_state["active_session_id"] = selected_session_id
        else:
            st.session_state.pop("active_session_id", None)

        if st.button("Refresh", use_container_width=True):
            st.rerun()

        with st.expander("GPS Fallback"):
            in_lat = st.number_input("Lat", value=-6.89148, format="%.5f")
            in_lon = st.number_input("Lon", value=107.61066, format="%.5f")
            if st.button("Simpan GPS", use_container_width=True):
                storage.update_phone_gps(settings.device_id, lat=float(in_lat), lon=float(in_lon), accuracy_m=8.0)
                st.success("Tersimpan.")

    def _render_live_block() -> None:
        fresh_status = storage.get_device_status(settings.device_id)
        f_raw = str(fresh_status.get("status", "offline")).upper() if fresh_status else "OFFLINE"
        f_label = "MENUNGGU" if (is_live_mode and f_raw == "SIMULATED") else f_raw
        _render_topbar(f_label, is_live_mode)

        live_sessions = storage.list_sessions(include_simulated=not is_live_mode)
        live_sid = selected_session_id
        if is_live_mode and live_sessions and live_sid is None:
            live_sid = live_sessions[0]["session_id"]
        latest_ev = storage.get_latest_event(session_id=live_sid) if live_sid else None
        sess_ev = storage.get_session_events(live_sid) if live_sid else []
        _render_live_tab(latest_ev, sess_ev, storage, settings.device_id)

    tab_live, tab_timeline, tab_llm, tab_eval = st.tabs(
        ["Live", "Peta & Log", "AI Assistant", "Model AI"]
    )

    with tab_live:
        if hasattr(st, "fragment"):
            @st.fragment(run_every=3)
            def _live_fragment() -> None:
                _render_live_block()

            _live_fragment()
        else:
            _render_live_block()
            if is_live_mode:
                time.sleep(3)
                st.rerun()

    with tab_timeline:
        _render_timeline_tab(storage, sessions, selected_session_id, settings.device_id)
    with tab_llm:
        _render_llm_tab(storage, settings, selected_session_id)
    with tab_eval:
        _render_eval_tab(settings)


if __name__ == "__main__":
    main()
