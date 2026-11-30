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
    so the main GPS broadcaster / Leaflet map iframe never remounts and never creates
    duplicate intervals or geolocation watchers.
"""

import json
import os
import time
from typing import Any, Dict, Optional

from dotenv import load_dotenv
import streamlit as st
import streamlit.components.v1 as components

from api import auth as gps_api_auth

load_dotenv()

DEFAULT_GPS_API_BASE_URL = "http://127.0.0.1:8001"
SESSION_TOKEN_REFRESH_SECONDS = 10 * 60  # Target UI token rotation window (10 minutes)
GPS_INTERVAL_MS = 10_000  # 10-second collector updates & 10-second customer polling

_ACTIVE_PICKUP_STATUSES = {"in_progress", "in progress"}
_COLLECTOR_ROLES = {"collector", "partner"}
_STORAGE_PREFIX = "wastedash_gps_"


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
            if int(payload.get("sub", -1)) == uid and str(payload.get("role", "")) == role:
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
    payload = json.dumps({"keys": keys or [], "prefix": prefix or ""})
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


def _token_storage_key(role_scope: str, pickup_id: int) -> str:
    return f"{_STORAGE_PREFIX}token_{role_scope}_{int(pickup_id)}"


def _sharing_storage_key(pickup_id: int) -> str:
    return f"{_STORAGE_PREFIX}sharing_{int(pickup_id)}"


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
    sync_payload = json.dumps(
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
    Lightweight isolated fragment that keeps the live browser component supplied with
    a fresh Bearer token on schedule and on explicit user click, without rerunning the
    surrounding dashboard or remounting the main GPS iframe.
    """
    btn_key = f"gps_refresh_token_{role_scope}_{int(pickup_id)}"
    force_refresh = False

    col_info, col_btn = st.columns([3.2, 1.3], vertical_alignment="center")
    with col_btn:
        if st.button("Refresh GPS Token", key=btn_key, type="secondary", use_container_width=True):
            force_refresh = True

    token = get_user_gps_token(user, force_refresh=force_refresh)
    if not token:
        with col_info:
            st.caption("Live GPS session unavailable (API_AUTH_SECRET not configured).")
        return

    token_key = _token_storage_key(role_scope, pickup_id)
    _inject_token_into_browser(
        token_key=token_key,
        token=token,
        user_id=int(user["id"]),
        role=str(user["role"]),
        pickup_id=int(pickup_id),
    )

    with col_info:
        if force_refresh:
            st.caption("Live GPS session token refreshed without interrupting tracking.")
        else:
            st.caption("Live GPS session auto-refreshes in the background.")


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
    cfg = json.dumps(
        {
            "pickupId": int(pickup_id),
            "userId": int(user["id"]),
            "role": str(user["role"]),
            "apiUrl": api_url,
            "intervalMs": GPS_INTERVAL_MS,
            "tokenStorageKey": token_key,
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
        body {{
          margin: 0;
          padding: 0;
          font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, sans-serif;
          background: transparent;
          color: #172D21;
        }}
        .gps-card {{
          background: #F4F9F5;
          border: 1px solid #CDE2D4;
          border-radius: 16px;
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
          background: #EAF7EE;
          color: #1B4332;
          padding: 4px 10px;
          border-radius: 999px;
          font-size: 11px;
          font-weight: 800;
          letter-spacing: 0.03em;
        }}
        .gps-badge.live {{
          background: #E8F5E9;
          color: #2E7D32;
          border: 1px solid #A5D6A7;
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
          color: #16382B;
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
          border-radius: 10px;
          padding: 8px 14px;
          font-size: 13px;
          font-weight: 700;
          cursor: pointer;
        }}
        .gps-btn-start {{
          background: linear-gradient(135deg, #1B4332 0%, #2D6A4F 100%);
          color: #FFFFFF;
        }}
        .gps-btn-stop {{
          background: #FFFFFF;
          color: #B71C1C;
          border: 1px solid #EF9A9A;
        }}
        .gps-btn:disabled {{
          opacity: 0.5;
          cursor: not-allowed;
        }}
        .gps-status {{
          margin-top: 10px;
          font-size: 12.5px;
          color: #355245;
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

          async function parseErrorDetail(resp) {{
            try {{
              const data = await resp.json();
              if (data && typeof data.detail === "string") return data.detail;
            }} catch (e) {{}}
            return "";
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
              setUi("Waiting for a fresh GPS session token. Click <b>Refresh GPS Token</b> below if this persists.", "LIVE GPS · AUTH WAIT", "warn");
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
                    const detail = await parseErrorDetail(resp);
                    awaitingTokenRefresh = true;
                    // Keep `sharing = true` and `timerId` alive so token refresh resumes automatically
                    if (detail.toLowerCase().includes("invalid")) {{
                      setUi(
                        "GPS API rejected the session token (" + detail + "). Click <b>Refresh GPS Token</b> below or verify the FastAPI backend on port 8001.",
                        "LIVE GPS · AUTH RETRY",
                        "warn"
                      );
                    }} else {{
                      setUi(
                        "Session token expired. Waiting for automatic token refresh (or click <b>Refresh GPS Token</b> below) — GPS sharing remains active.",
                        "LIVE GPS · REFRESHING",
                        "warn"
                      );
                    }}
                  }} else {{
                    setUi("GPS server returned HTTP " + resp.status + ". Will retry in 10 seconds.", "LIVE GPS · RETRYING", "err");
                  }}
                }} catch (err) {{
                  setUi("Cannot reach Live GPS API (" + CFG.apiUrl + "). Make sure FastAPI is running on port 8001.", "LIVE GPS · OFFLINE", "err");
                }} finally {{
                  inFlight = false;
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
              if (window.parent) {{
                window.parent.removeEventListener("wastedash-gps-token-updated", onTokenUpdated);
              }}
            }} catch (e) {{}}
          }}

          window.__wdCollectorGpsController = {{ destroy: cleanup }};

          startBtn.addEventListener("click", () => startSharing(false));
          stopBtn.addEventListener("click", () => {{
            stopSharing("Live GPS sharing stopped by collector.", true, false);
          }});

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
      so background token refreshes never remount the Leaflet map or duplicate intervals.
    - Displays collector marker when `has_location` is True (fresh <= 30s).
    - Shows waiting state when `has_location` is False.
    - Stops polling automatically if the pickup is completed/cancelled (HTTP 410) or unauthorized (403).
    """
    token = get_user_gps_token(user)
    if not token:
        st.info("Live GPS map is unavailable (API_AUTH_SECRET not configured).")
        return

    token_key = _token_storage_key("customer", pickup_id)
    _inject_token_into_browser(
        token_key=token_key,
        token=token,
        user_id=int(user["id"]),
        role=str(user["role"]),
        pickup_id=int(pickup_id),
    )

    api_url = f"{get_gps_api_base_url()}/api/v1/gps/pickup/{int(pickup_id)}"
    cfg = json.dumps(
        {
            "pickupId": int(pickup_id),
            "userId": int(user["id"]),
            "role": str(user["role"]),
            "apiUrl": api_url,
            "intervalMs": GPS_INTERVAL_MS,
            "tokenStorageKey": token_key,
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
        body {{
          margin: 0;
          padding: 0;
          font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, sans-serif;
          background: transparent;
          color: #172D21;
        }}
        .map-wrap {{
          background: #FFFFFF;
          border: 1px solid #CDE2D4;
          border-radius: 16px;
          padding: 12px 14px;
        }}
        .map-bar {{
          display: flex;
          justify-content: space-between;
          align-items: center;
          flex-wrap: wrap;
          gap: 8px;
          margin-bottom: 10px;
        }}
        .map-status {{
          font-size: 13px;
          font-weight: 600;
          color: #1B4332;
        }}
        .map-pill {{
          font-size: 11px;
          font-weight: 800;
          padding: 4px 10px;
          border-radius: 999px;
          background: #EAF7EE;
          color: #1B4332;
        }}
        .map-pill.wait {{
          background: #FFF8E1;
          color: #6D4C00;
        }}
        .map-pill.off {{
          background: #ECEFF1;
          color: #546E7A;
        }}
        #leafletMap {{
          width: 100%;
          height: 290px;
          border-radius: 12px;
          border: 1px solid #E3ECE5;
          display: none;
        }}
        #placeholder {{
          background: #F8FAF7;
          border: 1px dashed #CDE2D4;
          border-radius: 12px;
          padding: 28px 16px;
          text-align: center;
          color: #52796F;
          font-size: 13.5px;
        }}
      </style>
    </head>
    <body>
      <div class="map-wrap">
        <div class="map-bar">
          <div id="mapStatus" class="map-status">Checking live collector GPS for Pickup #{int(pickup_id)}...</div>
          <span id="mapPill" class="map-pill wait">POLLING · 10s</span>
        </div>
        <div id="placeholder">Waiting for your collector to start sharing live GPS...</div>
        <div id="leafletMap"></div>
      </div>

      <script>
        (function() {{
          const CFG = {cfg};
          const statusEl = document.getElementById("mapStatus");
          const pillEl = document.getElementById("mapPill");
          const mapDiv = document.getElementById("leafletMap");
          const placeholder = document.getElementById("placeholder");

          if (window.__wdCustomerMapController && typeof window.__wdCustomerMapController.destroy === "function") {{
            window.__wdCustomerMapController.destroy();
          }}

          let map = null;
          let marker = null;
          let timerId = null;
          let pollingActive = true;
          let inFlight = false;
          let awaitingTokenRefresh = false;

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

          function ensureMap(lat, lng) {{
            placeholder.style.display = "none";
            mapDiv.style.display = "block";
            if (!map) {{
              map = L.map("leafletMap").setView([lat, lng], 16);
              L.tileLayer("https://{{s}}.tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png", {{
                maxZoom: 19,
                attribution: "&copy; OpenStreetMap contributors",
              }}).addTo(map);
              marker = L.marker([lat, lng]).addTo(map);
              marker.bindPopup("<b>" + CFG.collectorName + "</b><br>Pickup #" + CFG.pickupId).openPopup();
              setTimeout(() => map.invalidateSize(), 150);
            }} else {{
              marker.setLatLng([lat, lng]);
              map.panTo([lat, lng], {{ animate: true }});
            }}
          }}

          function showPlaceholder(msg, pillText, pillClass) {{
            mapDiv.style.display = "none";
            placeholder.style.display = "block";
            placeholder.textContent = msg;
            statusEl.textContent = msg;
            pillEl.textContent = pillText;
            pillEl.className = "map-pill " + (pillClass || "wait");
          }}

          function stopPolling(clearToken) {{
            pollingActive = false;
            awaitingTokenRefresh = false;
            if (timerId !== null) {{
              clearInterval(timerId);
              timerId = null;
            }}
            if (clearToken === true) {{
              clearTokenState();
            }}
          }}

          async function parseErrorDetail(resp) {{
            try {{
              const data = await resp.json();
              if (data && typeof data.detail === "string") return data.detail;
            }} catch (e) {{}}
            return "";
          }}

          async function pollLocation() {{
            if (!pollingActive || inFlight) return;
            const liveToken = readLiveToken();
            if (!liveToken) {{
              awaitingTokenRefresh = true;
              showPlaceholder("Waiting for live GPS session token... Click Refresh GPS Token below if needed.", "AUTH WAIT", "wait");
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
                showPlaceholder("Pickup is no longer active. Live GPS tracking has ended.", "TRACKING ENDED", "off");
                return;
              }}
              if (resp.status === 403 || resp.status === 404) {{
                stopPolling(true);
                showPlaceholder("Live GPS tracking is not available for this pickup.", "UNAVAILABLE", "off");
                return;
              }}
              if (resp.status === 401) {{
                const detail = await parseErrorDetail(resp);
                awaitingTokenRefresh = true;
                // Keep polling interval alive so a refreshed token resumes tracking automatically
                if (detail.toLowerCase().includes("invalid")) {{
                  showPlaceholder(
                    "GPS API rejected the session token (" + detail + "). Click Refresh GPS Token below or check the FastAPI backend on port 8001.",
                    "AUTH RETRY",
                    "wait"
                  );
                }} else {{
                  showPlaceholder(
                    "Session token expired. Waiting for automatic refresh (or click Refresh GPS Token below)...",
                    "REFRESHING",
                    "wait"
                  );
                }}
                return;
              }}
              if (!resp.ok) {{
                showPlaceholder("Live tracking service returned HTTP " + resp.status + ". Retrying...", "RETRYING", "wait");
                return;
              }}

              awaitingTokenRefresh = false;
              const data = await resp.json();
              if (data.has_location && data.location) {{
                const loc = data.location;
                ensureMap(loc.latitude, loc.longitude);
                const age = Math.round(loc.age_seconds || 0);
                statusEl.textContent = CFG.collectorName + " · Live location updated " + age + "s ago (" + loc.latitude.toFixed(5) + ", " + loc.longitude.toFixed(5) + ")";
                pillEl.textContent = "LIVE · OSM";
                pillEl.className = "map-pill";
              }} else {{
                showPlaceholder("Waiting for collector's live GPS signal (auto-refreshes every 10s)...", "WAITING", "wait");
              }}
            }} catch (err) {{
              showPlaceholder("Live GPS service is offline (port 8001). Retrying every 10s...", "OFFLINE", "off");
            }} finally {{
              inFlight = false;
            }}
          }}

          function onTokenUpdated(evt) {{
            if (!evt || !evt.detail || evt.detail.key !== CFG.tokenStorageKey) return;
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
            try {{
              if (window.parent) {{
                window.parent.removeEventListener("wastedash-gps-token-updated", onTokenUpdated);
              }}
            }} catch (e) {{}}
          }}

          window.__wdCustomerMapController = {{ destroy: cleanup }};

          pollLocation();
          timerId = setInterval(pollLocation, CFG.intervalMs);

          window.addEventListener("pagehide", cleanup);
          window.addEventListener("beforeunload", cleanup);
        }})();
      </script>
    </body>
    </html>
    """
    components.html(html_code, height=370, scrolling=False)
    _render_gps_token_sync_fragment(user=user, pickup_id=pickup_id, role_scope="customer")
