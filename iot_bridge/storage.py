"""
Lapisan Penyimpanan SQLite WAL & Manajemen Frame JPEG
=====================================================
Menyimpan sesi perjalanan keluarga, event telemetri, status perangkat (LWT),
cache GPS fallback indoor, dan berkas gambar JPEG secara out-of-order safe via event_id.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from iot_bridge.config import sanitize_identifier


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class BeltStorage:
    """Penyimpanan lokal berbasis SQLite WAL + folder frame JPEG untuk Smart Belt."""

    def __init__(
        self,
        db_path: str | Path = "data/runtime/telemetry.db",
        frames_dir: str | Path = "data/runtime/frames",
    ) -> None:
        self.db_path = Path(db_path)
        self.frames_dir = Path(frames_dir)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.frames_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        return conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS journey_sessions (
                    session_id TEXT PRIMARY KEY,
                    device_id TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    ended_at TEXT,
                    notes TEXT DEFAULT '',
                    is_simulated INTEGER DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS telemetry_events (
                    event_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    device_id TEXT NOT NULL,
                    trigger_type TEXT DEFAULT 'periodic_3s',
                    distance_cm REAL,
                    approach_speed_cm_s REAL DEFAULT 0.0,
                    lat REAL,
                    lon REAL,
                    location_source TEXT DEFAULT 'no_fix',
                    gps_fix INTEGER DEFAULT 0,
                    cv_label TEXT DEFAULT 'unknown',
                    cv_confidence REAL DEFAULT 0.0,
                    cv_probs_json TEXT DEFAULT '{}',
                    risk_label TEXT DEFAULT 'untrained',
                    risk_confidence REAL DEFAULT 0.0,
                    risk_source TEXT DEFAULT 'model_not_trained',
                    vibrating INTEGER DEFAULT 0,
                    pwm_duty INTEGER DEFAULT 0,
                    haptic_pattern TEXT DEFAULT 'off',
                    frame_path TEXT,
                    waypoint_name TEXT DEFAULT '',
                    is_simulated INTEGER DEFAULT 0
                );

                CREATE INDEX IF NOT EXISTS idx_events_session_time
                    ON telemetry_events(session_id, timestamp);
                CREATE INDEX IF NOT EXISTS idx_events_time
                    ON telemetry_events(timestamp DESC);

                CREATE TABLE IF NOT EXISTS device_status (
                    device_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    details_json TEXT DEFAULT '{}'
                );

                CREATE TABLE IF NOT EXISTS phone_gps_cache (
                    device_id TEXT PRIMARY KEY,
                    lat REAL NOT NULL,
                    lon REAL NOT NULL,
                    accuracy_m REAL,
                    updated_at TEXT NOT NULL
                );
                """
            )

    def create_session(
        self,
        device_id: str,
        session_id: str | None = None,
        notes: str = "",
        is_simulated: bool = False,
    ) -> str:
        """Membuat sesi perjalanan baru untuk tampilan timeline keluarga."""
        safe_dev = sanitize_identifier(device_id, "device_id")
        now_dt = datetime.now(timezone.utc)
        sid = session_id or f"{safe_dev}-{now_dt.strftime('%Y%m%d-%H%M%S')}"
        sid = sanitize_identifier(sid, "session_id")
        now_iso = now_dt.isoformat()

        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO journey_sessions
                    (session_id, device_id, started_at, ended_at, notes, is_simulated)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (sid, safe_dev, now_iso, now_iso, notes, int(is_simulated)),
            )
        return sid

    def get_or_create_active_session(
        self,
        device_id: str,
        is_simulated: bool = False,
        max_idle_minutes: int = 45,
    ) -> str:
        """Mengembalikan sesi terbaru jika masih aktif, atau membuat sesi baru."""
        safe_dev = sanitize_identifier(device_id, "device_id")
        with self._lock, self._connect() as conn:
            row = conn.execute(
                """
                SELECT session_id, ended_at, started_at
                FROM journey_sessions
                WHERE device_id = ? AND is_simulated = ?
                ORDER BY started_at DESC
                LIMIT 1
                """,
                (safe_dev, int(is_simulated)),
            ).fetchone()

        if row is not None:
            ref_time_str = row["ended_at"] or row["started_at"]
            try:
                ref_dt = datetime.fromisoformat(ref_time_str)
                if ref_dt.tzinfo is None:
                    ref_dt = ref_dt.replace(tzinfo=timezone.utc)
                if datetime.now(timezone.utc) - ref_dt <= timedelta(minutes=max_idle_minutes):
                    return str(row["session_id"])
            except ValueError:
                pass

        return self.create_session(safe_dev, is_simulated=is_simulated)

    def upsert_telemetry(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Menyimpan atau memperbarui telemetri berdasarkan event_id tanpa menghapus frame_path yang sudah ada."""
        device_id = sanitize_identifier(str(payload.get("device_id", "belt-01")), "device_id")
        event_id = sanitize_identifier(str(payload.get("event_id", "")), "event_id")
        is_sim = bool(payload.get("is_simulated", False))
        session_id = payload.get("session_id")
        if session_id:
            session_id = self.create_session(device_id, session_id=str(session_id), is_simulated=is_sim)
        else:
            session_id = self.get_or_create_active_session(device_id, is_simulated=is_sim)

        timestamp = str(payload.get("timestamp") or utc_now_iso())
        probs_raw = payload.get("cv_probs") or {}
        probs_json = probs_raw if isinstance(probs_raw, str) else json.dumps(probs_raw, ensure_ascii=False)

        frame_path = payload.get("frame_path")
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO telemetry_events (
                    event_id, session_id, timestamp, device_id, trigger_type,
                    distance_cm, approach_speed_cm_s, lat, lon, location_source, gps_fix,
                    cv_label, cv_confidence, cv_probs_json,
                    risk_label, risk_confidence, risk_source,
                    vibrating, pwm_duty, haptic_pattern,
                    frame_path, waypoint_name, is_simulated
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(event_id) DO UPDATE SET
                    session_id = excluded.session_id,
                    timestamp = excluded.timestamp,
                    device_id = excluded.device_id,
                    trigger_type = excluded.trigger_type,
                    distance_cm = excluded.distance_cm,
                    approach_speed_cm_s = excluded.approach_speed_cm_s,
                    lat = excluded.lat,
                    lon = excluded.lon,
                    location_source = excluded.location_source,
                    gps_fix = excluded.gps_fix,
                    cv_label = excluded.cv_label,
                    cv_confidence = excluded.cv_confidence,
                    cv_probs_json = excluded.cv_probs_json,
                    risk_label = excluded.risk_label,
                    risk_confidence = excluded.risk_confidence,
                    risk_source = excluded.risk_source,
                    vibrating = excluded.vibrating,
                    pwm_duty = excluded.pwm_duty,
                    haptic_pattern = excluded.haptic_pattern,
                    frame_path = COALESCE(telemetry_events.frame_path, excluded.frame_path),
                    waypoint_name = CASE
                        WHEN excluded.waypoint_name != '' THEN excluded.waypoint_name
                        ELSE telemetry_events.waypoint_name
                    END,
                    is_simulated = excluded.is_simulated
                """,
                (
                    event_id,
                    session_id,
                    timestamp,
                    device_id,
                    str(payload.get("trigger_type", "periodic_3s")),
                    payload.get("distance_cm"),
                    float(payload.get("approach_speed_cm_s", 0.0) or 0.0),
                    payload.get("lat"),
                    payload.get("lon"),
                    str(payload.get("location_source", "no_fix")),
                    int(bool(payload.get("gps_fix", False))),
                    str(payload.get("cv_label", "unknown")),
                    float(payload.get("cv_confidence", 0.0) or 0.0),
                    probs_json,
                    str(payload.get("risk_label", "untrained")),
                    float(payload.get("risk_confidence", 0.0) or 0.0),
                    str(payload.get("risk_source", "model_not_trained")),
                    int(bool(payload.get("vibrating", False))),
                    int(payload.get("pwm_duty", 0) or 0),
                    str(payload.get("haptic_pattern", "off")),
                    str(frame_path) if frame_path else None,
                    str(payload.get("waypoint_name", "")),
                    int(is_sim),
                ),
            )
            conn.execute(
                "UPDATE journey_sessions SET ended_at = ? WHERE session_id = ?",
                (timestamp, session_id),
            )
            saved = conn.execute(
                "SELECT * FROM telemetry_events WHERE event_id = ?",
                (event_id,),
            ).fetchone()
        return dict(saved) if saved else {}

    def upsert_frame(
        self,
        event_id: str,
        device_id: str,
        jpeg_bytes: bytes,
        session_id: str | None = None,
        is_simulated: bool = False,
        cv_label: str | None = None,
        cv_confidence: float | None = None,
        trigger_type: str | None = None,
    ) -> str:
        """Menyimpan biner JPEG ke disk dan mengaitkannya ke event_id (aman meski tiba lebih dulu)."""
        safe_ev = sanitize_identifier(event_id, "event_id")
        safe_dev = sanitize_identifier(device_id, "device_id")

        with self._lock, self._connect() as conn:
            existing = conn.execute(
                "SELECT session_id FROM telemetry_events WHERE event_id = ?",
                (safe_ev,),
            ).fetchone()

        if existing is not None:
            resolved_session = str(existing["session_id"])
        elif session_id:
            resolved_session = self.create_session(safe_dev, session_id=session_id, is_simulated=is_simulated)
        else:
            resolved_session = self.get_or_create_active_session(safe_dev, is_simulated=is_simulated)

        session_dir = self.frames_dir / resolved_session
        session_dir.mkdir(parents=True, exist_ok=True)
        frame_file = session_dir / f"{safe_ev}.jpg"
        frame_file.write_bytes(jpeg_bytes)
        frame_path_str = str(frame_file)

        now_iso = utc_now_iso()
        resolved_label = str(cv_label) if cv_label else "unknown"
        resolved_conf = float(cv_confidence) if cv_confidence is not None else 0.0
        resolved_trigger = str(trigger_type) if trigger_type else "periodic_3s"
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO telemetry_events (
                    event_id, session_id, timestamp, device_id, trigger_type,
                    cv_label, cv_confidence, frame_path, is_simulated
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(event_id) DO UPDATE SET
                    frame_path = excluded.frame_path
                """,
                (
                    safe_ev,
                    resolved_session,
                    now_iso,
                    safe_dev,
                    resolved_trigger,
                    resolved_label,
                    resolved_conf,
                    frame_path_str,
                    int(is_simulated),
                ),
            )
            conn.execute(
                "UPDATE journey_sessions SET ended_at = ? WHERE session_id = ?",
                (now_iso, resolved_session),
            )
        return frame_path_str

    def update_phone_gps(
        self,
        device_id: str,
        lat: float,
        lon: float,
        accuracy_m: float | None = None,
    ) -> None:
        """Memperbarui cache koordinat GPS dari smartphone pendamping untuk fallback indoor."""
        safe_dev = sanitize_identifier(device_id, "device_id")
        now_iso = utc_now_iso()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO phone_gps_cache (device_id, lat, lon, accuracy_m, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(device_id) DO UPDATE SET
                    lat = excluded.lat,
                    lon = excluded.lon,
                    accuracy_m = excluded.accuracy_m,
                    updated_at = excluded.updated_at
                """,
                (safe_dev, float(lat), float(lon), accuracy_m, now_iso),
            )

    def get_fresh_phone_gps(
        self,
        device_id: str,
        max_age_sec: int = 600,
    ) -> dict[str, Any] | None:
        """Mengambil koordinat GPS HP jika masih segar dalam batas waktu max_age_sec."""
        safe_dev = sanitize_identifier(device_id, "device_id")
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM phone_gps_cache WHERE device_id = ?",
                (safe_dev,),
            ).fetchone()
        if row is None:
            return None
        try:
            updated_dt = datetime.fromisoformat(str(row["updated_at"]))
            if updated_dt.tzinfo is None:
                updated_dt = updated_dt.replace(tzinfo=timezone.utc)
            if (datetime.now(timezone.utc) - updated_dt).total_seconds() <= max_age_sec:
                return dict(row)
        except ValueError:
            return None
        return None

    def update_device_status(
        self,
        device_id: str,
        status: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        safe_dev = sanitize_identifier(device_id, "device_id")
        now_iso = utc_now_iso()
        details_json = json.dumps(details or {}, ensure_ascii=False)
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO device_status (device_id, status, updated_at, details_json)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(device_id) DO UPDATE SET
                    status = excluded.status,
                    updated_at = excluded.updated_at,
                    details_json = excluded.details_json
                """,
                (safe_dev, str(status), now_iso, details_json),
            )

    def get_device_status(self, device_id: str | None = None) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            if device_id:
                row = conn.execute(
                    "SELECT * FROM device_status WHERE device_id = ?",
                    (device_id,),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM device_status ORDER BY updated_at DESC LIMIT 1"
                ).fetchone()
        return dict(row) if row else None

    def list_sessions(self, include_simulated: bool = True) -> list[dict[str, Any]]:
        """Daftar sesi perjalanan keluarga beserta jumlah total event dan obstacle."""
        where_clause = "" if include_simulated else "WHERE s.is_simulated = 0"
        query = f"""
            SELECT
                s.session_id,
                s.device_id,
                s.started_at,
                s.ended_at,
                s.notes,
                s.is_simulated,
                COUNT(e.event_id) AS total_events,
                SUM(CASE WHEN e.cv_label = 'obstacle' THEN 1 ELSE 0 END) AS obstacle_events,
                SUM(CASE WHEN e.vibrating = 1 THEN 1 ELSE 0 END) AS vibrating_events
            FROM journey_sessions s
            LEFT JOIN telemetry_events e ON s.session_id = e.session_id
            {where_clause}
            GROUP BY s.session_id
            ORDER BY s.started_at DESC
        """
        with self._lock, self._connect() as conn:
            rows = conn.execute(query).fetchall()
        return [dict(r) for r in rows]

    def get_session_events(
        self,
        session_id: str,
        only_obstacles: bool = False,
        limit: int = 500,
    ) -> list[dict[str, Any]]:
        """Mengambil urutan kronologis titik perjalanan dalam satu sesi untuk peta & timeline."""
        extra = "AND (cv_label = 'obstacle' OR vibrating = 1)" if only_obstacles else ""
        query = f"""
            SELECT * FROM telemetry_events
            WHERE session_id = ? {extra}
            ORDER BY timestamp ASC
            LIMIT ?
        """
        with self._lock, self._connect() as conn:
            rows = conn.execute(query, (session_id, limit)).fetchall()
        return [self._hydrate_row(dict(r)) for r in rows]

    def get_latest_event(
        self,
        device_id: str | None = None,
        session_id: str | None = None,
    ) -> dict[str, Any] | None:
        clauses: list[str] = []
        params: list[Any] = []
        if device_id:
            clauses.append("device_id = ?")
            params.append(device_id)
        if session_id:
            clauses.append("session_id = ?")
            params.append(session_id)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._lock, self._connect() as conn:
            row = conn.execute(
                f"SELECT * FROM telemetry_events {where_sql} ORDER BY timestamp DESC, rowid DESC LIMIT 1",
                tuple(params),
            ).fetchone()
        return self._hydrate_row(dict(row)) if row else None

    def get_recent_events(
        self,
        limit: int = 50,
        session_id: str | None = None,
        device_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Mengambil hingga `limit` rekaman terbaru secara kronologis (terlama -> terbaru)."""
        clauses: list[str] = []
        params: list[Any] = []
        if session_id:
            clauses.append("session_id = ?")
            params.append(session_id)
        if device_id:
            clauses.append("device_id = ?")
            params.append(device_id)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(max(1, int(limit)))
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM telemetry_events {where_sql} ORDER BY timestamp DESC, rowid DESC LIMIT ?",
                tuple(params),
            ).fetchall()
        return [self._hydrate_row(dict(r)) for r in reversed(rows)]

    def get_latest_obstacle_with_frame(
        self,
        session_id: str | None = None,
    ) -> dict[str, Any] | None:
        clauses = ["cv_label = 'obstacle'", "frame_path IS NOT NULL"]
        params: list[Any] = []
        if session_id:
            clauses.append("session_id = ?")
            params.append(session_id)
        where_sql = " AND ".join(clauses)
        with self._lock, self._connect() as conn:
            row = conn.execute(
                f"SELECT * FROM telemetry_events WHERE {where_sql} ORDER BY timestamp DESC LIMIT 1",
                tuple(params),
            ).fetchone()
        if not row:
            return None
        hydrated = self._hydrate_row(dict(row))
        if hydrated.get("frame_path") and Path(str(hydrated["frame_path"])).exists():
            return hydrated
        return None

    def get_recent_summary(
        self,
        session_id: str | None = None,
        minutes: int = 15,
    ) -> dict[str, Any]:
        """Menghasilkan ringkasan statistik nyata untuk Grounded Context LLM dan dashboard."""
        cutoff = (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()
        clauses = ["timestamp >= ?"]
        params: list[Any] = [cutoff]
        if session_id:
            clauses = ["session_id = ?"]
            params = [session_id]
        where_sql = " AND ".join(clauses)

        with self._lock, self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM telemetry_events WHERE {where_sql} ORDER BY timestamp DESC",
                tuple(params),
            ).fetchall()

        events = [self._hydrate_row(dict(r)) for r in rows]
        if not events:
            return {
                "event_count": 0,
                "obstacle_count": 0,
                "vibrating_count": 0,
                "min_distance_cm": None,
                "avg_distance_cm": None,
                "label_counts": {},
            }

        distances = [float(e["distance_cm"]) for e in events if e.get("distance_cm") is not None]
        label_counts: dict[str, int] = {}
        for ev in events:
            lbl = str(ev.get("cv_label", "unknown"))
            label_counts[lbl] = label_counts.get(lbl, 0) + 1

        return {
            "event_count": len(events),
            "obstacle_count": sum(1 for e in events if e.get("cv_label") == "obstacle"),
            "vibrating_count": sum(1 for e in events if e.get("vibrating")),
            "min_distance_cm": round(min(distances), 1) if distances else None,
            "avg_distance_cm": round(sum(distances) / len(distances), 1) if distances else None,
            "label_counts": label_counts,
        }

    @staticmethod
    def _hydrate_row(row: dict[str, Any]) -> dict[str, Any]:
        raw_probs = row.get("cv_probs_json") or "{}"
        try:
            row["cv_probs"] = json.loads(raw_probs) if isinstance(raw_probs, str) else raw_probs
        except json.JSONDecodeError:
            row["cv_probs"] = {}
        row["vibrating"] = bool(row.get("vibrating", 0))
        row["gps_fix"] = bool(row.get("gps_fix", 0))
        row["is_simulated"] = bool(row.get("is_simulated", 0))
        return row
