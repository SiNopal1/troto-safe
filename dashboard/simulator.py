"""
Simulation Mode Generator (Tanpa Hardware / EMQX)
=================================================
Menghasilkan sesi rute perjalanan realistis 16 titik dan injeksi kejadian individual
dengan frame QVGA berlabel jelas '[SIMULATION FRAME]' agar demo dan pengujian dashboard
dapat berjalan tanpa menyentuh atau memalsukan dataset training nyata di data/raw/.
"""

from __future__ import annotations

import io
from datetime import datetime, timedelta, timezone
from typing import Any

from PIL import Image, ImageDraw

from iot_bridge.storage import BeltStorage
from ml.src.risk_predictor import RiskPredictor

# Rute demo realistis (koridor trotoar area Jalan Ganesha Bandung)
DEMO_ROUTE_WAYPOINTS: list[dict[str, Any]] = [
    {"name": "Titik 1 - Mulai Berjalan", "lat": -6.89310, "lon": 107.61020, "scenario": "clear", "trigger": "periodic_3s", "dt": 3},
    {"name": "Titik 2 - Trotoar Terbuka", "lat": -6.89296, "lon": 107.61028, "scenario": "clear", "trigger": "periodic_3s", "dt": 3},
    {"name": "Titik 3 - Pengguna Mengangkat Tangan", "lat": -6.89282, "lon": 107.61036, "scenario": "tangan", "trigger": "object_event", "dt": 1},
    {"name": "Titik 4 - Melanjutkan Jalan", "lat": -6.89268, "lon": 107.61045, "scenario": "clear", "trigger": "periodic_3s", "dt": 3},
    {"name": "Titik 5 - Ranting Pohon (135 cm)", "lat": -6.89254, "lon": 107.61052, "scenario": "obstacle_mid", "trigger": "object_event", "dt": 1},
    {"name": "Titik 6 - Menghindar ke Samping", "lat": -6.89240, "lon": 107.61061, "scenario": "clear", "trigger": "periodic_3s", "dt": 3},
    {"name": "Titik 7 - Tongkat Terangkat di Depan", "lat": -6.89225, "lon": 107.61070, "scenario": "tongkat", "trigger": "object_event", "dt": 1},
    {"name": "Titik 8 - Trotoar Aman", "lat": -6.89210, "lon": 107.61078, "scenario": "clear", "trigger": "periodic_3s", "dt": 3},
    {"name": "Titik 9 - Papan Nama Rendah (62 cm)", "lat": -6.89195, "lon": 107.61086, "scenario": "obstacle_close", "trigger": "object_event", "dt": 1},
    {"name": "Titik 10 - Melangkah Mundur Aman", "lat": -6.89182, "lon": 107.61094, "scenario": "clear", "trigger": "periodic_3s", "dt": 3},
    {"name": "Titik 11 - Gerbang Terbuka", "lat": -6.89169, "lon": 107.61102, "scenario": "clear", "trigger": "periodic_3s", "dt": 3},
    {"name": "Titik 12 - Kanopi Warung (115 cm)", "lat": -6.89155, "lon": 107.61110, "scenario": "obstacle_mid", "trigger": "object_event", "dt": 1},
    {"name": "Titik 13 - Mengelap Keringat (Tangan)", "lat": -6.89142, "lon": 107.61118, "scenario": "tangan", "trigger": "object_event", "dt": 1},
    {"name": "Titik 14 - Koridor Bersih", "lat": -6.89130, "lon": 107.61125, "scenario": "clear", "trigger": "periodic_3s", "dt": 3},
    {"name": "Titik 15 - Pipa Gantung Rendah (54 cm)", "lat": -6.89118, "lon": 107.61133, "scenario": "obstacle_close", "trigger": "object_event", "dt": 1},
    {"name": "Titik 16 - Tiba di Tujuan", "lat": -6.89105, "lon": 107.61142, "scenario": "clear", "trigger": "periodic_3s", "dt": 3},
]

SCENARIO_PRESETS: dict[str, dict[str, Any]] = {
    "obstacle_close": {
        "distance_cm": 62.0,
        "approach_speed_cm_s": 34.5,
        "cv_label": "obstacle",
        "cv_confidence": 0.94,
        "cv_probs": {"obstacle": 0.94, "tangan": 0.02, "tongkat": 0.02, "clear": 0.02},
        "vibrating": True,
        "pwm_duty": 242,
        "haptic_pattern": "fast_pulse",
        "trigger_type": "object_event",
    },
    "obstacle_mid": {
        "distance_cm": 124.0,
        "approach_speed_cm_s": 18.0,
        "cv_label": "obstacle",
        "cv_confidence": 0.88,
        "cv_probs": {"obstacle": 0.88, "tangan": 0.04, "tongkat": 0.03, "clear": 0.05},
        "vibrating": True,
        "pwm_duty": 140,
        "haptic_pattern": "medium_pulse",
        "trigger_type": "object_event",
    },
    "tangan": {
        "distance_cm": 52.0,
        "approach_speed_cm_s": 12.0,
        "cv_label": "tangan",
        "cv_confidence": 0.91,
        "cv_probs": {"obstacle": 0.04, "tangan": 0.91, "tongkat": 0.03, "clear": 0.02},
        "vibrating": False,
        "pwm_duty": 0,
        "haptic_pattern": "off",
        "trigger_type": "object_event",
    },
    "tongkat": {
        "distance_cm": 78.0,
        "approach_speed_cm_s": 8.5,
        "cv_label": "tongkat",
        "cv_confidence": 0.90,
        "cv_probs": {"obstacle": 0.03, "tangan": 0.03, "tongkat": 0.90, "clear": 0.04},
        "vibrating": False,
        "pwm_duty": 0,
        "haptic_pattern": "off",
        "trigger_type": "object_event",
    },
    "clear": {
        "distance_cm": 245.0,
        "approach_speed_cm_s": 0.0,
        "cv_label": "clear",
        "cv_confidence": 0.96,
        "cv_probs": {"obstacle": 0.01, "tangan": 0.01, "tongkat": 0.02, "clear": 0.96},
        "vibrating": False,
        "pwm_duty": 0,
        "haptic_pattern": "off",
        "trigger_type": "periodic_3s",
    },
}


def render_simulation_frame_jpeg(
    label: str,
    distance_cm: float,
    confidence: float,
    vibrating: bool,
    pattern: str,
    waypoint_name: str,
    trigger_type: str,
) -> bytes:
    """Menggambar frame QVGA 320x240 bertanda [SIMULATION FRAME] sebagai JPEG bytes."""
    img = Image.new("RGB", (320, 240), color=(241, 245, 249))
    draw = ImageDraw.Draw(img)

    # Latar perspektif sederhana koridor
    draw.rectangle([0, 32, 320, 198], fill=(226, 232, 240))
    draw.polygon([(40, 198), (110, 115), (210, 115), (280, 198)], fill=(203, 213, 225))

    # Warna aksen sesuai kelas CV
    if label == "obstacle":
        accent = (220, 38, 38)
        # Gambar kotak / ranting menggantung di zona dada ke atas
        draw.rectangle([72, 54, 248, 126], fill=(254, 202, 202), outline=accent, width=3)
        draw.line([(40, 65), (90, 82)], fill=(120, 53, 15), width=6)
        draw.text((104, 84), "OBSTACLE DADA-KEPALA", fill=(153, 27, 27))
    elif label == "tangan":
        accent = (29, 78, 216)
        # Siluet telapak & jari tangan
        draw.rounded_rectangle([125, 92, 195, 165], radius=14, fill=(191, 219, 254), outline=accent, width=3)
        for fx in (132, 148, 164, 180):
            draw.rounded_rectangle([fx, 56, fx + 10, 98], radius=4, fill=(191, 219, 254), outline=accent, width=2)
        draw.text((116, 170), "TANGAN PENGGUNA", fill=(30, 64, 175))
    elif label == "tongkat":
        accent = (13, 148, 136)
        # Siluet tongkat tunanetra diagonal
        draw.line([(95, 188), (225, 58)], fill=(255, 255, 255), width=9)
        draw.line([(95, 188), (225, 58)], fill=accent, width=2)
        draw.line([(115, 168), (145, 138)], fill=(220, 38, 38), width=9)
        draw.text((108, 172), "TONGKAT TUNANETRA", fill=(15, 118, 110))
    else:
        accent = (21, 128, 61)
        draw.text((98, 92), "JALUR AMAN / CLEAR", fill=(22, 101, 52))

    # Banner atas: penanda eksplisit frame simulasi
    draw.rectangle([0, 0, 320, 32], fill=(15, 39, 68))
    draw.text((8, 9), f"[SIMULATION FRAME] | {trigger_type.upper()}", fill=(255, 255, 255))

    # Banner bawah: telemetri & status haptic
    bar_color = (185, 28, 28) if vibrating else (15, 39, 68)
    draw.rectangle([0, 198, 320, 240], fill=bar_color)
    haptic_txt = f"GETAR: {pattern.upper()}" if vibrating else "GETAR: OFF (AMAN)"
    draw.text((8, 203), f"CV: {label.upper()} ({confidence * 100:.0f}%) | Jarak: {distance_cm:.0f} cm", fill=(255, 255, 255))
    draw.text((8, 221), f"{haptic_txt} | {waypoint_name[:28]}", fill=(226, 232, 240))

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=82)
    return buf.getvalue()


class WalkingSimulator:
    """Simulator perjalanan & skenario sensor untuk pengujian tanpa hardware fisik."""

    def __init__(
        self,
        storage: BeltStorage,
        predictor: RiskPredictor,
        device_id: str = "belt-sim-01",
    ) -> None:
        self.storage = storage
        self.predictor = predictor
        self.device_id = device_id

    def _record_point(
        self,
        session_id: str,
        event_id: str,
        timestamp_iso: str,
        scenario: str,
        lat: float,
        lon: float,
        waypoint_name: str,
        trigger_override: str | None = None,
    ) -> dict[str, Any]:
        preset = SCENARIO_PRESETS[scenario]
        trigger_type = trigger_override or str(preset["trigger_type"])
        dist = float(preset["distance_cm"])
        speed = float(preset["approach_speed_cm_s"])
        probs = dict(preset["cv_probs"])

        risk_res = self.predictor.predict(
            {
                "distance_cm": dist,
                "approach_speed_cm_s": speed,
                "prob_obstacle": float(probs["obstacle"]),
                "prob_tangan": float(probs["tangan"]),
                "prob_tongkat": float(probs["tongkat"]),
                "prob_clear": float(probs["clear"]),
            }
        )

        jpeg_bytes = render_simulation_frame_jpeg(
            label=str(preset["cv_label"]),
            distance_cm=dist,
            confidence=float(preset["cv_confidence"]),
            vibrating=bool(preset["vibrating"]),
            pattern=str(preset["haptic_pattern"]),
            waypoint_name=waypoint_name,
            trigger_type=trigger_type,
        )
        self.storage.upsert_frame(
            event_id=event_id,
            device_id=self.device_id,
            jpeg_bytes=jpeg_bytes,
            session_id=session_id,
            is_simulated=True,
        )

        saved = self.storage.upsert_telemetry(
            {
                "event_id": event_id,
                "session_id": session_id,
                "timestamp": timestamp_iso,
                "device_id": self.device_id,
                "trigger_type": trigger_type,
                "distance_cm": dist,
                "approach_speed_cm_s": speed,
                "lat": lat,
                "lon": lon,
                "location_source": "simulation",
                "gps_fix": True,
                "cv_label": preset["cv_label"],
                "cv_confidence": preset["cv_confidence"],
                "cv_probs": probs,
                "risk_label": risk_res["risk_label"],
                "risk_confidence": risk_res["risk_confidence"],
                "risk_source": risk_res["risk_source"],
                "vibrating": preset["vibrating"],
                "pwm_duty": preset["pwm_duty"],
                "haptic_pattern": preset["haptic_pattern"],
                "waypoint_name": waypoint_name,
                "is_simulated": True,
            }
        )
        self.storage.update_device_status(
            self.device_id,
            "simulated",
            {"mode": "simulation", "last_event": event_id},
        )
        return saved

    def run_full_demo_session(self) -> str:
        """Membuat sesi perjalanan simulasi lengkap 16 titik untuk Tab Timeline Keluarga."""
        now_dt = datetime.now(timezone.utc)
        session_id = self.storage.create_session(
            device_id=self.device_id,
            session_id=f"sim-route-{now_dt.strftime('%Y%m%d-%H%M%S')}",
            notes="Sesi Simulasi Rute Jalan Kaki 16 Titik",
            is_simulated=True,
        )

        total_seconds = sum(int(wp["dt"]) for wp in DEMO_ROUTE_WAYPOINTS)
        cursor_dt = now_dt - timedelta(seconds=total_seconds)

        for idx, wp in enumerate(DEMO_ROUTE_WAYPOINTS, start=1):
            cursor_dt += timedelta(seconds=int(wp["dt"]))
            ev_id = f"sim-{now_dt.strftime('%H%M%S')}-{idx:03d}"
            self._record_point(
                session_id=session_id,
                event_id=ev_id,
                timestamp_iso=cursor_dt.isoformat(),
                scenario=str(wp["scenario"]),
                lat=float(wp["lat"]),
                lon=float(wp["lon"]),
                waypoint_name=str(wp["name"]),
                trigger_override=str(wp["trigger"]),
            )
        return session_id

    def inject_single_event(self, scenario: str, session_id: str | None = None) -> dict[str, Any]:
        """Menyuntikkan 1 kejadian simulasi instan untuk demo perubahan Live Monitor."""
        if scenario not in SCENARIO_PRESETS:
            raise ValueError(f"Skenario tidak dikenal: {scenario}")

        now_dt = datetime.now(timezone.utc)
        target_session = session_id or self.storage.get_or_create_active_session(
            self.device_id, is_simulated=True
        )
        existing = self.storage.get_session_events(target_session)
        step = len(existing) + 1
        lat = -6.89200 + (step * 0.00012)
        lon = 107.61050 + (step * 0.00009)

        ev_id = f"sim-live-{now_dt.strftime('%Y%m%d%H%M%S')}-{step:03d}"
        return self._record_point(
            session_id=target_session,
            event_id=ev_id,
            timestamp_iso=now_dt.isoformat(),
            scenario=scenario,
            lat=lat,
            lon=lon,
            waypoint_name=f"Simulasi #{step} ({scenario})",
        )
