"""
Smart Belt operational dashboard built with native Streamlit 1.67 components.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import pandas as pd
import pydeck as pdk
import streamlit as st

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from dashboard.simulator import WalkingSimulator
from iot_bridge.config import Settings, load_settings
from iot_bridge.storage import BeltStorage
from llm_assistant.context_builder import build_grounded_context, serialize_context_for_llm
from llm_assistant.guardrails import CircuitBreaker, SafeLLMAssistant
from llm_assistant.providers import GeminiProvider, OllamaProvider
from ml.src.risk_predictor import RiskPredictor

CHAT_SUGGESTIONS: dict[str, str] = {
    ":material/sensors: Kondisi sekarang": (
        "Ringkas kondisi sabuk sekarang: jarak, kamera, getar, dan lokasi secara singkat."
    ),
    ":material/trending_up: Tren 50 data": (
        "Ringkas tren 50 data terakhir: jumlah obstacle, jarak terdekat, dan arah perubahan jarak."
    ),
    ":material/build: Cek kendala": (
        "Apakah ada kendala sensor, kamera, getar, atau GPS pada 50 data terakhir? Jawab singkat."
    ),
}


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


@st.cache_resource(max_entries=2)
def _get_risk_predictor(model_path_str: str) -> RiskPredictor:
    return RiskPredictor(model_path=Path(model_path_str))


@st.cache_data(ttl=60, max_entries=4)
def _load_model_metrics(metrics_path_str: str) -> dict[str, Any] | None:
    path = Path(metrics_path_str)
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _resolve_location(
    latest: dict[str, Any] | None,
    session_events: list[dict[str, Any]],
    storage: BeltStorage,
    device_id: str,
) -> tuple[float | None, float | None, str, bool]:
    """Return (lat, lon, source_label, is_fallback). Falls back to last known location."""
    if latest is not None and latest.get("lat") is not None and latest.get("lon") is not None:
        return float(latest["lat"]), float(latest["lon"]), str(latest.get("location_source", "GPS aktif")), False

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


GEMINI_MODEL_NAME = "gemini-3.6-flash"


def _resolve_gemini_runtime(settings: Settings) -> tuple[str, str, bool]:
    """Return (api_key, model_name, is_ready) locked to gemini-3.6-flash."""
    session_key = str(st.session_state.get("gemini_api_key_input", "") or "").strip()
    api_key = session_key or _read_secret("GEMINI_API_KEY", settings.gemini_api_key).strip()
    has_gemini = bool(api_key and api_key != "your_gemini_api_key_here")
    return api_key, GEMINI_MODEL_NAME, has_gemini


def _build_assistant(settings: Settings) -> SafeLLMAssistant:
    api_key, gemini_model, has_gemini = _resolve_gemini_runtime(settings)
    ollama_url = _read_secret("OLLAMA_BASE_URL", settings.ollama_base_url)
    ollama_model = _read_secret("OLLAMA_MODEL", settings.ollama_model)

    if st.session_state.get("_last_gemini_key_sig") != api_key:
        st.session_state["_last_gemini_key_sig"] = api_key
        st.session_state["llm_circuit_breaker"] = CircuitBreaker(
            failure_threshold=2, recovery_seconds=60
        )
    elif "llm_circuit_breaker" not in st.session_state:
        st.session_state["llm_circuit_breaker"] = CircuitBreaker(
            failure_threshold=2, recovery_seconds=60
        )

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


def _status_badge_spec(status_label: str) -> tuple[str, str, str]:
    if status_label == "ONLINE":
        return "Online", ":material/check_circle:", "green"
    if status_label in {"MENUNGGU", "SIMULATED"}:
        lbl = "Simulasi" if status_label == "SIMULATED" else "Menunggu data"
        return lbl, ":material/schedule:", "orange"
    return "Offline", ":material/sensors_off:", "red"


def _render_header_row(status_label: str, is_live_mode: bool, latest_ts: str | None = None) -> None:
    with st.container(horizontal=True, vertical_alignment="center", horizontal_alignment="distribute"):
        st.subheader("Smart Belt monitor", icon=":material/sensors:")
        with st.container(horizontal=True, vertical_alignment="center"):
            b_text, b_icon, b_color = _status_badge_spec(status_label)
            st.badge(b_text, icon=b_icon, color=b_color)
            if is_live_mode:
                st.badge("Live 3 dtk", icon=":material/sync:", color="blue")
            if latest_ts:
                st.caption(f"Update {latest_ts[11:19]}")


def _render_live_tab(
    latest: dict[str, Any] | None,
    session_events: list[dict[str, Any]],
    storage: BeltStorage,
    device_id: str,
) -> None:
    if latest is None:
        st.info(
            "Nyalakan sabuk atau pilih mode Simulasi di sidebar.",
            title="Menunggu data telemetri",
            icon=":material/hourglass_top:",
        )
        return

    cv_label = str(latest.get("cv_label", "unknown"))
    cv_conf = float(latest.get("cv_confidence") or 0.0) * 100.0
    dist_cm = latest.get("distance_cm")
    vibrating = bool(latest.get("vibrating", False))
    pwm_duty = int(latest.get("pwm_duty") or 0)
    pwm_pct = round(pwm_duty * 100 / 255)
    dist_txt = f"{dist_cm:.1f} cm" if dist_cm is not None else "-"

    if cv_label == "obstacle" and vibrating:
        st.error(
            f"Motor getar aktif ({pwm_pct}%).",
            title=f"Bahaya obstacle ({dist_txt})",
            icon=":material/warning:",
        )
    elif cv_label in {"tangan", "tongkat"}:
        st.info(
            "Getar dimatikan otomatis agar tidak mengganggu.",
            title=f"{cv_label.capitalize()} terdeteksi ({cv_conf:.0f}%)",
            icon=":material/pan_tool:",
        )
    elif cv_label in {"camera_error", "camera_timeout", "ei_error", "untrained_capture", "unknown"}:
        st.warning(
            f"Jarak sensor {dist_txt}. Motor getar mati.",
            title=f"Gangguan kamera ({cv_label})",
            icon=":material/videocam_off:",
        )
    else:
        st.success(
            "Motor getar mati.",
            title=f"Jalur aman ({cv_conf:.0f}%)",
            icon=":material/check_circle:",
        )

    lat, lon, loc_src, is_loc_fallback = _resolve_location(latest, session_events, storage, device_id)
    dist_spark = [
        float(e["distance_cm"])
        for e in session_events[-25:]
        if e.get("distance_cm") is not None
    ]
    speed = float(latest.get("approach_speed_cm_s") or 0.0)

    with st.grid(4, gap="small"):
        st.metric(
            "Jarak sensor",
            dist_txt,
            delta=0 if abs(speed) < 0.05 else f"{speed:+.1f} cm/s",
            delta_description="stabil" if abs(speed) < 0.05 else None,
            delta_color="inverse",
            icon=":material/straighten:",
            border=True,
            height="stretch",
            chart_data=dist_spark if len(dist_spark) >= 2 else None,
            chart_type="line",
        )
        st.metric(
            "Kamera CV",
            cv_label.capitalize(),
            delta=f"Akurasi {cv_conf:.0f}%",
            delta_color="off",
            delta_arrow="off",
            icon=":material/photo_camera:",
            border=True,
            height="stretch",
        )
        st.metric(
            "Motor getar",
            "Aktif" if vibrating else "Mati",
            delta=f"PWM {pwm_pct}%",
            delta_color="inverse" if vibrating else "off",
            delta_arrow="off",
            icon=":material/vibration:",
            border=True,
            height="stretch",
        )
        loc_val = f"{lat:.4f}, {lon:.4f}" if (lat is not None and lon is not None) else "Belum ada"
        loc_prefix = "Fallback: " if is_loc_fallback else ""
        st.metric(
            "Lokasi",
            loc_val,
            delta=f"{loc_prefix}{loc_src}",
            delta_color="off",
            delta_arrow="off",
            icon=":material/location_on:",
            border=True,
            height="stretch",
        )

    col_chart, col_cam = st.columns([1.45, 1.0], gap="medium")

    with col_chart:
        with st.container(border=True):
            st.subheader("Riwayat jarak", icon=":material/show_chart:")
            if session_events:
                tail_events = session_events[-40:]
                df_chart = pd.DataFrame(
                    {
                        "Waktu": [str(e.get("timestamp", ""))[11:19] for e in tail_events],
                        "Jarak (cm)": [
                            round(float(e["distance_cm"]), 1) if e.get("distance_cm") is not None else None
                            for e in tail_events
                        ],
                        "Kelas": [str(e.get("cv_label", "unknown")) for e in tail_events],
                    }
                )
                st.echarts_chart(
                    {
                        "tooltip": {"trigger": "axis"},
                        "grid": {"left": 44, "right": 24, "top": 24, "bottom": 36},
                        "dataset": {"source": df_chart},
                        "xAxis": {"type": "category"},
                        "yAxis": {"type": "value", "name": "cm", "min": 0},
                        "dataZoom": [{"type": "inside"}],
                        "series": [
                            {
                                "type": "line",
                                "smooth": True,
                                "symbolSize": 7,
                                "encode": {
                                    "x": "Waktu",
                                    "y": "Jarak (cm)",
                                    "tooltip": ["Waktu", "Jarak (cm)", "Kelas"],
                                },
                                "areaStyle": {"opacity": 0.12},
                                "markLine": {
                                    "silent": True,
                                    "symbol": "none",
                                    "data": [
                                        {"yAxis": 180, "name": "Waspada 180 cm"},
                                        {"yAxis": 80, "name": "Dekat 80 cm"},
                                    ],
                                },
                            }
                        ],
                    },
                    height=300,
                    key="live_distance_echarts",
                    alt="Grafik jarak sensor terhadap waktu dengan batas 180 cm dan 80 cm",
                )
            else:
                st.caption("Belum ada riwayat jarak pada sesi ini.")

    with col_cam:
        with st.container(border=True):
            st.subheader("Kamera & kelas", icon=":material/center_focus_strong:")
            frame_path = latest.get("frame_path")
            if frame_path and Path(str(frame_path)).exists():
                st.image(
                    str(frame_path),
                    caption=f"Waktu {str(latest.get('timestamp', ''))[11:19]}",
                    width="stretch",
                    alt="Tangkapan kamera terbaru dari sabuk",
                )
            else:
                st.caption("Frame kamera belum tersedia untuk event ini.")

            probs = latest.get("cv_probs") or {}
            if probs:
                prob_df = pd.DataFrame(
                    [
                        {"Kelas": k.capitalize(), "Skor": round(float(v) * 100.0, 1)}
                        for k, v in probs.items()
                    ]
                )
                st.dataframe(
                    prob_df,
                    hide_index=True,
                    column_config={
                        "Skor": st.column_config.ProgressColumn(
                            "Probabilitas",
                            format="%.0f%%",
                            min_value=0,
                            max_value=100,
                        )
                    },
                    alt="Tabel probabilitas klasifikasi kamera",
                )


def _build_route_deck(
    points: list[dict[str, Any]],
    center_lat: float,
    center_lon: float,
) -> pdk.Deck:
    layers: list[pdk.Layer] = []
    if len(points) >= 2:
        path_data = [{"path": [[p["lon"], p["lat"]] for p in points]}]
        layers.append(
            pdk.Layer(
                "PathLayer",
                data=path_data,
                get_path="path",
                get_color=[29, 78, 216, 210],
                width_min_pixels=4,
            )
        )
    layers.append(
        pdk.Layer(
            "ScatterplotLayer",
            data=points,
            get_position="[lon, lat]",
            get_fill_color="fill_color",
            get_radius="radius",
            radius_min_pixels=6,
            radius_max_pixels=14,
            pickable=True,
        )
    )
    return pdk.Deck(
        layers=layers,
        initial_view_state=pdk.ViewState(
            latitude=center_lat,
            longitude=center_lon,
            zoom=16.5,
            pitch=0,
        ),
        map_style=None,
        tooltip={"text": "{label}\nJarak: {dist} cm"},
    )


def _render_timeline_tab(
    storage: BeltStorage,
    sessions: list[dict[str, Any]],
    selected_session_id: str | None,
    device_id: str,
) -> None:
    if not sessions or not selected_session_id:
        st.caption("Belum ada sesi perjalanan tersimpan.")
        return

    only_obs = st.toggle("Hanya tampilkan obstacle", value=False, key="filter_only_obs")
    events = storage.get_session_events(selected_session_id, only_obstacles=only_obs)
    if not events:
        st.caption("Tidak ada event untuk filter ini.")
        return

    geo_events = [e for e in events if e.get("lat") is not None and e.get("lon") is not None]

    col_map, col_detail = st.columns([1.25, 1.0], gap="medium")
    with col_map:
        with st.container(border=True):
            st.subheader("Peta perjalanan", icon=":material/map:")
            if geo_events:
                pts = []
                for idx, ev in enumerate(geo_events, start=1):
                    lbl = str(ev.get("cv_label", "unknown"))
                    color = (
                        [220, 38, 38, 230]
                        if lbl == "obstacle"
                        else ([37, 99, 235, 220] if lbl in {"tangan", "tongkat"} else [22, 163, 74, 220])
                    )
                    pts.append(
                        {
                            "lat": float(ev["lat"]),
                            "lon": float(ev["lon"]),
                            "fill_color": color,
                            "radius": 10 if lbl == "obstacle" else 7,
                            "label": f"#{idx} {lbl.upper()}",
                            "dist": ev.get("distance_cm") or "-",
                        }
                    )
                deck = _build_route_deck(pts, pts[-1]["lat"], pts[-1]["lon"])
                st.pydeck_chart(
                    deck,
                    height=350,
                    key="timeline_route_map",
                    alt="Peta rute perjalanan dan titik deteksi sabuk",
                )
            else:
                fb_lat, fb_lon, fb_src, _ = _resolve_location(events[-1], events, storage, device_id)
                if fb_lat is not None and fb_lon is not None:
                    st.badge(f"Fallback: {fb_src}", icon=":material/my_location:", color="orange")
                    pts = [
                        {
                            "lat": fb_lat,
                            "lon": fb_lon,
                            "fill_color": [217, 119, 6, 230],
                            "radius": 10,
                            "label": fb_src,
                            "dist": events[-1].get("distance_cm") or "-",
                        }
                    ]
                    deck = _build_route_deck(pts, fb_lat, fb_lon)
                    st.pydeck_chart(
                        deck,
                        height=330,
                        key="timeline_fallback_map",
                        alt="Peta lokasi terakhir yang diketahui",
                    )
                else:
                    st.caption("Belum ada koordinat GPS tersimpan.")

    with col_detail:
        with st.container(border=True):
            st.subheader("Detail titik", icon=":material/pin_drop:")
            options = {
                f"{i:02d}. {str(ev.get('timestamp', ''))[11:19]} - {str(ev.get('cv_label', '')).capitalize()} ({ev.get('distance_cm')} cm)": ev
                for i, ev in enumerate(events, start=1)
            }
            selected_label = st.selectbox(
                "Pilih waktu kejadian",
                list(options.keys()),
                index=len(options) - 1,
                key="timeline_point_select",
            )
            chosen = options[selected_label]

            f_path = chosen.get("frame_path")
            if f_path and Path(str(f_path)).exists():
                st.image(
                    str(f_path),
                    width="stretch",
                    alt="Foto kamera pada titik perjalanan terpilih",
                )

            c_lat, c_lon, c_src, is_fb = _resolve_location(chosen, events, storage, device_id)
            loc_str = f"{c_lat:.5f}, {c_lon:.5f} ({c_src})" if c_lat is not None else "Belum ada"
            if is_fb and c_lat is not None:
                loc_str = f"{c_lat:.5f}, {c_lon:.5f} (Fallback: {c_src})"

            st.table(
                {
                    ":material/straighten: Jarak": f"**{chosen.get('distance_cm')} cm**",
                    ":material/photo_camera: Kamera": (
                        f"`{chosen.get('cv_label')}` ({float(chosen.get('cv_confidence') or 0) * 100:.0f}%)"
                    ),
                    ":material/vibration: Getar": "Aktif" if chosen.get("vibrating") else "Mati",
                    ":material/location_on: Lokasi": loc_str,
                },
                border="horizontal",
                alt="Ringkasan telemetri titik terpilih",
            )

    with st.container(border=True):
        st.subheader("Log sesi (50 terbaru)", icon=":material/table_chart:")
        table_rows = [
            {
                "Waktu": str(e.get("timestamp", ""))[11:19],
                "Jarak": e.get("distance_cm"),
                "Kelas": [str(e.get("cv_label", "unknown")).capitalize()],
                "Akurasi": round(float(e.get("cv_confidence") or 0.0) * 100.0, 0),
                "Getar": bool(e.get("vibrating")),
                "Sumber GPS": str(e.get("location_source", "-")),
            }
            for e in reversed(events[-50:])
        ]
        st.dataframe(
            pd.DataFrame(table_rows),
            hide_index=True,
            column_config={
                "Jarak": st.column_config.NumberColumn("Jarak", format="%.1f cm"),
                "Kelas": st.column_config.MultiselectColumn(
                    "Kamera",
                    options=["Obstacle", "Clear", "Tangan", "Tongkat", "Unknown"],
                    color="auto",
                ),
                "Akurasi": st.column_config.ProgressColumn(
                    "Akurasi",
                    format="%.0f%%",
                    min_value=0,
                    max_value=100,
                ),
                "Getar": st.column_config.CheckboxColumn("Getar"),
            },
            alt="Tabel log kejadian sesi aktif",
        )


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
        device_id=settings.device_id,
    )
    _, active_gemini_model, gemini_ready = _resolve_gemini_runtime(settings)
    assistant = _build_assistant(settings)

    n50 = int(context.get("last_50_count") or 0)
    stats50 = context.get("last_50_stats") or {}

    with st.container(horizontal=True, vertical_alignment="center", horizontal_alignment="distribute"):
        with st.container(horizontal=True, vertical_alignment="center"):
            if gemini_ready:
                st.badge(
                    f"Gemini aktif ({active_gemini_model})",
                    icon=":material/auto_awesome:",
                    color="green",
                )
            else:
                st.badge(
                    "Gemini belum dikonfigurasi (mode lokal)",
                    icon=":material/key_off:",
                    color="orange",
                )
            st.caption(f"Konteks otomatis: {n50} data terakhir")

        with st.container(horizontal=True, vertical_alignment="center"):
            with st.popover("Pengaturan Gemini", icon=":material/tune:"):
                st.text_input(
                    "Gemini API key",
                    type="password",
                    placeholder="AIza...",
                    help="Disimpan hanya untuk sesi ini. Dapat juga diatur di .env atau .streamlit/secrets.toml.",
                    key="gemini_api_key_input",
                )
                st.caption(f"Model terkunci: `{GEMINI_MODEL_NAME}`")
                if st.button(
                    "Reset koneksi Gemini",
                    icon=":material/restart_alt:",
                    width="stretch",
                    key="btn_reset_gemini_cb",
                ):
                    st.session_state["llm_circuit_breaker"] = CircuitBreaker(
                        failure_threshold=2, recovery_seconds=60
                    )
                    st.toast("Circuit breaker Gemini direset", icon=":material/check_circle:")
            if st.session_state.get("llm_messages"):
                if st.button("Hapus chat", icon=":material/delete_sweep:", key="btn_clear_chat"):
                    st.session_state["llm_messages"] = []
                    st.rerun()

    if not gemini_ready:
        st.info(
            "Masukkan `GEMINI_API_KEY` melalui tombol **Pengaturan Gemini** di atas atau isi di berkas `.env` agar chatbot menjawab menggunakan Google Gemini.",
            title="Integrasi Gemini siap diaktifkan",
            icon=":material/auto_awesome:",
        )

    with st.grid(4, gap="small"):
        st.metric(
            "Konteks data",
            f"{n50}/50",
            icon=":material/database:",
            border=True,
            height="stretch",
        )
        st.metric(
            "Obstacle",
            str(stats50.get("obstacle_count", 0)),
            icon=":material/warning:",
            border=True,
            height="stretch",
        )
        st.metric(
            "Getar aktif",
            str(stats50.get("vibrating_count", 0)),
            icon=":material/vibration:",
            border=True,
            height="stretch",
        )
        min_d = stats50.get("min_distance_cm")
        st.metric(
            "Jarak terdekat",
            f"{min_d} cm" if min_d is not None else "-",
            delta=str(stats50.get("distance_trend", "stabil")),
            delta_color="off",
            delta_arrow="off",
            icon=":material/trending_down:",
            border=True,
            height="stretch",
        )

    tail_rows = context.get("timeline_tail") or []
    with st.container(horizontal=True, vertical_alignment="center", horizontal_alignment="distribute"):
        attach_img = st.toggle(
            "Sertakan foto obstacle terakhir",
            value=settings.llm_include_image,
            key="llm_attach_img",
        )
        if tail_rows:
            csv_bytes = pd.DataFrame(tail_rows).to_csv(index=False).encode("utf-8")
            st.download_button(
                "Unduh CSV (50 data)",
                data=csv_bytes,
                file_name="smartbelt_last_50_events.csv",
                mime="text/csv",
                icon=":material/download:",
            )

    ctx_expander = st.expander(
        "Pratinjau konteks data sebelum dikirim ke Gemini",
        icon=":material/data_object:",
        on_change="rerun",
    )
    with ctx_expander:
        if ctx_expander.open:
            preview_payload = serialize_context_for_llm(
                context,
                chat_history=st.session_state.get("llm_messages", [])[-6:],
            )
            img_candidate = context.get("latest_obstacle_frame_path") or context.get("latest_frame_path")
            img_status = "Ya (foto obstacle/terakhir tersedia)" if (attach_img and img_candidate) else "Tidak"
            st.caption(
                f"Data ini otomatis disisipkan sebagai konteks JSON ke Gemini sebelum menjawab. Lampiran foto: {img_status}."
            )
            st.json(preview_payload, expanded=1)

    if "llm_messages" not in st.session_state:
        st.session_state["llm_messages"] = []

    for msg in st.session_state["llm_messages"]:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])
            if msg.get("warning"):
                st.caption(f"Catatan fallback: {msg['warning']}")
            if msg.get("meta"):
                st.caption(msg["meta"])

    prompt = st.chat_input(
        "Tanya kondisi sabuk atau ringkasan 50 data terakhir...",
        submit_mode="disable",
        key="cs_chat_input",
    )

    if not st.session_state["llm_messages"]:
        suggestions_slot = st.empty()
        picked = suggestions_slot.pills(
            "Pertanyaan cepat",
            list(CHAT_SUGGESTIONS.keys()),
            label_visibility="collapsed",
            key="cs_quick_pills",
        )
        if picked:
            prompt = CHAT_SUGGESTIONS[picked]
        if prompt:
            suggestions_slot.empty()

    if prompt:
        prior_history = list(st.session_state["llm_messages"][-6:])
        st.session_state["llm_messages"].append({"role": "user", "content": prompt})
        with st.chat_message("user"):
            st.markdown(prompt)

        status_label_running = (
            f":shimmer[Mengirim konteks {n50} data ke Gemini ({active_gemini_model})...]"
            if gemini_ready
            else f":shimmer[Menyusun ringkasan dari {n50} data terakhir...]"
        )
        with st.chat_message("assistant"):
            with st.status(status_label_running, type="compact") as status:
                res = assistant.answer_question(
                    question=prompt,
                    context=context,
                    attach_obstacle_image=attach_img,
                    chat_history=prior_history,
                )
                status.update(label=f"Selesai ({res.provider_used})", state="complete")
            st.markdown(res.answer)
            warn_txt = res.error_note if (res.fallback_triggered and res.error_note) else None
            if warn_txt:
                st.caption(f"Catatan fallback: {warn_txt}")
            photo_tag = "Foto: Ya" if res.used_image else "Foto: Tidak"
            provider_label = (
                f"gemini ({active_gemini_model})" if res.provider_used == "gemini" else res.provider_used
            )
            meta_txt = f"Sumber: {provider_label} | {n50} data | {photo_tag}"
            st.caption(meta_txt)

        st.session_state["llm_messages"].append(
            {
                "role": "assistant",
                "content": res.answer,
                "meta": meta_txt,
                "warning": warn_txt,
            }
        )


def _render_eval_tab(settings: Settings) -> None:
    metrics_path = settings.risk_model_path.parent / "metrics.json"
    cm_path = settings.risk_model_path.parent / "confusion_matrix.png"
    metrics = _load_model_metrics(str(metrics_path))

    if metrics:
        with st.grid(4, gap="small"):
            st.metric(
                "Accuracy",
                f"{metrics['accuracy'] * 100:.1f}%",
                delta=str(metrics["selected_model"]),
                delta_color="off",
                delta_arrow="off",
                border=True,
                height="stretch",
            )
            st.metric(
                "Precision",
                f"{metrics['precision_macro'] * 100:.1f}%",
                delta="Macro",
                delta_color="off",
                delta_arrow="off",
                border=True,
                height="stretch",
            )
            st.metric(
                "Recall",
                f"{metrics['recall_macro'] * 100:.1f}%",
                delta="Macro",
                delta_color="off",
                delta_arrow="off",
                border=True,
                height="stretch",
            )
            st.metric(
                "F1-score",
                f"{metrics['f1_macro'] * 100:.1f}%",
                delta=f"{metrics['dataset_rows']} sampel",
                delta_color="off",
                delta_arrow="off",
                border=True,
                height="stretch",
            )

        col_tbl, col_cm = st.columns([1.15, 1.0], gap="medium")
        with col_tbl:
            with st.container(border=True):
                st.subheader("Perbandingan algoritma", icon=":material/leaderboard:")
                st.dataframe(
                    pd.DataFrame(metrics.get("model_comparison", [])),
                    hide_index=True,
                    alt="Tabel perbandingan metrik kandidat model",
                )
        with col_cm:
            if cm_path.exists():
                with st.container(border=True):
                    st.subheader("Confusion matrix", icon=":material/grid_on:")
                    st.image(
                        str(cm_path),
                        width="stretch",
                        alt="Confusion matrix model klasifikasi risiko terpilih",
                    )
    else:
        st.info(
            "Jalankan `python -m ml.src.train_risk_model` setelah mengumpulkan data.",
            title="Model risiko belum dilatih",
            icon=":material/model_training:",
        )


def main() -> None:
    st.set_page_config(
        page_title="Smart Belt monitor",
        page_icon=":material/sensors:",
        layout="wide",
        initial_sidebar_state="expanded",
    )

    settings = load_settings()
    storage = BeltStorage(db_path=settings.sqlite_db_path, frames_dir=settings.frames_dir)
    predictor = _get_risk_predictor(str(settings.risk_model_path))
    simulator = WalkingSimulator(storage=storage, predictor=predictor, device_id=settings.device_id)

    with st.sidebar:
        st.subheader("Smart Belt", icon=":material/sensors:")
        mode = st.segmented_control(
            "Sumber data",
            ["Live", "Simulasi"],
            default="Live",
            required=True,
            width="stretch",
            key="data_source_mode",
        )
        is_live_mode = mode == "Live"

        dev_status = storage.get_device_status(settings.device_id)
        raw_status = str(dev_status.get("status", "offline")).upper() if dev_status else "OFFLINE"
        status_label = "MENUNGGU" if (is_live_mode and raw_status == "SIMULATED") else raw_status

        b_text, b_icon, b_color = _status_badge_spec(status_label)
        with st.container(horizontal=True, vertical_alignment="center"):
            st.badge(b_text, icon=b_icon, color=b_color)
            if is_live_mode:
                st.badge("3 dtk", icon=":material/sync:", color="blue")
        st.caption(f"Broker: `{settings.emqx_host}`")

        if not is_live_mode:
            if st.button(
                "Buat demo 16 titik",
                type="primary",
                icon=":material/play_arrow:",
                width="stretch",
                key="btn_sim_full",
            ):
                st.session_state["active_session_id"] = simulator.run_full_demo_session()
                st.rerun()

            sim_c1, sim_c2 = st.columns(2)
            if sim_c1.button("Dekat <80", width="stretch", key="btn_sim_close"):
                ev = simulator.inject_single_event("obstacle_close", st.session_state.get("active_session_id"))
                st.session_state["active_session_id"] = ev["session_id"]
                st.rerun()
            if sim_c2.button("Sedang 124", width="stretch", key="btn_sim_mid"):
                ev = simulator.inject_single_event("obstacle_mid", st.session_state.get("active_session_id"))
                st.session_state["active_session_id"] = ev["session_id"]
                st.rerun()

            sim_c3, sim_c4 = st.columns(2)
            if sim_c3.button("Tangan", width="stretch", key="btn_sim_hand"):
                ev = simulator.inject_single_event("tangan", st.session_state.get("active_session_id"))
                st.session_state["active_session_id"] = ev["session_id"]
                st.rerun()
            if sim_c4.button("Aman", width="stretch", key="btn_sim_clear"):
                ev = simulator.inject_single_event("clear", st.session_state.get("active_session_id"))
                st.session_state["active_session_id"] = ev["session_id"]
                st.rerun()

        sessions = storage.list_sessions(include_simulated=not is_live_mode)
        selected_session_id: str | None = None
        if sessions:
            sess_map = {
                f"{s['session_id'][-15:]} ({s['total_events']} data)": s["session_id"]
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
            chosen_label = st.selectbox(
                "Sesi aktif",
                list(sess_map.keys()),
                index=default_idx,
                key="session_select",
            )
            selected_session_id = sess_map[chosen_label]
            st.session_state["active_session_id"] = selected_session_id
        else:
            st.session_state.pop("active_session_id", None)

        with st.container(horizontal=True):
            if st.button("Segarkan", icon=":material/refresh:", width="stretch", key="btn_refresh"):
                st.rerun()
            with st.popover("GPS HP", icon=":material/my_location:", width="stretch"):
                with st.form("gps_fallback_form", border=False):
                    in_lat = st.number_input("Latitude", value=-6.89148, format="%.5f")
                    in_lon = st.number_input("Longitude", value=107.61066, format="%.5f")
                    if st.form_submit_button("Simpan GPS", type="primary", width="stretch"):
                        storage.update_phone_gps(
                            settings.device_id,
                            lat=float(in_lat),
                            lon=float(in_lon),
                            accuracy_m=8.0,
                        )
                        st.toast("Lokasi fallback tersimpan", icon=":material/check_circle:")

    tab_live, tab_timeline, tab_llm, tab_eval = st.tabs(
        [
            ":material/sensors: Live",
            ":material/map: Peta & log",
            ":material/smart_toy: Asisten AI",
            ":material/analytics: Model AI",
        ],
        on_change="rerun",
        key="main_nav_tabs",
    )

    with tab_live:
        if tab_live.open:
            @st.fragment(run_every=3)
            def _live_monitor_fragment() -> None:
                fresh_dev = storage.get_device_status(settings.device_id)
                f_raw = str(fresh_dev.get("status", "offline")).upper() if fresh_dev else "OFFLINE"
                f_status = "MENUNGGU" if (is_live_mode and f_raw == "SIMULATED") else f_raw

                live_sessions = storage.list_sessions(include_simulated=not is_live_mode)
                live_sid = selected_session_id
                if is_live_mode and live_sessions and live_sid is None:
                    live_sid = live_sessions[0]["session_id"]

                latest_ev = storage.get_latest_event(session_id=live_sid) if live_sid else None
                sess_ev = storage.get_session_events(live_sid) if live_sid else []
                latest_ts = str(latest_ev.get("timestamp", "")) if latest_ev else None

                _render_header_row(f_status, is_live_mode, latest_ts)
                _render_live_tab(latest_ev, sess_ev, storage, settings.device_id)

            _live_monitor_fragment()

    with tab_timeline:
        if tab_timeline.open:
            _render_header_row(status_label, is_live_mode)
            _render_timeline_tab(storage, sessions, selected_session_id, settings.device_id)

    with tab_llm:
        if tab_llm.open:
            _render_header_row(status_label, is_live_mode)
            _render_llm_tab(storage, settings, selected_session_id)

    with tab_eval:
        if tab_eval.open:
            _render_header_row(status_label, is_live_mode)
            _render_eval_tab(settings)


if __name__ == "__main__":
    main()
