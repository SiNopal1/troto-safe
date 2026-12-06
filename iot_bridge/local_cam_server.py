"""
Server HTTP Penerima & Penarik Kamera Lokal (Localhost) - Smart Assistance Belt
===============================================================================
Mendukung streaming MJPEG berkecepatan penuh (multipart/x-mixed-replace) dari
ESP32-CAM ke browser laptop (http://localhost:8000):
1. Mode Push: ESP32-CAM mengirim POST /upload ke laptop (HTTP keep-alive).
2. Mode Pull: Server laptop menarik stream MJPEG (:81/stream) atau /capture
   dengan koneksi persisten tanpa jeda buatan.
"""

from __future__ import annotations

import argparse
import collections
import http.client
import ipaddress
import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from iot_bridge.config import load_settings, sanitize_identifier
from iot_bridge.storage import BeltStorage, utc_now_iso

MAX_JPEG_BYTES = 2 * 1024 * 1024
DISCOVERY_REQ_MAGIC = b"SMARTBELT_DISCOVER_V1"
DISCOVERY_RES_PREFIX = "SMARTBELT_SERVER_V1:"

VIEWER_HTML = """<!DOCTYPE html>
<html lang="id">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Localhost Camera Feed - Smart Assistance Belt</title>
  <style>
    * { box-sizing: border-box; }
    body {
      margin: 0;
      padding: 24px 16px;
      font-family: "Segoe UI", system-ui, -apple-system, sans-serif;
      background: #F4F7FA;
      color: #0F2744;
    }
    .container {
      max-width: 840px;
      margin: 0 auto;
    }
    .header {
      background: #FFFFFF;
      border: 1px solid #CBD5E1;
      border-left: 6px solid #0D9488;
      border-radius: 10px;
      padding: 16px 20px;
      margin-bottom: 14px;
    }
    .header h1 {
      margin: 0 0 6px 0;
      font-size: 1.25rem;
    }
    .header p {
      margin: 0;
      color: #475569;
      font-size: 0.92rem;
    }
    .panel {
      background: #FFFFFF;
      border: 1px solid #CBD5E1;
      border-radius: 10px;
      padding: 14px 16px;
      margin-bottom: 14px;
    }
    .panel-title {
      font-size: 0.86rem;
      font-weight: 700;
      color: #0F2744;
      margin-bottom: 8px;
    }
    .controls {
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      align-items: center;
    }
    .controls input[type="text"] {
      flex: 1 1 260px;
      padding: 8px 10px;
      border: 1px solid #94A3B8;
      border-radius: 6px;
      font-size: 0.9rem;
    }
    .btn {
      padding: 8px 14px;
      border-radius: 6px;
      border: none;
      font-weight: 600;
      font-size: 0.88rem;
      cursor: pointer;
    }
    .btn-primary {
      background: #0D9488;
      color: #FFFFFF;
    }
    .btn-secondary {
      background: #E2E8F0;
      color: #0F2744;
    }
    .chk-label {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      font-size: 0.86rem;
      color: #334155;
      margin-top: 8px;
      cursor: pointer;
    }
    .status-note {
      margin-top: 8px;
      font-size: 0.84rem;
      color: #334155;
    }
    .status-err {
      color: #B91C1C;
      font-weight: 600;
    }
    .status-ok {
      color: #0F766E;
      font-weight: 600;
    }
    .stage {
      background: #FFFFFF;
      border: 1px solid #CBD5E1;
      border-radius: 10px;
      padding: 16px;
      margin-bottom: 16px;
      text-align: center;
    }
    .frame-box {
      position: relative;
      width: 100%;
      max-width: 640px;
      margin: 0 auto;
      background: #0F172A;
      border-radius: 8px;
      overflow: hidden;
      min-height: 260px;
      display: flex;
      align-items: center;
      justify-content: center;
    }
    .frame-box img {
      width: 100%;
      height: auto;
      display: block;
    }
    .empty-msg {
      color: #CBD5E1;
      padding: 24px;
      font-size: 0.95rem;
    }
    .grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
      gap: 10px;
    }
    .card {
      background: #FFFFFF;
      border: 1px solid #CBD5E1;
      border-radius: 8px;
      padding: 12px 14px;
    }
    .card-label {
      font-size: 0.74rem;
      font-weight: 700;
      color: #475569;
      text-transform: uppercase;
      letter-spacing: 0.03em;
    }
    .card-val {
      margin-top: 4px;
      font-size: 1.05rem;
      font-weight: 700;
      color: #0F2744;
      word-break: break-word;
    }
  </style>
</head>
<body>
  <div class="container">
    <div class="header">
      <h1>Kamera ESP32-CAM di Localhost (MJPEG Stream)</h1>
      <p>Streaming real-time berkecepatan tinggi langsung ke browser tanpa jeda polling.</p>
      <p id="lanHint" style="margin-top:6px; font-weight:600; color:#0D9488; font-size:0.88rem;"></p>
    </div>

    <div class="panel">
      <div class="panel-title">Koneksi Tarik Langsung ke ESP32-CAM (Opsional, disarankan untuk FPS maksimal via :81/stream):</div>
      <div class="controls">
        <input id="camUrlInput" type="text" placeholder="Masukkan wifi_ip ESP32-CAM (contoh: 192.168.137.144)" />
        <button class="btn btn-primary" onclick="applyPullConfig(true)">Hubungkan IP Kamera</button>
        <button class="btn btn-secondary" onclick="applyPullConfig(false)">Hentikan Tarik</button>
      </div>
      <label class="chk-label">
        <input id="saveAllChk" type="checkbox" onchange="toggleSaveAll()" />
        Simpan semua frame JPEG ke folder data/runtime/frames/captures/ (untuk koleksi foto)
      </label>
      <div id="pullStatus" class="status-note">Mode aktif: Menunggu stream Push (POST /upload) atau isi IP kamera di atas.</div>
    </div>

    <div class="stage">
      <div class="frame-box">
        <img id="camImg" src="/stream.mjpg" alt="ESP32-CAM Live Stream" style="display:none;" />
        <div id="emptyMsg" class="empty-msg">Menunggu frame pertama dari ESP32-CAM...</div>
      </div>
    </div>

    <div class="grid">
      <div class="card"><div class="card-label">Live FPS</div><div class="card-val" id="mFps">0.0 fps</div></div>
      <div class="card"><div class="card-label">Total Frame</div><div class="card-val" id="mTotal">0</div></div>
      <div class="card"><div class="card-label">Mode / Trigger</div><div class="card-val" id="mTrigger">-</div></div>
      <div class="card"><div class="card-label">Status Label</div><div class="card-val" id="mLabel">-</div></div>
      <div class="card"><div class="card-label">Ukuran JPEG</div><div class="card-val" id="mBytes">-</div></div>
      <div class="card"><div class="card-label">Event ID</div><div class="card-val" id="mEvent">-</div></div>
      <div class="card"><div class="card-label">Tersimpan Disk</div><div class="card-val" id="mSaved">0</div></div>
      <div class="card"><div class="card-label">Terakhir Update</div><div class="card-val" id="mTime">-</div></div>
    </div>
  </div>

  <script>
    const camImg = document.getElementById('camImg');
    const emptyMsg = document.getElementById('emptyMsg');
    const camUrlInput = document.getElementById('camUrlInput');
    const saveAllChk = document.getElementById('saveAllChk');
    const pullStatus = document.getElementById('pullStatus');
    let inputHydrated = false;

    camImg.onload = () => {
      camImg.style.display = 'block';
      emptyMsg.style.display = 'none';
    };

    camImg.onerror = () => {
      setTimeout(() => {
        camImg.src = '/stream.mjpg?t=' + Date.now();
      }, 1000);
    };

    async function applyPullConfig(enabled) {
      const camUrl = camUrlInput.value.trim();
      const res = await fetch('/pull-config', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          cam_url: camUrl,
          enabled: enabled,
          save_all_frames: saveAllChk.checked
        })
      });
      const data = await res.json();
      if (!res.ok) {
        pullStatus.className = 'status-note status-err';
        pullStatus.textContent = 'Gagal mengatur koneksi: ' + (data.error || 'input tidak valid');
      }
    }

    async function toggleSaveAll() {
      await fetch('/pull-config', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ save_all_frames: saveAllChk.checked })
      });
    }

    async function pollStatus() {
      try {
        const res = await fetch('/status.json', { cache: 'no-store' });
        if (res.ok) {
          const data = await res.json();
          const m = data.latest || {};
          document.getElementById('mFps').textContent =
            typeof data.fps === 'number' ? data.fps.toFixed(1) + ' fps' : '0.0 fps';
          document.getElementById('mTotal').textContent = String(data.frames_received || 0);
          document.getElementById('mSaved').textContent = String(data.saved_captures_count || 0);
          saveAllChk.checked = Boolean(data.save_all_frames);

          if (Array.isArray(data.lan_endpoints) && data.lan_endpoints.length > 0) {
            document.getElementById('lanHint').textContent =
              'WiFi Laptop Saat Ini (Endpoint Push): ' + data.lan_endpoints.join(' | ');
          }

          if (data.pull && data.pull.capture_url && !inputHydrated) {
            camUrlInput.value = data.pull.capture_url;
            inputHydrated = true;
          }

          if (data.pull && data.pull.enabled) {
            if (data.pull.last_error) {
              pullStatus.className = 'status-note status-err';
              pullStatus.textContent =
                'Gagal menghubungi ' + data.pull.capture_url + ' (' + data.pull.last_error + ').';
            } else {
              pullStatus.className = 'status-note status-ok';
              pullStatus.textContent = 'Terhubung! Menarik stream dari ' + data.pull.capture_url;
            }
          } else if (data.has_frame) {
            pullStatus.className = 'status-note status-ok';
            pullStatus.textContent = 'Menerima frame dari ESP32-CAM (' + (m.trigger || 'push') + ').';
          }

          if (data.has_frame) {
            document.getElementById('mEvent').textContent = m.event_id || '-';
            document.getElementById('mLabel').textContent = m.label || '-';
            document.getElementById('mTrigger').textContent = m.trigger || '-';
            document.getElementById('mBytes').textContent =
              typeof m.bytes === 'number' ? m.bytes + ' B' : '-';
            document.getElementById('mTime').textContent = m.updated_at || '-';
            if (camImg.style.display === 'none') {
              camImg.style.display = 'block';
              emptyMsg.style.display = 'none';
            }
          }
        }
      } catch (err) {
        // Abaikan error sementara saat polling
      } finally {
        setTimeout(pollStatus, 800);
      }
    }

    pollStatus();
  </script>
</body>
</html>
"""


def _safe_id_or_fallback(raw: str | None, field_name: str, fallback: str) -> str:
    candidate = (raw or "").strip()
    if not candidate:
        return fallback
    try:
        return sanitize_identifier(candidate, field_name)
    except ValueError:
        cleaned = "".join(ch if (ch.isalnum() or ch in "_-") else "_" for ch in candidate)[:64]
        return cleaned or fallback


def _safe_float(raw: str | None, default: float = 0.0) -> float:
    if not raw:
        return default
    try:
        return float(raw)
    except (TypeError, ValueError):
        return default


def normalize_cam_capture_url(raw: str | None) -> str:
    """Menormalisasi input IP atau URL ESP32-CAM menjadi http://<host>[:port]/capture."""
    cleaned = (raw or "").strip()
    if not cleaned:
        raise ValueError("Alamat IP atau URL kamera kosong.")
    if "://" not in cleaned:
        cleaned = f"http://{cleaned}"

    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"URL kamera tidak valid: '{raw}'")

    path = parsed.path.rstrip("/")
    if not path:
        path = "/capture"
    return f"{parsed.scheme}://{parsed.netloc}{path}"


class LocalCamState:
    """State thread-safe untuk frame kamera terbaru, MJPEG condition, dan BeltStorage."""

    def __init__(
        self,
        storage: BeltStorage,
        http_port: int = 8000,
        save_all_frames: bool = False,
    ) -> None:
        self.storage = storage
        self.http_port = http_port
        self._lock = threading.Lock()
        self._frame_cond = threading.Condition(self._lock)
        self._frame_seq: int = 0
        self._frame_timestamps: collections.deque[float] = collections.deque(maxlen=45)
        self.latest_jpeg: bytes | None = None
        self.latest_meta: dict[str, Any] = {}
        self.frames_received: int = 0
        self.saved_captures_count: int = 0
        self.save_all_frames: bool = save_all_frames
        self.last_push_monotonic: float = 0.0
        self._last_disk_sync_monotonic: float = 0.0
        self.puller: EspCamPuller | None = None

    def set_save_all_frames(self, enabled: bool) -> None:
        with self._lock:
            self.save_all_frames = bool(enabled)

    def _compute_fps_locked(self, now_mono: float) -> float:
        while self._frame_timestamps and (now_mono - self._frame_timestamps[0]) > 2.5:
            self._frame_timestamps.popleft()
        n = len(self._frame_timestamps)
        if n < 2:
            return 0.0
        span = self._frame_timestamps[-1] - self._frame_timestamps[0]
        if span <= 0.001:
            return 0.0
        return round((n - 1) / span, 1)

    def ingest_frame(
        self,
        jpeg_bytes: bytes,
        device_id: str | None = None,
        event_id: str | None = None,
        label: str | None = None,
        conf: float | str | None = 0.0,
        trigger: str | None = "uart_scan",
    ) -> dict[str, Any]:
        if not jpeg_bytes:
            raise ValueError("Payload JPEG kosong.")
        if len(jpeg_bytes) > MAX_JPEG_BYTES:
            raise ValueError(f"Ukuran payload melebihi batas {MAX_JPEG_BYTES} byte.")
        if len(jpeg_bytes) < 2 or jpeg_bytes[:2] != b"\xff\xd8":
            raise ValueError("Payload bukan berkas JPEG yang valid (header SOI FF D8 tidak ditemukan).")

        safe_device = _safe_id_or_fallback(device_id, "device_id", "belt-01")
        default_ev = f"cam_{int(time.time() * 1000)}"
        safe_event = _safe_id_or_fallback(event_id, "event_id", default_ev)
        safe_label = (label or "raw_capture").strip()[:64] or "raw_capture"
        safe_trigger = (trigger or "uart_scan").strip()[:64] or "uart_scan"
        safe_conf = _safe_float(str(conf) if conf is not None else "0.0", default=0.0)
        now_iso = utc_now_iso()
        now_mono = time.monotonic()

        with self._lock:
            do_save_capture = self.save_all_frames
            is_priority_event = safe_trigger not in {"live_push", "http_pull", "mjpeg_pull"} or safe_label == "obstacle"
            need_disk_sync = is_priority_event or ((now_mono - self._last_disk_sync_monotonic) >= 1.0)
            if need_disk_sync:
                self._last_disk_sync_monotonic = now_mono

        latest_preview_file = self.storage.frames_dir / "latest_localhost.jpg"
        if need_disk_sync:
            latest_preview_file.parent.mkdir(parents=True, exist_ok=True)
            latest_preview_file.write_bytes(jpeg_bytes)
            self.storage.update_device_status(
                safe_device,
                "online",
                {
                    "source": "local_cam_server",
                    "event_id": safe_event,
                    "label": safe_label,
                    "conf": round(safe_conf, 3),
                    "trigger": safe_trigger,
                },
            )

        persisted_path: str | None = None
        if is_priority_event:
            persisted_path = self.storage.upsert_frame(
                event_id=safe_event,
                device_id=safe_device,
                jpeg_bytes=jpeg_bytes,
                cv_label=safe_label,
                cv_confidence=safe_conf,
                trigger_type=safe_trigger,
            )

        capture_copy_path: str | None = None
        if do_save_capture:
            captures_dir = self.storage.frames_dir / "captures"
            captures_dir.mkdir(parents=True, exist_ok=True)
            out_file = captures_dir / f"{safe_event}.jpg"
            out_file.write_bytes(jpeg_bytes)
            capture_copy_path = str(out_file)

        meta: dict[str, Any] = {
            "device_id": safe_device,
            "event_id": safe_event,
            "label": safe_label,
            "conf": round(safe_conf, 3),
            "trigger": safe_trigger,
            "bytes": len(jpeg_bytes),
            "updated_at": now_iso,
            "latest_preview_path": str(latest_preview_file),
            "persisted_frame_path": persisted_path,
            "capture_copy_path": capture_copy_path,
        }

        with self._frame_cond:
            if safe_trigger not in {"http_pull", "mjpeg_pull"}:
                self.last_push_monotonic = now_mono
            self.latest_jpeg = jpeg_bytes
            self.latest_meta = meta
            self.frames_received += 1
            self._frame_seq += 1
            self._frame_timestamps.append(now_mono)
            if capture_copy_path is not None:
                self.saved_captures_count += 1
            meta["frames_received"] = self.frames_received
            meta["fps"] = self._compute_fps_locked(now_mono)
            self._frame_cond.notify_all()

        return dict(meta)

    def get_latest_jpeg(self) -> bytes | None:
        with self._lock:
            return self.latest_jpeg

    def wait_next_frame(self, last_seq: int, timeout: float = 2.0) -> tuple[int, bytes | None]:
        with self._frame_cond:
            if self._frame_seq == last_seq:
                self._frame_cond.wait(timeout=timeout)
            return self._frame_seq, self.latest_jpeg

    def auto_register_cam_ip(self, client_ip: str) -> None:
        """Otomatis mengaktifkan puller ke :81/stream saat paket ESP32-CAM masuk dari LAN."""
        if self.puller is None:
            return
        try:
            ip_obj = ipaddress.ip_address(str(client_ip).strip())
        except ValueError:
            return
        if not isinstance(ip_obj, ipaddress.IPv4Address) or ip_obj.is_loopback or ip_obj.is_link_local:
            return
        info = self.puller.get_info()
        if not info.get("enabled"):
            self.puller.configure(cam_url=str(ip_obj), enabled=True)

    def get_status(self) -> dict[str, Any]:
        lan_ips = detect_local_ipv4_addresses()
        lan_endpoints = [f"http://{ip}:{self.http_port}/upload" for ip in lan_ips]
        pull_info = self.puller.get_info() if self.puller is not None else {
            "enabled": False,
            "capture_url": "",
            "last_error": "",
        }
        now_mono = time.monotonic()
        with self._lock:
            return {
                "frames_received": self.frames_received,
                "fps": self._compute_fps_locked(now_mono),
                "saved_captures_count": self.saved_captures_count,
                "save_all_frames": self.save_all_frames,
                "has_frame": self.latest_jpeg is not None,
                "lan_endpoints": lan_endpoints,
                "pull": pull_info,
                "latest": dict(self.latest_meta),
            }


class EspCamPuller:
    """Penarik gambar cepat dari ESP32-CAM (:81/stream MJPEG terlebih dahulu, fallback /capture)."""

    def __init__(self, state: LocalCamState, interval_sec: float = 0.0) -> None:
        self.state = state
        self.interval_sec = max(0.0, float(interval_sec))
        self._lock = threading.Lock()
        self._enabled = False
        self._capture_url = ""
        self._last_error = ""
        self._seq = 0
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()

    def configure(self, cam_url: str | None = None, enabled: bool | None = None) -> dict[str, Any]:
        normalized = self._capture_url
        if cam_url is not None and cam_url.strip():
            normalized = normalize_cam_capture_url(cam_url)
        elif enabled is True and not normalized:
            raise ValueError("Masukkan alamat IP ESP32-CAM terlebih dahulu (contoh: 192.168.137.144).")

        with self._lock:
            if normalized:
                self._capture_url = normalized
            if enabled is not None:
                self._enabled = bool(enabled)
            if not self._enabled:
                self._last_error = ""

        self.start()
        self._wake_event.set()
        return self.get_info()

    def get_info(self) -> dict[str, Any]:
        with self._lock:
            return {
                "enabled": self._enabled,
                "capture_url": self._capture_url,
                "last_error": self._last_error,
            }

    def _try_consume_mjpeg_stream(self, host: str, port: int = 81, path: str = "/stream") -> bool:
        """Menarik stream MJPEG persisten port 81 tanpa jeda koneksi per frame."""
        conn: http.client.HTTPConnection | None = None
        try:
            conn = http.client.HTTPConnection(host, port, timeout=2.5)
            conn.connect()
            if conn.sock is not None:
                try:
                    conn.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                except OSError:
                    pass
            conn.request("GET", path, headers={"Cache-Control": "no-cache"})
            resp = conn.getresponse()
            if resp.status != 200 or "multipart/x-mixed-replace" not in resp.getheader("Content-Type", ""):
                return False

            buf = bytearray()
            while not self._stop_event.is_set():
                with self._lock:
                    if not self._enabled:
                        return True
                chunk = resp.read(16384)
                if not chunk:
                    break
                buf.extend(chunk)
                if len(buf) > MAX_JPEG_BYTES:
                    buf.clear()
                    continue

                while True:
                    soi = buf.find(b"\xff\xd8")
                    if soi < 0:
                        if len(buf) > 4:
                            del buf[:-2]
                        break
                    if soi > 0:
                        del buf[:soi]
                    eoi = buf.find(b"\xff\xd9", 2)
                    if eoi < 0:
                        break
                    jpeg_bytes = bytes(buf[: eoi + 2])
                    del buf[: eoi + 2]
                    self._seq += 1
                    ev_id = f"mjpeg_{self._seq}_{int(time.time() * 1000)}"
                    self.state.ingest_frame(
                        jpeg_bytes=jpeg_bytes,
                        device_id="belt-01",
                        event_id=ev_id,
                        label="raw_capture",
                        conf=0.0,
                        trigger="mjpeg_pull",
                    )
                    with self._lock:
                        self._last_error = ""
            return True
        except Exception:  # noqa: BLE001
            return False
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:  # noqa: BLE001
                    pass

    def _run_loop(self) -> None:
        http_conn: http.client.HTTPConnection | None = None
        last_netloc = ""
        last_mjpeg_attempt_mono = 0.0

        while not self._stop_event.is_set():
            with self._lock:
                enabled = self._enabled
                url = self._capture_url

            if not enabled or not url:
                if http_conn is not None:
                    try:
                        http_conn.close()
                    except Exception:  # noqa: BLE001
                        pass
                    http_conn = None
                    last_netloc = ""
                last_mjpeg_attempt_mono = 0.0
                self._wake_event.wait(timeout=0.4)
                self._wake_event.clear()
                continue

            parsed = urlparse(url)
            host = parsed.hostname or ""
            port = parsed.port or 80
            path = parsed.path or "/capture"

            # Otomatis promosikan ke :81/stream begitu port 81 tersedia (coba ulang tiap 3 detik)
            now_mono = time.monotonic()
            if port == 80 and host and (last_mjpeg_attempt_mono == 0.0 or (now_mono - last_mjpeg_attempt_mono) >= 3.0):
                last_mjpeg_attempt_mono = now_mono
                if self._try_consume_mjpeg_stream(host, 81, "/stream"):
                    continue

            try:
                if http_conn is None or last_netloc != parsed.netloc:
                    if http_conn is not None:
                        http_conn.close()
                    http_conn = http.client.HTTPConnection(host, port, timeout=2.5)
                    last_netloc = parsed.netloc

                http_conn.request("GET", path, headers={"Connection": "keep-alive", "Cache-Control": "no-cache"})
                resp = http_conn.getresponse()
                jpeg_bytes = resp.read(MAX_JPEG_BYTES + 1)
                if resp.status != 200:
                    raise RuntimeError(f"HTTP {resp.status}")

                self._seq += 1
                ev_id = f"pull_{self._seq}_{int(time.time() * 1000)}"
                self.state.ingest_frame(
                    jpeg_bytes=jpeg_bytes,
                    device_id="belt-01",
                    event_id=ev_id,
                    label="raw_capture",
                    conf=0.0,
                    trigger="http_pull",
                )
                with self._lock:
                    self._last_error = ""
            except Exception as exc:  # noqa: BLE001
                if http_conn is not None:
                    try:
                        http_conn.close()
                    except Exception:  # noqa: BLE001
                        pass
                    http_conn = None
                with self._lock:
                    self._last_error = str(exc)[:140]
                self._wake_event.wait(timeout=0.35)
                self._wake_event.clear()
                continue

            if self.interval_sec > 0.0:
                self._wake_event.wait(timeout=self.interval_sec)
                self._wake_event.clear()

    def stop(self) -> None:
        self._stop_event.set()
        self._wake_event.set()
        if self._thread is not None:
            self._thread.join(timeout=1.5)
            self._thread = None


class LocalCamHTTPServer(ThreadingHTTPServer):
    """ThreadingHTTPServer yang otomatis menghentikan worker puller saat ditutup."""

    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        handler_cls: type[BaseHTTPRequestHandler],
        state: LocalCamState,
    ) -> None:
        super().__init__(server_address, handler_cls)
        self.cam_state = state

    def server_close(self) -> None:
        if self.cam_state.puller is not None:
            self.cam_state.puller.stop()
        super().server_close()


def _make_handler_class(state: LocalCamState) -> type[BaseHTTPRequestHandler]:
    class LocalCamHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def setup(self) -> None:
            super().setup()
            try:
                self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except OSError:
                pass

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _send_json(self, status_code: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status_code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_bytes(self, status_code: int, content_type: str, data: bytes) -> None:
            self.send_response(status_code)
            self.send_header("Content-Type", content_type)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _serve_mjpeg_stream(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()

            last_seq = -1
            while True:
                seq, jpeg = state.wait_next_frame(last_seq, timeout=2.0)
                if jpeg is None or seq == last_seq:
                    continue
                last_seq = seq
                part = (
                    b"--frame\r\n"
                    b"Content-Type: image/jpeg\r\n"
                    + f"Content-Length: {len(jpeg)}\r\n\r\n".encode("ascii")
                    + jpeg
                    + b"\r\n"
                )
                try:
                    self.wfile.write(part)
                    self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                    break

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path == "/":
                self._send_bytes(200, "text/html; charset=utf-8", VIEWER_HTML.encode("utf-8"))
                return
            if parsed.path == "/stream.mjpg":
                self._serve_mjpeg_stream()
                return
            if parsed.path == "/latest.jpg":
                jpeg = state.get_latest_jpeg()
                if jpeg is None:
                    self._send_bytes(404, "text/plain; charset=utf-8", b"No frame received yet")
                    return
                self._send_bytes(200, "image/jpeg", jpeg)
                return
            if parsed.path == "/status.json":
                self._send_json(200, state.get_status())
                return
            if parsed.path == "/health":
                status = state.get_status()
                self._send_json(
                    200,
                    {
                        "status": "ok",
                        "frames_received": status["frames_received"],
                        "fps": status["fps"],
                    },
                )
                return
            self._send_json(404, {"ok": False, "error": "Not found"})

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            raw_len = self.headers.get("Content-Length")
            if raw_len is None:
                self._send_json(400, {"ok": False, "error": "Missing Content-Length header"})
                return
            try:
                content_length = int(raw_len)
            except ValueError:
                self._send_json(400, {"ok": False, "error": "Invalid Content-Length header"})
                return

            if parsed.path == "/pull-config":
                if content_length <= 0 or content_length > 4096:
                    self._send_json(400, {"ok": False, "error": "Invalid JSON size"})
                    return
                raw_json = self.rfile.read(content_length)
                try:
                    cfg = json.loads(raw_json.decode("utf-8"))
                except json.JSONDecodeError:
                    self._send_json(400, {"ok": False, "error": "Invalid JSON body"})
                    return

                if "save_all_frames" in cfg:
                    state.set_save_all_frames(bool(cfg["save_all_frames"]))

                if ("cam_url" in cfg or "enabled" in cfg) and state.puller is not None:
                    try:
                        state.puller.configure(
                            cam_url=cfg.get("cam_url"),
                            enabled=cfg.get("enabled"),
                        )
                    except ValueError as exc:
                        self._send_json(400, {"ok": False, "error": str(exc)})
                        return

                self._send_json(200, {"ok": True, **state.get_status()})
                return

            if parsed.path != "/upload":
                self._send_json(404, {"ok": False, "error": "Not found"})
                return

            if content_length <= 0 or content_length > MAX_JPEG_BYTES:
                self._send_json(400, {"ok": False, "error": "Invalid payload size"})
                return

            body = self.rfile.read(content_length)
            if len(body) != content_length:
                self._send_json(400, {"ok": False, "error": "Incomplete JPEG payload"})
                return

            qs = parse_qs(parsed.query)
            device_id = (qs.get("device_id", [None])[0]) or self.headers.get("X-Device-Id")
            event_id = (qs.get("event_id", [None])[0]) or self.headers.get("X-Event-Id")
            label = (qs.get("label", [None])[0]) or self.headers.get("X-CV-Label")
            conf = (qs.get("conf", [None])[0]) or self.headers.get("X-CV-Conf")
            trigger = (qs.get("trigger", [None])[0]) or self.headers.get("X-Trigger")

            try:
                meta = state.ingest_frame(
                    jpeg_bytes=body,
                    device_id=device_id,
                    event_id=event_id,
                    label=label,
                    conf=conf,
                    trigger=trigger,
                )
            except ValueError as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})
                return

            state.auto_register_cam_ip(self.client_address[0])
            self._send_json(200, {"ok": True, **meta})

    return LocalCamHandler


def create_local_cam_server(
    host: str = "0.0.0.0",
    port: int = 8000,
    storage: BeltStorage | None = None,
    pull_interval_sec: float = 0.0,
) -> tuple[LocalCamHTTPServer, LocalCamState]:
    """Membuat instance server HTTP lokal beserta state dan puller-nya."""
    resolved_storage = storage
    if resolved_storage is None:
        settings = load_settings()
        resolved_storage = BeltStorage(settings.sqlite_db_path, settings.frames_dir)

    state = LocalCamState(resolved_storage, http_port=port)
    state.puller = EspCamPuller(state, interval_sec=pull_interval_sec)
    handler_cls = _make_handler_class(state)
    server = LocalCamHTTPServer((host, port), handler_cls, state)
    state.http_port = int(server.server_address[1])
    return server, state


class LocalCamUdpResponder:
    """Penjawab UDP broadcast (port 8001) agar ESP32-CAM menemukan IP laptop otomatis."""

    def __init__(
        self,
        http_port: int = 8000,
        host: str = "0.0.0.0",
        discovery_port: int = 8001,
        state: LocalCamState | None = None,
    ) -> None:
        self.http_port = http_port
        self.host = host
        self.discovery_port = discovery_port
        self.state = state
        self._sock: socket.socket | None = None
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self.bound_port: int = discovery_port

    def start(self) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((self.host, self.discovery_port))
        sock.settimeout(0.4)
        self._sock = sock
        self.bound_port = int(sock.getsockname()[1])
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._serve_loop, daemon=True)
        self._thread.start()

    def _serve_loop(self) -> None:
        assert self._sock is not None
        reply = f"{DISCOVERY_RES_PREFIX}{self.http_port}".encode("utf-8")
        while not self._stop_event.is_set():
            try:
                data, addr = self._sock.recvfrom(256)
            except socket.timeout:
                continue
            except OSError:
                break
            if data.strip().startswith(DISCOVERY_REQ_MAGIC):
                try:
                    self._sock.sendto(reply, addr)
                except OSError:
                    pass
                if self.state is not None:
                    self.state.auto_register_cam_ip(addr[0])

    def stop(self) -> None:
        self._stop_event.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        if self._thread is not None:
            self._thread.join(timeout=1.5)
            self._thread = None


def detect_local_ipv4_addresses() -> list[str]:
    """Mendeteksi alamat IPv4 LAN laptop yang bisa dijangkau oleh ESP32-CAM."""
    found: list[str] = []
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip_str = str(info[4][0])
            ip_obj = ipaddress.ip_address(ip_str)
            if not ip_obj.is_loopback and not ip_obj.is_link_local and ip_str not in found:
                found.append(ip_str)
    except OSError:
        pass

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            primary_ip = str(sock.getsockname()[0])
            ip_obj = ipaddress.ip_address(primary_ip)
            if not ip_obj.is_loopback and primary_ip not in found:
                found.insert(0, primary_ip)
    except OSError:
        pass

    return found


def main() -> None:
    parser = argparse.ArgumentParser(description="Server penerima & penarik stream MJPEG ESP32-CAM ke localhost.")
    parser.add_argument("--host", default="0.0.0.0", help="Alamat bind server (default: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=8000, help="Port TCP HTTP (default: 8000)")
    parser.add_argument("--discovery-port", type=int, default=8001, help="Port UDP auto-discovery (default: 8001)")
    parser.add_argument(
        "--cam-ip",
        default="",
        help="Opsional: IP ESP32-CAM untuk langsung menarik stream /capture atau :81/stream",
    )
    parser.add_argument(
        "--save-all",
        action="store_true",
        help="Simpan setiap frame JPEG yang diterima ke data/runtime/frames/captures/",
    )
    args = parser.parse_args()

    server, state = create_local_cam_server(host=args.host, port=args.port)
    if args.save_all:
        state.set_save_all_frames(True)
    if args.cam_ip.strip() and state.puller is not None:
        info = state.puller.configure(cam_url=args.cam_ip.strip(), enabled=True)
        print(f"[local_cam_server] Mode Tarik cepat aktif -> {info['capture_url']}")

    udp_responder: LocalCamUdpResponder | None = None
    if args.discovery_port > 0:
        try:
            udp_responder = LocalCamUdpResponder(
                http_port=int(server.server_address[1]),
                host=args.host,
                discovery_port=args.discovery_port,
                state=state,
            )
            udp_responder.start()
        except OSError as exc:
            print(f"[local_cam_server] Peringatan: UDP auto-discovery port {args.discovery_port} tidak aktif ({exc})")
            udp_responder = None

    lan_ips = detect_local_ipv4_addresses()

    print(f"[local_cam_server] Buka di browser: http://localhost:{args.port}")
    print(f"[local_cam_server] Stream MJPEG langsung: http://localhost:{args.port}/stream.mjpg")
    if udp_responder is not None:
        print(f"[local_cam_server] UDP Auto-Discovery aktif di port {udp_responder.bound_port}")
    if lan_ips:
        for ip in lan_ips:
            print(f"[local_cam_server] Endpoint Push ESP32-CAM: http://{ip}:{args.port}/upload")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[local_cam_server] Dihentikan.")
    finally:
        if udp_responder is not None:
            udp_responder.stop()
        server.server_close()


if __name__ == "__main__":
    main()
