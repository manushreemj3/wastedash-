"""
Minimal Streamlit UI components for Live Collector GPS Tracking.

- Zero new Python packages (uses built-in `streamlit.components.v1.html`, browser
  Geolocation API, and Leaflet + OpenStreetMap loaded in the browser).
- Communicates exclusively with the existing FastAPI GPS backend (`http://127.0.0.1:8001`
  by default, configurable via `GPS_API_BASE_URL` in `.env`).
- Reuses `api.auth.create_access_token` and `api.auth.decode_access_token` without
  modifying any API auth logic.
- Token lifecycle:
  - Validates cached tokens against the active `.env` secret and remaining TTL before
    every render.
  - Injects refreshed tokens into the live browser components via same-origin
    `sessionStorage` + a `window.parent` CustomEvent from an isolated `@st.fragment`,
    so token refreshes do not remount the main GPS broadcaster / Leaflet map iframe
    or create duplicate intervals or geolocation watchers.
"""

import json
import os
import sys
import time
import socket
import subprocess
import threading
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import urlparse

# Ensure backend is on sys.path for direct imports like api
_ROOT_DIR = Path(__file__).resolve().parent.parent
_BACKEND_DIR = _ROOT_DIR / "backend"
for _p in (str(_ROOT_DIR), str(_BACKEND_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from dotenv import load_dotenv
import streamlit as st
import streamlit.components.v1 as components

from backend.api import auth as gps_api_auth

load_dotenv()

DEFAULT_GPS_API_BASE_URL = "http://127.0.0.1:8001"
SESSION_TOKEN_REFRESH_SECONDS = 10 * 60  # Target UI token rotation window (10 minutes)
GPS_INTERVAL_MS = 10_000  # 10-second collector updates & 10-second customer polling
CUSTOMER_MAP_COMPACT_HEIGHT = 130
CUSTOMER_MAP_EXPANDED_HEIGHT = 450

_ACTIVE_PICKUP_STATUSES = {"in_progress", "in progress"}
_COLLECTOR_ROLES = {"collector", "partner"}
_STORAGE_PREFIX = "wastedash_gps_"
_GPS_API_START_LOCK = threading.Lock()
_GPS_API_START_ATTEMPT_TS = 0.0


def _is_loopback_gps_url(url: str) -> bool:
    """Only manage the bundled API when the configured URL is local."""
    try:
        return (urlparse(url).hostname or "").lower() in {"127.0.0.1", "localhost", "::1"}
    except ValueError:
        return False


def _is_port_open(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.15):
            return True
    except OSError:
        return False


def ensure_local_gps_api() -> None:
    """Start the bundled FastAPI service once when a local GPS URL is selected.

    Streamlit previously assumed that a second terminal had started uvicorn.  That
    left the GPS controls permanently offline in the normal one-command launch.
    The browser still talks to FastAPI directly; this only removes that manual
    startup requirement.  Remote ``GPS_API_BASE_URL`` values are never managed.
    """
    global _GPS_API_START_ATTEMPT_TS

    api_base_url = get_gps_api_base_url()
    parsed = urlparse(api_base_url)
    host = parsed.hostname or ""
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    if not _is_loopback_gps_url(api_base_url) or _is_port_open(host, port):
        return

    # A rerun can occur several times while uvicorn is importing the app.  One
    # launch attempt is enough; its listener is normally ready in under a second.
    with _GPS_API_START_LOCK:
        if _is_port_open(host, port) or time.monotonic() - _GPS_API_START_ATTEMPT_TS < 5:
            return
        _GPS_API_START_ATTEMPT_TS = time.monotonic()
        command = [
            sys.executable,
            "-m",
            "uvicorn",
            "api.main:app",
            "--app-dir",
            str(_BACKEND_DIR),
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ]
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            subprocess.Popen(
                command,
                cwd=str(_ROOT_DIR),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creationflags,
            )
        except (OSError, subprocess.SubprocessError):
            # The embedded UI reports a useful retry state if uvicorn is missing
            # or a local policy prevents process creation.
            pass


def get_gps_api_base_url() -> str:
    load_dotenv(override=True)
    return (os.getenv("GPS_API_BASE_URL") or DEFAULT_GPS_API_BASE_URL).strip().rstrip("/")


def get_token_refresh_interval_seconds() -> int:
    """
    Compute a safe token refresh cadence from `api.auth.get_token_ttl_seconds()`.
    Never exceeds 10 minutes and always refreshes well before token expiry.
    """
    load_dotenv(override=True)
    ttl = max(60, int(gps_api_auth.get_token_ttl_seconds()))
    return max(30, min(SESSION_TOKEN_REFRESH_SECONDS, int(ttl * 0.75)))


def _get_token_max_cached_age_seconds() -> int:
    ttl = max(60, int(gps_api_auth.get_token_ttl_seconds()))
    safety_margin = max(30, min(300, int(ttl * 0.25)))
    return max(1, ttl - safety_margin)


def get_user_gps_token(user: Optional[Dict[str, Any]], force_refresh: bool = False) -> Optional[str]:
    """
    Mint and cache a Bearer token for the currently logged-in Streamlit user using
    `api.auth.create_access_token`.

    Before returning a cached token, validates:
    1. User ID and role match the active session.
    2. Token signature is valid against the current `.env` `API_AUTH_SECRET`.
    3. Token is neither expired nor within its pre-expiry safety margin.
    4. Elapsed cache time is within the refresh interval.

    Returns None gracefully if `API_AUTH_SECRET` is not configured.
    """
    if not user or user.get("id") is None or not user.get("role"):
        return None

    load_dotenv(override=True)

    uid = int(user["id"])
    role = str(user["role"])
    now_ts = time.time()
    refresh_interval = get_token_refresh_interval_seconds()
    max_cached_age = _get_token_max_cached_age_seconds()

    cached_uid = st.session_state.get("gps_api_token_uid")
    cached_role = st.session_state.get("gps_api_token_role")
    cached_token = st.session_state.get("gps_api_token")
    cached_at = float(st.session_state.get("gps_api_token_ts") or 0.0)

    if (
        not force_refresh
        and cached_token
        and cached_uid == uid
        and cached_role == role
        and (now_ts - cached_at) < refresh_interval
    ):
        try:
            payload = gps_api_auth.decode_access_token(cached_token, max_age=max_cached_age)
            if int(payload.get("uid", -1)) == uid and str(payload.get("role", "")) == role:
                return cached_token
        except Exception:
            # Cached token expired, near-expiry, or signed with an older secret -> remint below
            pass

    try:
        token = gps_api_auth.create_access_token(user_id=uid, role=role)
    except RuntimeError:
        return None

    st.session_state.gps_api_token = token
    st.session_state.gps_api_token_uid = uid
    st.session_state.gps_api_token_role = role
    st.session_state.gps_api_token_ts = now_ts
    return token


def clear_gps_session_state() -> None:
    """Clear server-side GPS token cache and schedule browser sessionStorage cleanup on next render."""
    for key in ("gps_api_token", "gps_api_token_uid", "gps_api_token_role", "gps_api_token_ts"):
        st.session_state.pop(key, None)
    st.session_state.gps_clear_browser_storage = True


def flush_browser_cleanup() -> None:
    """
    If logout (or a forced reset) scheduled browser GPS storage cleanup, emit a tiny
    zero-height script to clear all `wastedash_gps_*` keys from `sessionStorage` and
    `window.parent.__wastedashGpsTokens`.
    """
    if not st.session_state.pop("gps_clear_browser_storage", False):
        return
    _emit_clear_browser_keys(prefix=_STORAGE_PREFIX)


def _emit_clear_browser_keys(keys: Optional[list] = None, prefix: Optional[str] = None) -> None:
    payload = _script_json({"keys": keys or [], "prefix": prefix or ""})
    components.html(
        f"""
        <!DOCTYPE html>
        <html><body><script>
          (function() {{
            const cfg = {payload};
            try {{
              const store = window.parent && window.parent.sessionStorage ? window.parent.sessionStorage : window.sessionStorage;
              if (store) {{
                for (const k of cfg.keys) {{
                  store.removeItem(k);
                }}
                if (cfg.prefix) {{
                  const toRemove = [];
                  for (let i = 0; i < store.length; i++) {{
                    const k = store.key(i);
                    if (k && k.startsWith(cfg.prefix)) toRemove.push(k);
                  }}
                  for (const k of toRemove) store.removeItem(k);
                }}
              }}
            }} catch (e) {{}}
            try {{
              if (window.parent && window.parent.__wastedashGpsTokens) {{
                for (const k of cfg.keys) delete window.parent.__wastedashGpsTokens[k];
                if (cfg.prefix) {{
                  for (const k of Object.keys(window.parent.__wastedashGpsTokens)) {{
                    if (k.startsWith(cfg.prefix)) delete window.parent.__wastedashGpsTokens[k];
                  }}
                }}
              }}
            }} catch (e) {{}}
          }})();
        </script></body></html>
        """,
        height=0,
        scrolling=False,
    )


def _script_json(value: Any) -> str:
    """Serialize JSON safely for inclusion as JavaScript inside an HTML script element."""
    return json.dumps(value).replace("<", "\\u003c")


def _token_storage_key(role_scope: str, pickup_id: int) -> str:
    return f"{_STORAGE_PREFIX}token_{role_scope}_{int(pickup_id)}"


def _sharing_storage_key(pickup_id: int) -> str:
    return f"{_STORAGE_PREFIX}sharing_{int(pickup_id)}"


def _token_refresh_signal_key(role_scope: str, pickup_id: int) -> str:
    return f"gps_token_refresh_signal_{role_scope}_{int(pickup_id)}"


def _last_location_storage_key(user_id: int, pickup_id: int) -> str:
    return f"{_STORAGE_PREFIX}last_location_{int(user_id)}_{int(pickup_id)}"


def _is_pickup_active_for_collector(user: Optional[Dict[str, Any]], booking: Optional[Dict[str, Any]]) -> bool:
    """Verify user is a collector and (when booking is supplied) pickup is active and assigned to them."""
    if not user or user.get("id") is None:
        return False
    if str(user.get("role") or "").strip().lower() not in _COLLECTOR_ROLES:
        return False
    if booking is None:
        return True
    status_norm = str(booking.get("status") or "").strip().lower()
    if status_norm not in _ACTIVE_PICKUP_STATUSES:
        return False
    assigned_id = booking.get("collector_id")
    if assigned_id is None:
        return False
    try:
        return int(assigned_id) == int(user["id"])
    except (TypeError, ValueError):
        return False


def _inject_token_into_browser(token_key: str, token: str, user_id: int, role: str, pickup_id: int) -> None:
    """
    Push a fresh token into same-origin `sessionStorage` + `window.parent.__wastedashGpsTokens`
    and notify the already-mounted GPS iframe via a CustomEvent on `window.parent` without
    remounting the main component.
    """
    sync_payload = _script_json(
        {
            "key": token_key,
            "token": token,
            "uid": int(user_id),
            "role": str(role),
            "pickupId": int(pickup_id),
            "issuedAt": int(time.time() * 1000),
        }
    )
    components.html(
        f"""
        <!DOCTYPE html>
        <html><body><script>
          (function() {{
            const data = {sync_payload};
            const record = JSON.stringify({{
              token: data.token,
              uid: data.uid,
              role: data.role,
              pickupId: data.pickupId,
              issuedAt: data.issuedAt,
            }});
            try {{
              const store = window.parent && window.parent.sessionStorage ? window.parent.sessionStorage : window.sessionStorage;
              if (store) store.setItem(data.key, record);
            }} catch (e) {{}}
            try {{
              const host = window.parent || window;
              if (!host.__wastedashGpsTokens) host.__wastedashGpsTokens = {{}};
              host.__wastedashGpsTokens[data.key] = {{
                token: data.token,
                uid: data.uid,
                role: data.role,
                pickupId: data.pickupId,
                issuedAt: data.issuedAt,
              }};
              host.dispatchEvent(new CustomEvent("wastedash-gps-token-updated", {{
                detail: {{ key: data.key, issuedAt: data.issuedAt }}
              }}));
            }} catch (e) {{}}
          }})();
        </script></body></html>
        """,
        height=0,
        scrolling=False,
    )


_FRAGMENT_REFRESH_SECONDS = get_token_refresh_interval_seconds()


@st.fragment(run_every=_FRAGMENT_REFRESH_SECONDS)
def _render_gps_token_sync_fragment(user: Dict[str, Any], pickup_id: int, role_scope: str) -> None:
    """
    Keep the browser component supplied with fresh credentials in an isolated fragment.
    """
    signal_key = _token_refresh_signal_key(role_scope, pickup_id)
    force_refresh = st.button(" ", key=signal_key)

    token = get_user_gps_token(user, force_refresh=force_refresh)
    if not token:
        return

    token_key = _token_storage_key(role_scope, pickup_id)
    _inject_token_into_browser(
        token_key=token_key,
        token=token,
        user_id=int(user["id"]),
        role=str(user["role"]),
        pickup_id=int(pickup_id),
    )

def render_collector_gps_broadcaster(
    pickup_id: int,
    user: Dict[str, Any],
    booking: Optional[Dict[str, Any]] = None,
) -> None:
    """
    Render a self-contained browser Geolocation broadcaster for an active in-progress pickup.
    - Collector explicitly starts/stops sharing.
    - Sends coordinates every 10 seconds to `POST /api/v1/gps/update` with Bearer auth.
    - Reads the latest Bearer token dynamically from same-origin storage on every request
      so background token refreshes never interrupt GPS sharing or duplicate intervals.
    - Resumes sharing from `sessionStorage` ONLY after verifying the pickup is still active
      and assigned to the current collector.
    - Clears persisted sharing state on Stop Sharing, logout, completed/cancelled pickup,
      or authorization failure.
    """
    ensure_local_gps_api()
    token_key = _token_storage_key("collector", pickup_id)
    sharing_key = _sharing_storage_key(pickup_id)

    can_resume = _is_pickup_active_for_collector(user, booking)
    if not can_resume:
        _emit_clear_browser_keys(keys=[sharing_key, token_key])
        return

    token = get_user_gps_token(user)
    if not token:
        st.info("Live GPS sharing is unavailable (API_AUTH_SECRET not configured).")
        return

    # Push fresh token first so it is present in same-origin storage before the broadcaster reads it
    _inject_token_into_browser(
        token_key=token_key,
        token=token,
        user_id=int(user["id"]),
        role=str(user["role"]),
        pickup_id=int(pickup_id),
    )

    api_url = f"{get_gps_api_base_url()}/api/v1/gps/update"
    # Note: CFG intentionally omits the rotating token string so Streamlit never remounts
    # this iframe when the token refreshes in `_render_gps_token_sync_fragment`.
    cfg = _script_json(
        {
            "pickupId": int(pickup_id),
            "userId": int(user["id"]),
            "role": str(user["role"]),
            "apiUrl": api_url,
            "intervalMs": GPS_INTERVAL_MS,
            "tokenStorageKey": token_key,
            "refreshButtonSelector": f".st-key-{_token_refresh_signal_key('collector', pickup_id)} button",
            "sharingStorageKey": sharing_key,
            "canResume": bool(can_resume),
        }
    )

    html_code = f"""
    <!DOCTYPE html>
    <html>
    <head>
      <meta charset="utf-8" />
      <style>
        @import url('https://fonts.googleapis.com/css2?family=Poppins:wght@400;500;600;700&display=swap');
        body {{
          margin: 0;
          padding: 0;
          font-family: 'Poppins', -apple-system, BlinkMacSystemFont, sans-serif;
          background: transparent;
          color: #14210f;
        }}
        .gps-card {{
          background: #FFFFFF;
          border: 1px solid #D8E3D7;
          border-radius: 14px;
          padding: 14px 16px;
        }}
        .gps-head {{
          display: flex;
          justify-content: space-between;
          align-items: center;
          flex-wrap: wrap;
          gap: 10px;
        }}
        .gps-badge {{
          display: inline-block;
          background: #d8ead9;
          color: #15422C;
          padding: 4px 10px;
          border-radius: 999px;
          font-size: 11px;
          font-weight: 800;
          letter-spacing: 0.03em;
        }}
        .gps-badge.live {{
          background: #d8ead9;
          color: #15422C;
          border: 1px solid #a9d6ae;
        }}
        .gps-badge.warn {{
          background: #FFF8E1;
          color: #6D4C00;
          border: 1px solid #FFE082;
        }}
        .gps-badge.err {{
          background: #FFEBEE;
          color: #C62828;
          border: 1px solid #EF9A9A;
        }}
        .gps-title {{
          font-weight: 700;
          font-size: 15px;
          color: #14210f;
          margin-top: 6px;
        }}
        .gps-controls {{
          display: flex;
          gap: 8px;
          margin-top: 10px;
          flex-wrap: wrap;
        }}
        .gps-btn {{
          border: none;
          border-radius: 999px;
          padding: 8px 14px;
          font-size: 13px;
          font-weight: 700;
          font-family: 'Poppins', sans-serif;
          cursor: pointer;
        }}
        .gps-btn-start {{
          background: #0F3321;
          color: #FFFFFF;
        }}
        .gps-btn-stop {{
          background: #FFFFFF;
          color: #14210f;
          border: 1px solid #738a76;
        }}
        .gps-btn:disabled {{
          opacity: 0.5;
          cursor: not-allowed;
        }}
        .gps-status {{
          margin-top: 10px;
          font-size: 12.5px;
          color: #14210f;
          line-height: 1.45;
        }}
      </style>
    </head>
    <body>
      <div class="gps-card">
        <div class="gps-head">
          <div>
            <span id="gpsBadge" class="gps-badge">LIVE GPS · IDLE</span>
            <div class="gps-title">Share Live Location for Pickup #{int(pickup_id)}</div>
          </div>
        </div>
        <div class="gps-controls">
          <button id="startBtn" class="gps-btn gps-btn-start" type="button">Start Live GPS Sharing</button>
          <button id="stopBtn" class="gps-btn gps-btn-stop" type="button" disabled>Stop Sharing</button>
        </div>
        <div id="gpsStatus" class="gps-status">
          Click <b>Start Live GPS Sharing</b> to broadcast your location every 10 seconds while this pickup is active.
        </div>
      </div>

      <script>
        (function() {{
          const CFG = {cfg};
          const startBtn = document.getElementById("startBtn");
          const stopBtn = document.getElementById("stopBtn");
          const statusEl = document.getElementById("gpsStatus");
          const badgeEl = document.getElementById("gpsBadge");

          // Guard against any duplicate controller in the same window
          if (window.__wdCollectorGpsController && typeof window.__wdCollectorGpsController.destroy === "function") {{
            window.__wdCollectorGpsController.destroy();
          }}

          let timerId = null;
          let sharing = false;
          let inFlight = false;
          let awaitingTokenRefresh = false;
          let tokenRefreshRequested = false;

          function getStorage() {{
            try {{
              if (window.parent && window.parent.sessionStorage) return window.parent.sessionStorage;
            }} catch (e) {{}}
            try {{
              return window.sessionStorage;
            }} catch (e) {{}}
            return null;
          }}

          function readLiveToken() {{
            try {{
              const store = getStorage();
              if (store) {{
                const raw = store.getItem(CFG.tokenStorageKey);
                if (raw) {{
                  const parsed = JSON.parse(raw);
                  if (parsed && parsed.token && parsed.uid === CFG.userId && parsed.pickupId === CFG.pickupId) {{
                    return parsed.token;
                  }}
                }}
              }}
            }} catch (e) {{}}
            try {{
              const host = window.parent || window;
              const rec = host.__wastedashGpsTokens && host.__wastedashGpsTokens[CFG.tokenStorageKey];
              if (rec && rec.token && rec.uid === CFG.userId && rec.pickupId === CFG.pickupId) {{
                return rec.token;
              }}
            }} catch (e) {{}}
            return null;
          }}

          function requestTokenRefresh() {{
            if (tokenRefreshRequested) return;
            tokenRefreshRequested = true;
            try {{
              const refreshButton = window.parent.document.querySelector(CFG.refreshButtonSelector);
              if (refreshButton) {{
                refreshButton.click();
                return;
              }}
            }} catch (e) {{}}
            tokenRefreshRequested = false;
          }}

          function persistSharingState(active) {{
            const store = getStorage();
            if (!store) return;
            try {{
              if (active) {{
                store.setItem(CFG.sharingStorageKey, JSON.stringify({{
                  active: true,
                  uid: CFG.userId,
                  pickupId: CFG.pickupId,
                }}));
              }} else {{
                store.removeItem(CFG.sharingStorageKey);
              }}
            }} catch (e) {{}}
          }}

          function clearTokenState() {{
            const store = getStorage();
            try {{
              if (store) store.removeItem(CFG.tokenStorageKey);
            }} catch (e) {{}}
            try {{
              if (window.parent && window.parent.__wastedashGpsTokens) {{
                delete window.parent.__wastedashGpsTokens[CFG.tokenStorageKey];
              }}
            }} catch (e) {{}}
          }}

          function shouldAutoResume() {{
            if (!CFG.canResume) {{
              persistSharingState(false);
              return false;
            }}
            const store = getStorage();
            if (!store) return false;
            try {{
              const raw = store.getItem(CFG.sharingStorageKey);
              if (!raw) return false;
              const parsed = JSON.parse(raw);
              return Boolean(
                parsed &&
                parsed.active === true &&
                parsed.uid === CFG.userId &&
                parsed.pickupId === CFG.pickupId
              );
            }} catch (e) {{
              return false;
            }}
          }}

          function setUi(stateText, badgeText, badgeClass) {{
            statusEl.innerHTML = stateText;
            badgeEl.textContent = badgeText;
            badgeEl.className = "gps-badge " + (badgeClass || "");
          }}

          function stopSharing(message, clearPersisted, clearToken) {{
            sharing = false;
            awaitingTokenRefresh = false;
            if (timerId !== null) {{
              clearInterval(timerId);
              timerId = null;
            }}
            if (clearPersisted !== false) {{
              persistSharingState(false);
            }}
            if (clearToken === true) {{
              clearTokenState();
            }}
            startBtn.disabled = false;
            stopBtn.disabled = true;
            setUi(message || "Live GPS sharing stopped.", "LIVE GPS · STOPPED", "");
          }}

          async function sendOnce() {{
            if (!sharing || inFlight) return;
            if (!navigator.geolocation) {{
              stopSharing("Browser Geolocation API is not supported on this device.", true, false);
              return;
            }}

            const liveToken = readLiveToken();
            if (!liveToken) {{
              awaitingTokenRefresh = true;
              requestTokenRefresh();
              setUi("Reconnecting to the live location service...", "LIVE GPS · RECONNECTING", "warn");
              return;
            }}

            inFlight = true;
            navigator.geolocation.getCurrentPosition(
              async (pos) => {{
                try {{
                  const activeToken = readLiveToken() || liveToken;
                  const body = {{
                    pickup_id: CFG.pickupId,
                    latitude: pos.coords.latitude,
                    longitude: pos.coords.longitude,
                    accuracy_m: typeof pos.coords.accuracy === "number" ? pos.coords.accuracy : null,
                    speed_mps: typeof pos.coords.speed === "number" && pos.coords.speed >= 0 ? pos.coords.speed : null,
                    heading: typeof pos.coords.heading === "number" && pos.coords.heading >= 0 ? pos.coords.heading : null,
                  }};
                  const resp = await fetch(CFG.apiUrl, {{
                    method: "POST",
                    headers: {{
                      "Content-Type": "application/json",
                      "Authorization": "Bearer " + activeToken,
                    }},
                    body: JSON.stringify(body),
                  }});

                  if (resp.ok) {{
                    awaitingTokenRefresh = false;
                    const ts = new Date().toLocaleTimeString();
                    setUi(
                      "Broadcasting live location (every 10s). Last sent at <b>" + ts + "</b> · " +
                      pos.coords.latitude.toFixed(5) + ", " + pos.coords.longitude.toFixed(5) +
                      (pos.coords.accuracy ? " (±" + Math.round(pos.coords.accuracy) + "m)" : ""),
                      "LIVE GPS · ACTIVE",
                      "live"
                    );
                  }} else if (resp.status === 409 || resp.status === 403 || resp.status === 404) {{
                    stopSharing(
                      "Pickup is no longer active or assigned to you. Live GPS sharing stopped automatically.",
                      true,
                      resp.status === 403
                    );
                  }} else if (resp.status === 401) {{
                    awaitingTokenRefresh = true;
                    requestTokenRefresh();
                    setUi("Connection interrupted. Reconnecting automatically...", "LIVE GPS · RECONNECTING", "warn");
                  }} else {{
                    setUi("GPS server returned HTTP " + resp.status + ". Will retry in 10 seconds.", "LIVE GPS · RETRYING", "err");
                  }}
                }} catch (err) {{
                  setUi("Cannot reach Live GPS API (" + CFG.apiUrl + "). Make sure FastAPI is running on port 8001.", "LIVE GPS · OFFLINE", "err");
                }} finally {{
                  inFlight = false;
                  if (sharing && awaitingTokenRefresh && !tokenRefreshRequested) {{
                    awaitingTokenRefresh = false;
                    sendOnce();
                  }}
                }}
              }},
              (geoErr) => {{
                inFlight = false;
                let msg = "Unable to read device location.";
                if (geoErr.code === 1) {{
                  msg = "Location permission denied. Please allow Location access for localhost in your browser settings.";
                  stopSharing(msg, true, false);
                  return;
                }} else if (geoErr.code === 2) {{
                  msg = "Location unavailable on this device. Will retry in 10 seconds.";
                }} else if (geoErr.code === 3) {{
                  msg = "Location request timed out. Will retry in 10 seconds.";
                }}
                setUi(msg, "LIVE GPS · WAITING", "err");
              }},
              {{ enableHighAccuracy: true, timeout: 8000, maximumAge: 5000 }}
            );
          }}

          function startSharing(isResume) {{
            if (sharing) return;
            sharing = true;
            persistSharingState(true);
            startBtn.disabled = true;
            stopBtn.disabled = false;
            setUi(
              isResume ? "Resuming live GPS sharing for active pickup..." : "Requesting browser location permission...",
              "LIVE GPS · STARTING",
              "live"
            );
            if (timerId !== null) {{
              clearInterval(timerId);
              timerId = null;
            }}
            sendOnce();
            timerId = setInterval(sendOnce, CFG.intervalMs);
          }}

          function onTokenUpdated(evt) {{
            if (!evt || !evt.detail || evt.detail.key !== CFG.tokenStorageKey) return;
            tokenRefreshRequested = false;
            if (sharing && awaitingTokenRefresh && !inFlight) {{
              awaitingTokenRefresh = false;
              sendOnce();
            }}
          }}

          try {{
            if (window.parent) {{
              window.parent.addEventListener("wastedash-gps-token-updated", onTokenUpdated);
            }}
          }} catch (e) {{}}

          function cleanup() {{
            if (timerId !== null) {{
              clearInterval(timerId);
              timerId = null;
            }}
            try {{
              document.removeEventListener("visibilitychange", onVisibilityChange);
              window.removeEventListener("pagehide", cleanup);
              window.removeEventListener("beforeunload", cleanup);
              if (window.parent) {{
                window.parent.removeEventListener("wastedash-gps-token-updated", onTokenUpdated);
              }}
            }} catch (e) {{}}
          }}

          function onVisibilityChange() {{
            if (document.visibilityState === "visible" && sharing && !inFlight) {{
              sendOnce();
            }}
          }}

          window.__wdCollectorGpsController = {{ destroy: cleanup }};

          startBtn.addEventListener("click", () => startSharing(false));
          stopBtn.addEventListener("click", () => {{
            stopSharing("Live GPS sharing stopped by collector.", true, false);
          }});

          document.addEventListener("visibilitychange", onVisibilityChange);
          window.addEventListener("pagehide", cleanup);
          window.addEventListener("beforeunload", cleanup);

          // Auto-resume only when server confirmed pickup is active & assigned to this collector
          if (shouldAutoResume()) {{
            startSharing(true);
          }}
        }})();
      </script>
    </body>
    </html>
    """
    components.html(html_code, height=176, scrolling=False)
    _render_gps_token_sync_fragment(user=user, pickup_id=pickup_id, role_scope="collector")


def render_customer_live_map(pickup_id: int, user: Dict[str, Any], collector_name: str = "Collector Partner") -> None:
    """
    Render a self-contained Leaflet + OpenStreetMap live map for a customer's active pickup.
    - Polls `GET /api/v1/gps/pickup/{pickup_id}` every 10 seconds with the customer's Bearer token.
    - Reads the latest Bearer token dynamically from same-origin storage on every poll
      so background token refreshes do not remount the Leaflet map or duplicate intervals.
    - Retains the last marker through stale/missing locations and transient failures.
    - Stops polling automatically if the pickup is completed/cancelled (HTTP 410) or unauthorized (403).
    """
    ensure_local_gps_api()
    token = get_user_gps_token(user)
    token_key = _token_storage_key("customer", pickup_id)
    if token:
        _inject_token_into_browser(
            token_key=token_key,
            token=token,
            user_id=int(user["id"]),
            role=str(user["role"]),
            pickup_id=int(pickup_id),
        )

    api_url = f"{get_gps_api_base_url()}/api/v1/gps/pickup/{int(pickup_id)}"
    cfg = _script_json(
        {
            "pickupId": int(pickup_id),
            "userId": int(user["id"]),
            "role": str(user["role"]),
            "apiUrl": api_url,
            "intervalMs": GPS_INTERVAL_MS,
            "tokenStorageKey": token_key,
            "refreshButtonSelector": f".st-key-{_token_refresh_signal_key('customer', pickup_id)} button",
            "locationStorageKey": _last_location_storage_key(user["id"], pickup_id),
            "collectorName": collector_name or "Collector Partner",
        }
    )

    html_code = f"""
    <!DOCTYPE html>
    <html>
    <head>
      <meta charset="utf-8" />
      <link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" />
      <script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
      <style>
        @import url('https://fonts.googleapis.com/css2?family=Poppins:wght@400;500;600;700&display=swap');
        html, body {{
          width: 100%;
          height: 100%;
          margin: 0;
        }}
        body {{
          margin: 0;
          padding: 0;
          font-family: 'Poppins', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
          background: transparent;
          color: #14210f;
        }}
        .map-wrap {{
          box-sizing: border-box;
          width: 100%;
          height: 100%;
          background: #FFFFFF;
          border: 1px solid #D8E3D7;
          border-radius: 14px;
          padding: 8px 10px;
          display: flex;
          flex-direction: column;
          gap: 8px;
        }}
        .map-bar {{
          display: flex;
          justify-content: space-between;
          align-items: center;
          flex-wrap: wrap;
          gap: 7px;
          min-height: 40px;
        }}
        .collector-info {{
          display: flex;
          align-items: center;
          gap: 9px;
          min-width: 0;
        }}
        .collector-avatar {{
          width: 36px;
          height: 36px;
          flex: 0 0 36px;
          border-radius: 50%;
          display: flex;
          align-items: center;
          justify-content: center;
          color: #FFFFFF;
          background: #15422C;
        }}
        .collector-avatar svg {{
          width: 21px;
          height: 21px;
          fill: currentColor;
        }}
        .collector-copy {{
          min-width: 0;
        }}
        .collector-name {{
          color: #14210f;
          font-size: 13px;
          font-weight: 700;
          line-height: 1.25;
          overflow: hidden;
          text-overflow: ellipsis;
          white-space: nowrap;
        }}
        .map-status {{
          margin-top: 2px;
          color: #738a76;
          font-size: 11.5px;
          line-height: 1.25;
        }}
        .map-pill {{
          display: inline-flex;
          align-items: center;
          gap: 6px;
          flex: 0 0 auto;
          padding: 5px 9px;
          border-radius: 999px;
          font-size: 10.5px;
          font-weight: 800;
          line-height: 1;
          white-space: nowrap;
        }}
        .map-pill.live {{
          background: #E8F5E9;
          color: #15422C;
        }}
        .map-pill.reconnecting {{
          background: #FFF8E1;
          color: #8A5A00;
        }}
        .map-pill.waiting {{
          background: #ECEFF1;
          color: #546E7A;
        }}
        .status-dot {{
          width: 7px;
          height: 7px;
          border-radius: 50%;
          flex: 0 0 7px;
          background: currentColor;
        }}
        .map-pill.live .status-dot {{
          animation: live-pulse 1.6s ease-out infinite;
        }}
        @keyframes live-pulse {{
          0% {{ box-shadow: 0 0 0 0 rgba(27, 67, 50, 0.45); }}
          70% {{ box-shadow: 0 0 0 5px rgba(27, 67, 50, 0); }}
          100% {{ box-shadow: 0 0 0 0 rgba(27, 67, 50, 0); }}
        }}
        .map-canvas {{
          position: relative;
          flex: 1 1 auto;
          min-height: 360px;
          overflow: hidden;
          border-radius: 12px;
        }}
        #leafletMap {{
          width: 100%;
          height: 100%;
          min-height: 360px;
          border-radius: 12px;
          border: 1px solid #D8E3D7;
          box-sizing: border-box;
          display: none;
        }}
        #placeholder {{
          position: absolute;
          inset: 0;
          display: flex;
          align-items: center;
          justify-content: center;
          padding: 20px;
          box-sizing: border-box;
          background: #F8FAF7;
          border: 1px dashed #D8E3D7;
          border-radius: 12px;
          text-align: center;
          color: #52796F;
          font-size: 13px;
          line-height: 1.45;
        }}
        .recenter-btn {{
          position: absolute;
          top: 10px;
          right: 10px;
          z-index: 1000;
          border: 1px solid #D8E3D7;
          border-radius: 8px;
          padding: 7px 10px;
          background: #FFFFFF;
          color: #15422C;
          box-shadow: 0 1px 5px rgba(15, 41, 30, 0.16);
          font: 600 11px 'Poppins', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
          cursor: pointer;
        }}
        .wd-van-marker-shell {{
          border: 0;
          background: transparent;
        }}
        .wd-van-marker {{
          width: 42px;
          height: 42px;
          display: flex;
          align-items: center;
          justify-content: center;
          box-sizing: border-box;
          border: 3px solid #FFFFFF;
          border-radius: 50%;
          background: #15422C;
          box-shadow: 0 2px 8px rgba(15, 41, 30, 0.35);
        }}
        .wd-van-marker svg {{
          width: 23px;
          height: 23px;
          fill: #FFFFFF;
        }}
        @media (max-width: 420px) {{
          .map-wrap {{
            padding: 7px;
          }}
          .map-bar {{
            gap: 5px;
          }}
          .collector-avatar {{
            width: 32px;
            height: 32px;
            flex-basis: 32px;
          }}
          .map-status {{
            font-size: 10.5px;
          }}
        }}
      </style>
    </head>
    <body>
      <div class="map-wrap">
        <div class="map-bar">
          <div class="collector-info">
            <div class="collector-avatar" aria-hidden="true">
              <svg viewBox="0 0 24 24"><path d="M3 6h11a2 2 0 0 1 2 2v2h2.4a2 2 0 0 1 1.6.8l1.5 2a2 2 0 0 1 .4 1.2V18h-1.1a3 3 0 0 1-5.8 0H9.9a3 3 0 0 1-5.8 0H3a1 1 0 0 1-1-1V8a2 2 0 0 1 1-2Zm13 6v3h5v-1.3L19.5 12H16ZM7 16a1.5 1.5 0 1 0 0 3 1.5 1.5 0 0 0 0-3Zm11 0a1.5 1.5 0 1 0 0 3 1.5 1.5 0 0 0 0-3Z"/></svg>
            </div>
            <div class="collector-copy">
              <div id="collectorName" class="collector-name"></div>
              <div id="mapStatus" class="map-status">Waiting for collector location</div>
            </div>
          </div>
          <span id="mapPill" class="map-pill waiting">
            <span class="status-dot"></span>
            <span id="mapPillText">Waiting</span>
          </span>
        </div>
        <div class="map-canvas">
          <div id="leafletMap"></div>
          <div id="placeholder">Waiting for the collector to share a location.</div>
          <button id="recenterBtn" class="recenter-btn" type="button" style="display:none;">Recenter</button>
        </div>
      </div>

      <script>
        (function() {{
          const CFG = {cfg};
          const collectorNameEl = document.getElementById("collectorName");
          const statusEl = document.getElementById("mapStatus");
          const pillEl = document.getElementById("mapPill");
          const pillTextEl = document.getElementById("mapPillText");
          const mapDiv = document.getElementById("leafletMap");
          const placeholder = document.getElementById("placeholder");
          const recenterBtn = document.getElementById("recenterBtn");
          collectorNameEl.textContent = CFG.collectorName;

          if (window.__wdCustomerMapController && typeof window.__wdCustomerMapController.destroy === "function") {{
            window.__wdCustomerMapController.destroy();
          }}

          let map = null;
          let marker = null;
          let timerId = null;
          let pollingActive = true;
          let inFlight = false;
          let awaitingTokenRefresh = false;
          let tokenRefreshRequested = false;
          let lastLocation = null;
          let lastLocationAt = 0;
          let reconnectTimerId = null;
          let mapResizeObserver = null;

          function getStorage() {{
            try {{
              if (window.parent && window.parent.sessionStorage) return window.parent.sessionStorage;
            }} catch (e) {{}}
            try {{
              return window.sessionStorage;
            }} catch (e) {{}}
            return null;
          }}

          function readLiveToken() {{
            try {{
              const store = getStorage();
              if (store) {{
                const raw = store.getItem(CFG.tokenStorageKey);
                if (raw) {{
                  const parsed = JSON.parse(raw);
                  if (parsed && parsed.token && parsed.uid === CFG.userId && parsed.pickupId === CFG.pickupId) {{
                    return parsed.token;
                  }}
                }}
              }}
            }} catch (e) {{}}
            try {{
              const host = window.parent || window;
              const rec = host.__wastedashGpsTokens && host.__wastedashGpsTokens[CFG.tokenStorageKey];
              if (rec && rec.token && rec.uid === CFG.userId && rec.pickupId === CFG.pickupId) {{
                return rec.token;
              }}
            }} catch (e) {{}}
            return null;
          }}

          function requestTokenRefresh() {{
            if (tokenRefreshRequested) return;
            tokenRefreshRequested = true;
            try {{
              const refreshButton = window.parent.document.querySelector(CFG.refreshButtonSelector);
              if (refreshButton) {{
                refreshButton.click();
                return;
              }}
            }} catch (e) {{}}
            tokenRefreshRequested = false;
          }}

          function clearTokenState() {{
            const store = getStorage();
            try {{
              if (store) store.removeItem(CFG.tokenStorageKey);
            }} catch (e) {{}}
            try {{
              if (window.parent && window.parent.__wastedashGpsTokens) {{
                delete window.parent.__wastedashGpsTokens[CFG.tokenStorageKey];
              }}
            }} catch (e) {{}}
          }}

          function persistLastLocation() {{
            const store = getStorage();
            if (!store || !lastLocation) return;
            try {{
              store.setItem(CFG.locationStorageKey, JSON.stringify({{
                latitude: lastLocation.latitude,
                longitude: lastLocation.longitude,
                lastSeenAt: lastLocationAt,
                uid: CFG.userId,
                pickupId: CFG.pickupId,
              }}));
            }} catch (e) {{}}
          }}

          function readLastLocation() {{
            const store = getStorage();
            if (!store) return null;
            try {{
              const saved = JSON.parse(store.getItem(CFG.locationStorageKey) || "null");
              if (!saved || saved.uid !== CFG.userId || saved.pickupId !== CFG.pickupId) return null;
              if (!Number.isFinite(saved.latitude) || !Number.isFinite(saved.longitude) ||
                  !Number.isFinite(saved.lastSeenAt)) return null;
              return saved;
            }} catch (e) {{
              return null;
            }}
          }}

          function clearLastLocation() {{
            const store = getStorage();
            try {{
              if (store) store.removeItem(CFG.locationStorageKey);
            }} catch (e) {{}}
          }}

          function invalidateVisibleMap() {{
            if (!map) return;
            const rect = mapDiv.getBoundingClientRect();
            if (rect.width > 0 && rect.height > 0) map.invalidateSize();
          }}

          function setPill(state, label) {{
            pillEl.className = "map-pill " + state;
            pillTextEl.textContent = label;
          }}

          function formatAge(ageSeconds, stale) {{
            const age = Math.max(0, Math.floor(ageSeconds));
            if (age < 5) return stale ? "Last seen just now" : "Updated just now";
            if (age < 60) return (stale ? "Last seen " : "Updated ") + age + " sec ago";
            const minutes = Math.floor(age / 60);
            return (stale ? "Last seen " : "Updated ") + minutes + " min ago";
          }}

          if (typeof ResizeObserver !== "undefined") {{
            mapResizeObserver = new ResizeObserver(invalidateVisibleMap);
            mapResizeObserver.observe(mapDiv);
          }}
          window.addEventListener("resize", invalidateVisibleMap);

          function ensureMap(lat, lng) {{
            const wasHidden = mapDiv.style.display === "none" || mapDiv.getBoundingClientRect().width === 0;
            placeholder.style.display = "none";
            mapDiv.style.display = "block";
            if (!map) {{
              map = L.map("leafletMap").setView([lat, lng], 16);
              L.tileLayer("https://{{s}}.tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png", {{
                maxZoom: 19,
                attribution: "&copy; OpenStreetMap contributors",
              }}).addTo(map);
              const vanIcon = L.divIcon({{
                className: "wd-van-marker-shell",
                html: '<div class="wd-van-marker"><svg viewBox="0 0 24 24"><path d="M3 6h11a2 2 0 0 1 2 2v2h2.4a2 2 0 0 1 1.6.8l1.5 2a2 2 0 0 1 .4 1.2V18h-1.1a3 3 0 0 1-5.8 0H9.9a3 3 0 0 1-5.8 0H3a1 1 0 0 1-1-1V8a2 2 0 0 1 1-2Zm13 6v3h5v-1.3L19.5 12H16ZM7 16a1.5 1.5 0 1 0 0 3 1.5 1.5 0 0 0 0-3Zm11 0a1.5 1.5 0 1 0 0 3 1.5 1.5 0 0 0 0-3Z"/></svg></div>',
                iconSize: [42, 42],
                iconAnchor: [21, 21],
              }});
              marker = L.marker([lat, lng], {{ icon: vanIcon }}).addTo(map);
              setTimeout(invalidateVisibleMap, 150);
            }} else {{
              marker.setLatLng([lat, lng]);
              if (wasHidden) setTimeout(invalidateVisibleMap, 150);
            }}
            recenterBtn.style.display = "block";
          }}

          function recenterMap() {{
            if (map && lastLocation) {{
              map.setView(
                [lastLocation.latitude, lastLocation.longitude],
                map.getZoom(),
                {{ animate: true }}
              );
            }}
          }}

          recenterBtn.addEventListener("click", event => {{
            event.preventDefault();
            event.stopPropagation();
            recenterMap();
          }});

          function showWaiting(msg) {{
            if (reconnectTimerId !== null) {{
              clearInterval(reconnectTimerId);
              reconnectTimerId = null;
            }}
            mapDiv.style.display = "none";
            recenterBtn.style.display = "none";
            placeholder.style.display = "block";
            placeholder.textContent = msg;
            statusEl.textContent = msg;
            setPill("waiting", "Waiting");
          }}

          function updateReconnectingStatus() {{
            if (!lastLocation) return;
            statusEl.textContent = formatAge((Date.now() - lastLocationAt) / 1000, true);
            setPill("reconnecting", "Reconnecting");
          }}

          function showReconnecting() {{
            if (!lastLocation) {{
              showWaiting("Waiting for collector location");
              return;
            }}
            const wasHidden = mapDiv.style.display === "none" || mapDiv.getBoundingClientRect().width === 0;
            placeholder.style.display = "none";
            mapDiv.style.display = "block";
            recenterBtn.style.display = "block";
            if (wasHidden) setTimeout(invalidateVisibleMap, 150);
            updateReconnectingStatus();
            if (reconnectTimerId === null) {{
              reconnectTimerId = setInterval(updateReconnectingStatus, 1000);
            }}
          }}

          function stopPolling(clearToken) {{
            pollingActive = false;
            awaitingTokenRefresh = false;
            if (timerId !== null) {{
              clearInterval(timerId);
              timerId = null;
            }}
            if (reconnectTimerId !== null) {{
              clearInterval(reconnectTimerId);
              reconnectTimerId = null;
            }}
            lastLocation = null;
            lastLocationAt = 0;
            clearLastLocation();
            if (clearToken === true) {{
              clearTokenState();
            }}
          }}

          async function pollLocation() {{
            if (!pollingActive || inFlight) return;
            const liveToken = readLiveToken();
            if (!liveToken) {{
              awaitingTokenRefresh = true;
              requestTokenRefresh();
              showReconnecting();
              return;
            }}

            inFlight = true;
            try {{
              const resp = await fetch(CFG.apiUrl, {{
                method: "GET",
                headers: {{
                  "Authorization": "Bearer " + liveToken,
                }},
              }});

              if (resp.status === 410) {{
                stopPolling(true);
                showWaiting("Tracking has ended for this pickup.");
                return;
              }}
              if (resp.status === 403 || resp.status === 404) {{
                stopPolling(true);
                showWaiting("Location is unavailable for this pickup.");
                return;
              }}
              if (resp.status === 401) {{
                awaitingTokenRefresh = true;
                requestTokenRefresh();
                showReconnecting();
                return;
              }}
              if (!resp.ok) {{
                showReconnecting();
                return;
              }}

              awaitingTokenRefresh = false;
              const data = await resp.json();
              if (data.has_location && data.location) {{
                const loc = data.location;
                const reportedAge = Number(loc.age_seconds);
                const age = Math.round(Number.isFinite(reportedAge) ? Math.max(0, reportedAge) : 0);
                lastLocation = {{ latitude: loc.latitude, longitude: loc.longitude }};
                lastLocationAt = Date.now() - age * 1000;
                persistLastLocation();
                ensureMap(loc.latitude, loc.longitude);
                if (reconnectTimerId !== null) {{
                  clearInterval(reconnectTimerId);
                  reconnectTimerId = null;
                }}
                statusEl.textContent = formatAge(age, false);
                setPill("live", "Live");
              }} else {{
                showReconnecting();
              }}
            }} catch (err) {{
              showReconnecting();
            }} finally {{
              inFlight = false;
              if (pollingActive && awaitingTokenRefresh && !tokenRefreshRequested) {{
                awaitingTokenRefresh = false;
                pollLocation();
              }}
            }}
          }}

          function onTokenUpdated(evt) {{
            if (!evt || !evt.detail || evt.detail.key !== CFG.tokenStorageKey) return;
            tokenRefreshRequested = false;
            if (pollingActive && awaitingTokenRefresh && !inFlight) {{
              awaitingTokenRefresh = false;
              pollLocation();
            }}
          }}

          try {{
            if (window.parent) {{
              window.parent.addEventListener("wastedash-gps-token-updated", onTokenUpdated);
            }}
          }} catch (e) {{}}

          function cleanup() {{
            if (timerId !== null) {{
              clearInterval(timerId);
              timerId = null;
            }}
            if (reconnectTimerId !== null) {{
              clearInterval(reconnectTimerId);
              reconnectTimerId = null;
            }}
            if (mapResizeObserver) {{
              mapResizeObserver.disconnect();
              mapResizeObserver = null;
            }}
            window.removeEventListener("resize", invalidateVisibleMap);
            try {{
              if (window.parent) {{
                window.parent.removeEventListener("wastedash-gps-token-updated", onTokenUpdated);
              }}
            }} catch (e) {{}}
          }}

          window.__wdCustomerMapController = {{ destroy: cleanup }};

          const cachedLocation = readLastLocation();
          if (cachedLocation) {{
            lastLocation = {{ latitude: cachedLocation.latitude, longitude: cachedLocation.longitude }};
            lastLocationAt = cachedLocation.lastSeenAt;
            ensureMap(lastLocation.latitude, lastLocation.longitude);
            showReconnecting();
          }}

          pollLocation();
          timerId = setInterval(pollLocation, CFG.intervalMs);

          window.addEventListener("pagehide", cleanup);
          window.addEventListener("beforeunload", cleanup);
        }})();
      </script>
    </body>
    </html>
    """
    # Keep polling in the browser so scheduled Streamlit reruns do not remount the map iframe.
    components.html(html_code, height=CUSTOMER_MAP_EXPANDED_HEIGHT, scrolling=False)
    _render_gps_token_sync_fragment(user=user, pickup_id=pickup_id, role_scope="customer")
