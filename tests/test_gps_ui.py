"""Regression tests for GPS token caching and safe script rendering."""

import json
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch

_ROOT_DIR = Path(__file__).resolve().parent.parent
for _path in (str(_ROOT_DIR), str(_ROOT_DIR / "backend"), str(_ROOT_DIR / "frontend")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from frontend import gps_ui, styles


class TestGpsUiSafety(unittest.TestCase):
    def test_cached_token_uses_uid_claim(self):
        state = {
            "gps_api_token_uid": 42,
            "gps_api_token_role": "collector",
            "gps_api_token": "cached-token",
            "gps_api_token_ts": time.time(),
        }
        with patch.object(gps_ui.st, "session_state", state), \
             patch.object(gps_ui, "load_dotenv"), \
             patch.object(gps_ui, "get_token_refresh_interval_seconds", return_value=600), \
             patch.object(gps_ui, "_get_token_max_cached_age_seconds", return_value=3600), \
             patch.object(gps_ui.gps_api_auth, "decode_access_token", return_value={"uid": 42, "role": "collector"}), \
             patch.object(gps_ui.gps_api_auth, "create_access_token") as create_token:
            self.assertEqual(
                gps_ui.get_user_gps_token({"id": 42, "role": "collector"}),
                "cached-token",
            )
        create_token.assert_not_called()

    def test_customer_map_escapes_script_json_and_renders_live_location_card(self):
        collector_name = '</script><img src=x onerror="alert(1)">'
        render_map = getattr(gps_ui.render_customer_live_map, "__wrapped__", gps_ui.render_customer_live_map)
        with patch.object(gps_ui, "ensure_local_gps_api"), \
             patch.object(gps_ui, "get_user_gps_token", return_value="token"), \
             patch.object(gps_ui, "_inject_token_into_browser"), \
             patch.object(gps_ui, "_render_gps_token_sync_fragment"), \
             patch.object(gps_ui.components, "html") as render_html:
            render_map(
                pickup_id=10,
                user={"id": 5, "role": "customer"},
                collector_name=collector_name,
            )

        rendered = render_html.call_args.args[0]
        self.assertIn(r"\u003c/script>\u003cimg", rendered)
        self.assertNotIn(collector_name, rendered)
        self.assertIn("collectorNameEl.textContent = CFG.collectorName;", rendered)
        self.assertIn("L.divIcon({", rendered)
        self.assertIn('setPill("live", "Live")', rendered)
        self.assertIn("Recenter", rendered)
        self.assertIn("function showReconnecting()", rendered)
        self.assertIn("Last seen ", rendered)
        self.assertIn("function readLastLocation()", rendered)
        self.assertIn("new ResizeObserver(invalidateVisibleMap)", rendered)
        self.assertIn("map.invalidateSize()", rendered)
        self.assertIn("requestTokenRefresh()", rendered)
        self.assertIn("resp.status === 401", rendered)
        self.assertIn("pollLocation();", rendered)
        self.assertNotIn("Refresh GPS Token", rendered)
        self.assertNotIn("loc.latitude.toFixed(5)", rendered)
        self.assertNotIn("map.panTo(", rendered)
        self.assertFalse(hasattr(gps_ui.render_customer_live_map, "run_every"))

        cfg_text = rendered.split("const CFG = ", 1)[1].split(";", 1)[0]
        config = json.loads(cfg_text)
        self.assertEqual(config["collectorName"], collector_name)
        self.assertEqual(config["locationStorageKey"], "wastedash_gps_last_location_5_10")
        self.assertEqual(
            config["refreshButtonSelector"],
            ".st-key-gps_token_refresh_signal_customer_10 button",
        )

    def test_customer_map_renders_while_session_token_is_unavailable(self):
        render_map = gps_ui.render_customer_live_map
        with patch.object(gps_ui, "ensure_local_gps_api"), \
             patch.object(gps_ui, "get_user_gps_token", return_value=None), \
             patch.object(gps_ui, "_inject_token_into_browser") as inject_token, \
             patch.object(gps_ui, "_render_gps_token_sync_fragment"), \
             patch.object(gps_ui.components, "html") as render_html:
            render_map(pickup_id=10, user={"id": 5, "role": "customer"})

        inject_token.assert_not_called()
        self.assertIn("Waiting for collector location", render_html.call_args.args[0])
        self.assertIn("readLastLocation()", render_html.call_args.args[0])
        self.assertNotIn("Refresh GPS Token", render_html.call_args.args[0])

    def test_collector_broadcaster_sends_immediately_when_tab_becomes_visible(self):
        with patch.object(gps_ui, "ensure_local_gps_api"), \
             patch.object(gps_ui, "_is_pickup_active_for_collector", return_value=True), \
             patch.object(gps_ui, "get_user_gps_token", return_value="token"), \
             patch.object(gps_ui, "_inject_token_into_browser"), \
             patch.object(gps_ui, "_render_gps_token_sync_fragment"), \
             patch.object(gps_ui.components, "html") as render_html:
            gps_ui.render_collector_gps_broadcaster(
                pickup_id=10,
                user={"id": 5, "role": "collector"},
                booking={"id": 10, "status": "in_progress", "collector_id": 5},
            )

        rendered = render_html.call_args.args[0]
        self.assertIn('document.addEventListener("visibilitychange", onVisibilityChange)', rendered)
        self.assertIn('document.visibilityState === "visible" && sharing && !inFlight', rendered)
        self.assertIn("sendOnce();", rendered)
        self.assertIn('document.removeEventListener("visibilitychange", onVisibilityChange)', rendered)
        self.assertIn("requestTokenRefresh()", rendered)
        self.assertIn("resp.status === 401", rendered)
        self.assertIn("sendOnce();", rendered)
        self.assertNotIn("Refresh GPS Token", rendered)

    def test_hidden_refresh_signal_forces_token_rotation(self):
        render_refresh_fragment = getattr(
            gps_ui._render_gps_token_sync_fragment,
            "__wrapped__",
            gps_ui._render_gps_token_sync_fragment,
        )
        user = {"id": 5, "role": "customer"}
        with patch.object(gps_ui.st, "button", return_value=True) as button, \
             patch.object(gps_ui, "get_user_gps_token", return_value="fresh-token") as get_token, \
             patch.object(gps_ui, "_inject_token_into_browser") as inject_token:
            render_refresh_fragment(user=user, pickup_id=10, role_scope="customer")

        button.assert_called_once_with(" ", key="gps_token_refresh_signal_customer_10")
        get_token.assert_called_once_with(user, force_refresh=True)
        inject_token.assert_called_once()
        self.assertIn('class*="st-key-gps_token_refresh_signal_"', styles.CUSTOM_CSS)
        self.assertIn(':has(iframe[height="0"])', styles.CUSTOM_CSS)


if __name__ == "__main__":
    unittest.main()
