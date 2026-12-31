import base64
import html
import io
import json
import sys
from pathlib import Path

# Ensure project root, backend, and frontend directories are on sys.path.
_APP_DIR = Path(__file__).resolve().parent
_ROOT_DIR = _APP_DIR if (_APP_DIR / "backend").is_dir() else _APP_DIR.parent
_BACKEND_DIR = _ROOT_DIR / "backend"
_FRONTEND_DIR = _ROOT_DIR / "frontend"

for _p in (str(_ROOT_DIR), str(_BACKEND_DIR), str(_FRONTEND_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import streamlit as st
import streamlit.components.v1 as components
from datetime import datetime, date
from PIL import Image, UnidentifiedImageError
from backend import db
from backend import gemini_vision_service
from backend import quiz_service
from backend import inspection_service
from frontend import styles
from frontend.session_auth import (
    AUTH_COOKIE_NAME,
    SESSION_COOKIE_TTL_SECONDS,
    create_session_cookie_token,
    verify_session_cookie_token,
)
from frontend import gps_ui
from frontend import navigation_utils

# -----------------------------------------------------------------------------
# App Configuration & Theme Initialization
# -----------------------------------------------------------------------------
st.set_page_config(
    page_title="WasteDash — Waste, sorted. World, better.",
    layout="wide",
    initial_sidebar_state="collapsed"
)

# Initialize database schema, indexes, and demo seeds
db_connected = db.init_db()

# Helper for reliable HTML rendering without markdown code block indentation issues
def render_html(html_str):
    lines = [line.strip() for line in html_str.splitlines() if line.strip()]
    clean_html = "\n".join(lines)
    st.markdown(clean_html, unsafe_allow_html=True)


def _truck_data_uri():
    truck_asset = _ROOT_DIR / "wastedash_truck.svg"
    if not truck_asset.is_file():
        raise FileNotFoundError(f"WasteDash truck SVG not found: {truck_asset}")
    truck_base64 = base64.b64encode(truck_asset.read_bytes()).decode("ascii")
    return f"data:image/svg+xml;base64,{truck_base64}"


def render_hero(username):
    truck_uri = _truck_data_uri()
    escaped_username = html.escape(str(username))
    render_html(f"""
    <div class="customer-side-panel hero-panel">
        <div>
            <h1>Waste, sorted.<br>World, better.</h1>
            <p>Hi {escaped_username}, book your next doorstep pickup.</p>
        </div>
        <img class="customer-dashboard-truck" src="{truck_uri}" alt="WasteDash collection truck">
    </div>
    """)


def render_stats(stats):
    cards = "\n".join(
        f'<div class="customer-stat-card"><span>{html.escape(str(label))}</span>'
        f'<strong>{html.escape(str(value))}</strong></div>'
        for label, value in stats
    )
    render_html(f'<div class="customer-stat-grid">{cards}</div>')


def _format_booking_waste_items(booking):
    items = booking.get("waste_items")
    if isinstance(items, list) and items:
        formatted = [
            f"{str(item.get('waste_type') or '').strip()}: {str(item.get('quantity') or '').strip()}"
            for item in items
            if isinstance(item, dict)
        ]
        if formatted:
            return " · ".join(formatted)
    return f"{booking.get('waste_type') or 'Waste'}: {booking.get('quantity') or ''}"


# Inject modern Swiggy/Zomato inspired CSS and font styling
st.markdown(styles.CUSTOM_CSS, unsafe_allow_html=True)

if not db_connected:
    st.error(
        "**MongoDB Connection Notice**: Unable to connect to MongoDB Atlas.\n\n"
        "**To fix this in MongoDB Atlas:**\n"
        "1. Open [MongoDB Atlas Console](https://cloud.mongodb.com/).\n"
        "2. Go to **Security** → **Network Access**.\n"
        "3. Click **Add IP Address** and select **Allow Access From Anywhere (`0.0.0.0/0`)** or add your current IP.\n"
        "4. Wait ~1 minute for Atlas to deploy the change, then refresh this page."
    )

# -----------------------------------------------------------------------------
# Session State Setup
# -----------------------------------------------------------------------------
if "current_page" not in st.session_state:
    st.session_state.current_page = "Landing"
if "user_id" not in st.session_state:
    st.session_state.user_id = None
if "auth_role" not in st.session_state:
    st.session_state.auth_role = None
if "quiz_completed" not in st.session_state:
    st.session_state.quiz_completed = False
if "toast_msg" not in st.session_state:
    st.session_state.toast_msg = None


def _write_session_cookie(token):
    cookie_name = json.dumps(AUTH_COOKIE_NAME)
    cookie_value = json.dumps(token)
    components.html(
        f"""
        <script>
        const appWindow = window.parent;
        const secure = appWindow.location.protocol === "https:" ? "; Secure" : "";
        appWindow.document.cookie = {cookie_name} + "=" + {cookie_value}
            + "; Max-Age={SESSION_COOKIE_TTL_SECONDS}; Path=/; SameSite=Lax" + secure;
        </script>
        """,
        height=0,
    )


def _delete_session_cookie():
    cookie_name = json.dumps(AUTH_COOKIE_NAME)
    components.html(
        f"""
        <script>
        const appWindow = window.parent;
        const secure = appWindow.location.protocol === "https:" ? "; Secure" : "";
        appWindow.document.cookie = {cookie_name}
            + "=; Max-Age=0; Path=/; SameSite=Lax" + secure;
        </script>
        """,
        height=0,
    )


def _restore_session_from_cookie():
    if st.session_state.get("auth_cookie_checked"):
        return
    st.session_state.auth_cookie_checked = True
    if st.session_state.get("auth_cookie_logout_blocked"):
        return

    token = st.context.cookies.get(AUTH_COOKIE_NAME)
    if not token:
        st.session_state.current_page = "Auth"
        return

    user_id = verify_session_cookie_token(token)
    if user_id is None:
        _delete_session_cookie()
        st.session_state.current_page = "Auth"
        return
    if not db_connected:
        st.session_state.current_page = "Auth"
        return

    restored_user = db.get_user_by_id(user_id)
    if not restored_user:
        _delete_session_cookie()
        st.session_state.current_page = "Auth"
        return
    st.session_state.user_id = restored_user["id"]


def _start_user_session(user_id):
    try:
        token = create_session_cookie_token(user_id)
    except RuntimeError as exc:
        st.error(f"Sign-in could not be completed: {exc}")
        return False

    _write_session_cookie(token)
    st.session_state.auth_cookie_checked = True
    st.session_state.auth_cookie_logout_blocked = False
    st.session_state.user_id = user_id
    return True


_restore_session_from_cookie()

# Show any pending toast notification
if st.session_state.toast_msg:
    st.toast(st.session_state.toast_msg)
    st.session_state.toast_msg = None

def get_current_user():
    if not st.session_state.user_id:
        return None
    return db.get_user_by_id(st.session_state.user_id)

user = get_current_user()

def is_collector_user(u):
    """Account type is fixed at registration and cannot be switched."""
    if not u:
        return False
    return (u.get("role") == "collector") or bool(u.get("worker_enabled"))

_quiz_pass_run_cache = {}

def is_quiz_passed(u):
    """Checks whether user has passed their role-specific mandatory quiz (memoized per rerun)."""
    if not u:
        return False
    uid = u["id"]
    if st.session_state.get("quiz_completed", False) and str(st.session_state.get("user_id")) == str(uid):
        return True
    if uid in _quiz_pass_run_cache:
        return _quiz_pass_run_cache[uid]
    qtype = "collector" if is_collector_user(u) else "customer"
    passed = db.has_completed_quiz(uid, quiz_type=qtype)
    _quiz_pass_run_cache[uid] = passed
    if passed and str(st.session_state.get("user_id")) == str(uid):
        st.session_state.quiz_completed = True
    return passed


def _inspection_camera_open_key(bid, type_key):
    return f"insp_camera_open_{bid}_{type_key}"


def _close_collector_camera():
    owner = st.session_state.get("collector_camera_owner")
    if isinstance(owner, tuple) and len(owner) == 2:
        bid, type_key = owner
        st.session_state[_inspection_camera_open_key(bid, type_key)] = False
        nonce_key = f"insp_camera_nonce_{bid}_{type_key}"
        st.session_state[nonce_key] = st.session_state.get(nonce_key, 0) + 1
    st.session_state["collector_camera_owner"] = None


def _open_collector_camera(bid, type_key):
    _close_collector_camera()
    st.session_state[_inspection_camera_open_key(bid, type_key)] = True
    st.session_state["collector_camera_owner"] = (str(bid), type_key)


def _sync_collector_camera_page(page_name):
    previous_page = st.session_state.get("collector_camera_page")
    if previous_page is not None and previous_page != page_name:
        _close_collector_camera()
    st.session_state["collector_camera_page"] = page_name


def navigate_to(page_name):
    if st.session_state.get("current_page") != page_name:
        _close_collector_camera()
    st.session_state.current_page = page_name
    st.rerun()


_CUSTOMER_PAGE_BY_TAB = {
    "bookings": "CustomerBookings",
    "schedule": "CustomerSchedule",
    "rewards": "CustomerRewards",
    "violations": "CustomerViolations",
}
_CUSTOMER_TAB_BY_PAGE = {
    page_name: tab_name for tab_name, page_name in _CUSTOMER_PAGE_BY_TAB.items()
}
_CUSTOMER_HOME_PAGE = "CustomerHome"
_CUSTOMER_TAB_BY_PAGE[_CUSTOMER_HOME_PAGE] = "bookings"
_COLLECTOR_PAGE_BY_TAB = {
    "open": "CollectorOpen",
    "active": "CollectorActive",
    "completed": "CollectorCompleted",
    "inspections": "CollectorInspections",
}
_COLLECTOR_TAB_BY_PAGE = {
    page_name: tab_name for tab_name, page_name in _COLLECTOR_PAGE_BY_TAB.items()
}
_CUSTOMER_DASHBOARD_PAGES = {
    "CustomerDashboard",
    _CUSTOMER_HOME_PAGE,
    *_CUSTOMER_PAGE_BY_TAB.values(),
}
_COLLECTOR_DASHBOARD_PAGES = {"CollectorDashboard", *_COLLECTOR_PAGE_BY_TAB.values()}


def _set_page(page_name):
    """Navigate in a button callback, before Streamlit begins its rerun."""
    if st.session_state.get("current_page") != page_name:
        _close_collector_camera()
    st.session_state.current_page = page_name


def _waste_row_category_key(form_nonce, row_id):
    return f"bk_waste_{form_nonce}" if row_id == 0 else f"bk_waste_row_{form_nonce}_{row_id}"


def _waste_row_quantity_key(form_nonce, row_id):
    return f"bk_qty_{form_nonce}" if row_id == 0 else f"bk_qty_row_{form_nonce}_{row_id}"


def _add_waste_type_row(form_nonce):
    rows_key = f"bk_waste_row_ids_{form_nonce}"
    row_ids = list(st.session_state.get(rows_key, [0]))
    if len(row_ids) >= 3:
        return
    next_id_key = f"bk_next_waste_row_{form_nonce}"
    next_id = int(st.session_state.get(next_id_key, 1))
    row_ids.append(next_id)
    st.session_state[rows_key] = row_ids
    st.session_state[next_id_key] = next_id + 1


def _remove_waste_type_row(form_nonce, row_id):
    rows_key = f"bk_waste_row_ids_{form_nonce}"
    row_ids = list(st.session_state.get(rows_key, [0]))
    if row_id == 0 or row_id not in row_ids:
        return
    row_ids.remove(row_id)
    st.session_state[rows_key] = row_ids
    st.session_state.pop(_waste_row_category_key(form_nonce, row_id), None)
    st.session_state.pop(_waste_row_quantity_key(form_nonce, row_id), None)


def _open_auth_page():
    st.session_state.auth_role = None
    st.session_state.current_page = "Auth"


def _set_auth_role(role):
    st.session_state.auth_role = role


def _clear_quiz_ui_state():
    for key in ("ai_quiz_id", "ai_quiz_answers", "ai_quiz_index", "ai_quiz_state", "ai_quiz_state_uid"):
        st.session_state.pop(key, None)


def logout():
    _close_collector_camera()
    st.session_state.user_id = None
    st.session_state.auth_cookie_checked = True
    st.session_state.auth_cookie_logout_blocked = True
    _delete_session_cookie()
    st.session_state.current_page = "Landing"
    st.session_state.quiz_completed = False
    _clear_quiz_ui_state()
    gps_ui.clear_gps_session_state()
    st.session_state.pop("collector_inspection_photos", None)
    st.session_state.pop("collector_inspection_results", None)
    st.session_state.pop("booking_form_nonce", None)
    st.session_state.pop("segregation_notice_dismissed", None)
    st.session_state.pop("segregation_notice_scope", None)
    st.session_state.auth_role = None
    st.session_state.toast_msg = "You have been logged out"
    st.rerun()

# -----------------------------------------------------------------------------
# Top Navigation Bar (Header)
# -----------------------------------------------------------------------------
def render_navbar():
    is_collector = bool(user and is_collector_user(user))
    quiz_passed = bool(user and is_quiz_passed(user))
    if is_collector and quiz_passed:
        return

    current_page = st.session_state.get("current_page", "Landing")
    if (
        user is not None
        and not is_collector
        and quiz_passed
        and (
            current_page in {"Landing", "Auth", "CustomerDashboard"}
            or current_page in _COLLECTOR_DASHBOARD_PAGES
        )
    ):
        current_page = _CUSTOMER_HOME_PAGE
    active_customer_tab = _CUSTOMER_TAB_BY_PAGE.get(current_page, "bookings")

    with st.container(key="wastedash_nav"):
        nav_brand, nav_links = st.columns([0.75, 2.8], vertical_alignment="center")
        with nav_brand:
            render_html('<div class="wastedash-brand">WasteDash</div>')

        with nav_links:
            if user is None:
                home_col, auth_col = st.columns([1, 1.5], vertical_alignment="center")
                with home_col:
                    st.button(
                        "Home",
                        key="nav_home",
                        type="primary" if st.session_state.get("current_page") == "Landing" else "secondary",
                        use_container_width=True,
                        on_click=_set_page,
                        args=("Landing",),
                    )
                with auth_col:
                    st.button(
                        "Log In / Register",
                        key="nav_auth",
                        type="secondary",
                        use_container_width=True,
                        on_click=_open_auth_page,
                    )
            elif is_collector:
                quiz_col, logout_col = st.columns([1.5, 0.8], vertical_alignment="center")
                with quiz_col:
                    st.button(
                        "Mandatory Quiz",
                        key="nav_collector_quiz",
                        type="primary",
                        use_container_width=True,
                        on_click=_set_page,
                        args=("Tutorial",),
                    )
                with logout_col:
                    if st.button("Logout", key="nav_logout", use_container_width=True):
                        logout()
            elif quiz_passed:
                customer_nav_labels = ("Home", "Book", "Rewards", "Violations", "Logout")
                nav_columns = st.columns(
                    [len(label) + 4 for label in customer_nav_labels],
                    vertical_alignment="center",
                )
                with nav_columns[0]:
                    st.button(
                        "Home",
                        key="nav_home",
                        type="primary" if active_customer_tab == "bookings" else "secondary",
                        use_container_width=True,
                        on_click=_set_page,
                        args=(_CUSTOMER_HOME_PAGE,),
                    )
                with nav_columns[1]:
                    st.button(
                        "Book",
                        key="nav_customer_book",
                        type="primary" if active_customer_tab == "schedule" else "secondary",
                        use_container_width=True,
                        on_click=_set_page,
                        args=(_CUSTOMER_PAGE_BY_TAB["schedule"],),
                    )
                with nav_columns[2]:
                    st.button(
                        "Rewards",
                        key="nav_rewards",
                        type="primary" if active_customer_tab == "rewards" else "secondary",
                        use_container_width=True,
                        on_click=_set_page,
                        args=(_CUSTOMER_PAGE_BY_TAB["rewards"],),
                    )
                with nav_columns[3]:
                    st.button(
                        "Violations",
                        key="nav_violations",
                        type="primary" if active_customer_tab == "violations" else "secondary",
                        use_container_width=True,
                        on_click=_set_page,
                        args=(_CUSTOMER_PAGE_BY_TAB["violations"],),
                    )
                with nav_columns[4]:
                    if st.button("Logout", key="nav_logout", use_container_width=True):
                        logout()
            else:
                quiz_col, logout_col = st.columns([1.5, 0.8], vertical_alignment="center")
                with quiz_col:
                    st.button(
                        "Mandatory Quiz",
                        key="nav_customer_quiz",
                        type="primary",
                        use_container_width=True,
                        on_click=_set_page,
                        args=("Tutorial",),
                    )
                with logout_col:
                    if st.button("Logout", key="nav_logout", use_container_width=True):
                        logout()

render_navbar()

# -----------------------------------------------------------------------------
# PAGE 1: Landing Page (Homepage)
# -----------------------------------------------------------------------------
def render_landing_page():
    # 1. Hero Section: Headline, CTAs on left, Illustration on right
    hero_left, hero_right = st.columns([1.15, 0.85], gap="large", vertical_alignment="center")

    with hero_left:
        render_html("""
        <div style="background: #0F291E; border-radius: 12px; padding: 2.25rem 2rem; color: white; border: 1px solid #1E3D30; margin-bottom: 1rem; box-shadow: 0 1px 3px rgba(0,0,0,0.06);">
            <div class="hero-badge">
                <span style="display:inline-block; width:6px; height:6px; border-radius:50%; background:#4ADE80;"></span>
                NEIGHBOURHOOD WASTE MANAGEMENT
            </div>
            <div class="hero-title" style="margin: 0.5rem 0 0.75rem 0; font-size: clamp(1.9rem, 3.2vw, 2.5rem);">
                Waste, sorted.<br><span style="color: #86EFAC;">World, better.</span>
            </div>
            <div class="hero-subtitle" style="font-size: 0.95rem; line-height: 1.55; margin-bottom: 0;">
                Schedule on-demand doorstep collection for segregated wet, dry, and sanitary waste. Track verified recycling in real time.
            </div>
        </div>
        """)

        render_html("<div style='height: 0.8rem;'></div>")
        b_col1, b_col2 = st.columns(2)
        with b_col1:
            if st.button("Book a Pickup", key="hero_book", type="primary", use_container_width=True):
                if user is None:
                    st.session_state.auth_role = "customer"
                    st.session_state.toast_msg = "Please log in or sign up to schedule your pickup"
                    navigate_to("Auth")
                elif is_collector_user(user):
                    st.session_state.toast_msg = "You are signed in as a Collector Partner"
                    navigate_to("CollectorDashboard")
                else:
                    if not is_quiz_passed(user):
                        st.session_state.toast_msg = "Please complete the mandatory quiz first"
                        navigate_to("Tutorial")
                    else:
                        navigate_to("CustomerDashboard")
        with b_col2:
            if st.button("Become a Collector", key="hero_collect", type="secondary", use_container_width=True):
                if user is None:
                    st.session_state.auth_role = "collector"
                    st.session_state.toast_msg = "Join WasteDash as a Collection Partner"
                    navigate_to("Auth")
                elif is_collector_user(user):
                    navigate_to("CollectorDashboard")
                else:
                    st.warning("Each account has a fixed role. You are signed in as a Customer. To collect waste, please register a separate Collector account.")
        render_html("<div style='height: 0.6rem;'></div>")

        # Key Features Row
        render_html("""
        <div class="hero-features" style="margin-top: 1rem; background: #FFFFFF; border-radius: 10px; padding: 0.85rem 1.25rem; border: 1px solid #E2E8F0; box-shadow: 0 1px 2px rgba(0, 0, 0, 0.03);">
            <div style="display: flex; gap: 16px; flex-wrap: wrap;">
                <div style="display: flex; align-items: center; gap: 6px; color: #166534; font-size: 0.825rem; font-weight: 600;">
                    <span style="display:inline-block; width:6px; height:6px; border-radius:50%; background:#166534;"></span> 30-Min Window Pickups
                </div>
                <div style="display: flex; align-items: center; gap: 6px; color: #166534; font-size: 0.825rem; font-weight: 600;">
                    <span style="display:inline-block; width:6px; height:6px; border-radius:50%; background:#166534;"></span> 100% Landfill Diversion
                </div>
                <div style="display: flex; align-items: center; gap: 6px; color: #166534; font-size: 0.825rem; font-weight: 600;">
                    <span style="display:inline-block; width:6px; height:6px; border-radius:50%; background:#166534;"></span> Flexible Partner Earnings
                </div>
            </div>
        </div>
        """)

    with hero_right:
        render_html("""
        <div style="background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 12px; padding: 1.25rem; box-shadow: 0 1px 3px rgba(0, 0, 0, 0.04); text-align: center;">
        """ + styles.SVG_HERO_ILLUSTRATION + """
            <div style="display: flex; justify-content: center; gap: 16px; margin-top: 10px; font-size: 0.8rem; font-weight: 600; color: #475569;">
                <span>Wet Organics</span>
                <span>Dry Recyclables</span>
                <span>Sanitary Waste</span>
            </div>
        </div>
        """)

    render_html("<div style='height: 2.8rem;'></div>")

    # 2. Three Colorful Waste Category Cards
    render_html("""
    <div style="text-align: center; max-width: 680px; margin: 0 auto 2.2rem auto;">
        <span class="category-badge wet" style="background:#EAF7EE; color:#1B4332; font-size:0.8rem; padding:0.4rem 1rem;">SOURCE SEGREGATION</span>
        <h2 style="font-size: 2.1rem; color: #16382B; margin: 0.4rem 0 0.6rem 0;">Three Waste Streams. Zero Confusion.</h2>
        <p style="color: #52796F; font-size: 1.02rem; line-height: 1.5;">Segregating at source protects sanitation workers, enables recycling, and creates nutrient-rich compost.</p>
    </div>
    """)

    w1, w2, w3 = st.columns(3, gap="medium")

    with w1:
        render_html(f"""
        <div class="eco-card waste-card-wet">
            <div class="waste-card-icon wet">{styles.SVG_WET_ICON.strip()}</div>
            <span class="category-badge wet">BIODEGRADABLE</span>
            <h3 style="color: #1B4332; margin: 0.2rem 0 0.6rem 0; font-size: 1.45rem;">Wet Waste</h3>
            <p style="color: #4A6356; font-size: 0.92rem; line-height: 1.5; margin-bottom: 1rem;">
                Food scraps, fruit and vegetable peels, cooked meal leftovers, coffee grounds, eggshells, and garden trimmings.
            </p>
            <div style="background: #EAF7EE; border-radius: 12px; padding: 0.7rem 0.9rem; font-size: 0.82rem; color: #1B4332; font-weight: 600;">
                Destination: Turned into organic soil compost & bio-gas
            </div>
        </div>
        """)

    with w2:
        render_html(f"""
        <div class="eco-card waste-card-dry">
            <div class="waste-card-icon dry">{styles.SVG_DRY_ICON.strip()}</div>
            <span class="category-badge dry">RECYCLABLE</span>
            <h3 style="color: #0D47A1; margin: 0.2rem 0 0.6rem 0; font-size: 1.45rem;">Dry Waste</h3>
            <p style="color: #3F5E72; font-size: 0.92rem; line-height: 1.5; margin-bottom: 1rem;">
                Clean cardboard delivery boxes, shredded paper, plastic beverage bottles, aluminum cans, glass jars, and containers.
            </p>
            <div style="background: #E1F5FE; border-radius: 12px; padding: 0.7rem 0.9rem; font-size: 0.82rem; color: #0277BD; font-weight: 600;">
                Destination: Upcycled into raw materials for manufacturing
            </div>
        </div>
        """)

    with w3:
        render_html(f"""
        <div class="eco-card waste-card-sanitary">
            <div class="waste-card-icon sanitary">{styles.SVG_SANITARY_ICON.strip()}</div>
            <span class="category-badge sanitary">SAFE DISPOSAL</span>
            <h3 style="color: #BF360C; margin: 0.2rem 0 0.6rem 0; font-size: 1.45rem;">Sanitary Waste</h3>
            <p style="color: #6E4F47; font-size: 0.92rem; line-height: 1.5; margin-bottom: 1rem;">
                Used sanitary napkins, baby and adult diapers, hygiene wipes, grooming cotton, and bandages. Securely wrapped in paper.
            </p>
            <div style="background: #FBE9E7; border-radius: 12px; padding: 0.7rem 0.9rem; font-size: 0.82rem; color: #C62828; font-weight: 600;">
                Destination: High-temperature medical incineration
            </div>
        </div>
        """)

    render_html("<div style='height: 3rem;'></div>")

    # 3. Simple Three-Step Section: Sort -> Book -> Collected
    render_html("""
    <div style="text-align: center; max-width: 640px; margin: 0 auto 2.2rem auto;">
        <span class="category-badge wet" style="background:#EAF7EE; color:#1B4332; font-size:0.8rem; padding:0.4rem 1rem;">HOW IT WORKS</span>
        <h2 style="font-size: 2.1rem; color: #16382B; margin: 0.4rem 0 0.6rem 0;">Sort Your Waste &rarr; Book a Slot &rarr; Get It Collected</h2>
        <p style="color: #52796F; font-size: 1.02rem;">Simple, predictable garbage pickups modeled after top on-demand delivery apps.</p>
    </div>
    """)

    s1, s2, s3 = st.columns(3, gap="medium")

    with s1:
        render_html("""
        <div class="eco-card">
            <div class="step-number">01</div>
            <h3 style="color: #16382B; font-size: 1.35rem; margin-bottom: 0.6rem;">Sort Your Waste</h3>
            <p style="color: #52796F; font-size: 0.93rem; line-height: 1.55;">
                Keep kitchen organics in a green bin, rinsed recyclables dry in a carton, and wrap sanitary waste in paper with a red mark.
            </p>
        </div>
        """)

    with s2:
        render_html("""
        <div class="eco-card">
            <div class="step-number">02</div>
            <h3 style="color: #16382B; font-size: 1.35rem; margin-bottom: 0.6rem;">Book a Slot</h3>
            <p style="color: #52796F; font-size: 0.93rem; line-height: 1.55;">
                Pick your preferred day and 2-hour window. Enter your doorstep address and specific notes like gate code or flat number.
            </p>
        </div>
        """)

    with s3:
        render_html("""
        <div class="eco-card">
            <div class="step-number">03</div>
            <h3 style="color: #16382B; font-size: 1.35rem; margin-bottom: 0.6rem;">Get It Collected</h3>
            <p style="color: #52796F; font-size: 0.93rem; line-height: 1.55;">
                A verified collection partner in your neighborhood accepts your request, picks up your segregated bins, and updates the tracker.
            </p>
        </div>
        """)

    render_html("<div style='height: 3rem;'></div>")

    # 4. Collector / Partner Section (Earn by Collecting Part-Time)
    col_banner_left, col_banner_right = st.columns([1.3, 0.7], gap="large")

    with col_banner_left:
        render_html("""
        <div style="background: #0F291E; border-radius: 12px; padding: 2rem 2.25rem; color: white; border: 1px solid #1E3D30; box-shadow: 0 1px 3px rgba(0,0,0,0.06);">
            <span style="background: rgba(255, 255, 255, 0.08); padding: 0.25rem 0.75rem; border-radius: 6px; font-size: 0.72rem; font-weight: 600; color: #86EFAC; text-transform: uppercase; letter-spacing: 0.04em;">
                PARTNER OPPORTUNITY
            </span>
            <h2 style="color: white; font-size: 1.85rem; font-weight: 700; letter-spacing: -0.02em; margin: 0.85rem 0 0.6rem 0;">Earn by Collecting Waste in Your Area</h2>
            <p style="color: #CBD5E1; font-size: 0.95rem; line-height: 1.55; margin-bottom: 1.25rem;">
                Turn your free hours into supplemental income while keeping your locality spotless. Pick up sorted waste requests on your own schedule with zero minimum commitments.
            </p>
            <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-bottom: 1.25rem;">
                <div style="background: rgba(255, 255, 255, 0.06); border-radius: 8px; padding: 0.85rem 1rem; border: 1px solid rgba(255, 255, 255, 0.1);">
                    <div style="font-size: 1.25rem; font-weight: 700; color: #86EFAC;">INR 60 - 120</div>
                    <div style="font-size: 0.78rem; color: #CBD5E1;">Estimated payout per pickup trip</div>
                </div>
                <div style="background: rgba(255, 255, 255, 0.06); border-radius: 8px; padding: 0.85rem 1rem; border: 1px solid rgba(255, 255, 255, 0.1);">
                    <div style="font-size: 1.25rem; font-weight: 700; color: #86EFAC;">Flexible Hours</div>
                    <div style="font-size: 0.78rem; color: #CBD5E1;">Accept jobs only when you are online</div>
                </div>
            </div>
        </div>
        """)

        render_html("<div style='height: 0.8rem;'></div>")
        if st.button("Register as a Collector Partner", key="earn_btn", type="primary", use_container_width=True):
            if user is None:
                st.session_state.auth_role = "collector"
                navigate_to("Auth")
            elif is_collector_user(user):
                navigate_to("CollectorDashboard")
            else:
                st.warning("You are signed in as a Customer. Accounts have fixed roles. To collect waste, please register a separate Collector account.")
        render_html("<div style='height: 0.6rem;'></div>")

    with col_banner_right:
        render_html("""
        <div class="eco-card" style="height: 100%;">
            <h4 style="color: #16382B; margin-top: 0; font-size: 1.25rem;">Why Partners Love WasteDash</h4>
            <div style="margin-top: 1rem; display: flex; flex-direction: column; gap: 16px;">
                <div style="display: flex; gap: 12px; align-items: flex-start;">
                    <div style="background: #E8F5E9; border-radius: 8px; padding: 4px 10px; font-weight: 800; color: #2D6A4F; font-size: 0.9rem;">01</div>
                    <div>
                        <b style="color: #1B4332; font-size: 0.95rem;">App-Based Task Queue</b>
                        <div style="color: #557063; font-size: 0.85rem;">View address, distance, and waste type before accepting.</div>
                    </div>
                </div>
                <div style="display: flex; gap: 12px; align-items: flex-start;">
                    <div style="background: #E1F5FE; border-radius: 8px; padding: 4px 10px; font-weight: 800; color: #0277BD; font-size: 0.9rem;">02</div>
                    <div>
                        <b style="color: #1B4332; font-size: 0.95rem;">Pre-Sorted Waste Only</b>
                        <div style="color: #557063; font-size: 0.85rem;">Customers take our quiz so waste is ready for easy handling.</div>
                    </div>
                </div>
                <div style="display: flex; gap: 12px; align-items: flex-start;">
                    <div style="background: #FFF3E0; border-radius: 8px; padding: 4px 10px; font-weight: 800; color: #E65100; font-size: 0.9rem;">03</div>
                    <div>
                        <b style="color: #1B4332; font-size: 0.95rem;">Community Recognition</b>
                        <div style="color: #557063; font-size: 0.85rem;">Be the local green champion for your street and neighborhood.</div>
                    </div>
                </div>
            </div>
        </div>
        """)

    # 5. Polished Footer
    render_html("""
    <div class="wastedash-footer">
        <div style="display: grid; grid-template-columns: 2fr 1fr 1fr 1fr; gap: 30px; margin-bottom: 2rem;">
            <div>
                <div style="display: flex; align-items: center; gap: 10px; margin-bottom: 0.8rem;">
                    <span style="font-family: 'Inter', sans-serif; font-size: 1.45rem; font-weight: 700; letter-spacing: -0.025em; color: #FFFFFF;">WasteDash</span>
                </div>
                <p style="color: #94A3B8; font-size: 0.875rem; line-height: 1.55; max-width: 320px;">
                    WasteDash connects households with local waste collection partners to make segregated doorstep garbage collection effortless and rewarding.
                </p>
                <div style="color: #86EFAC; font-size: 0.8rem; font-weight: 600; margin-top: 0.8rem;">
                    Waste, sorted. World, better.
                </div>
            </div>
            <div>
                <div class="footer-col-title">Navigation</div>
                <div style="margin-bottom: 0.5rem;"><a class="footer-link" href="#home">Home</a></div>
                <div style="margin-bottom: 0.5rem;"><a class="footer-link" href="#book">Book Pickup</a></div>
            </div>
            <div>
                <div class="footer-col-title">Waste Guidelines</div>
                <div style="margin-bottom: 0.5rem;"><a class="footer-link" href="#wet">Wet Biodegradable</a></div>
                <div style="margin-bottom: 0.5rem;"><a class="footer-link" href="#dry">Dry Recyclables</a></div>
                <div style="margin-bottom: 0.5rem;"><a class="footer-link" href="#sanitary">Sanitary Hygiene</a></div>
                <div style="margin-bottom: 0.5rem;"><a class="footer-link" href="#hazardous">Hazardous / E-Waste</a></div>
            </div>
            <div>
                <div class="footer-col-title">Community</div>
                <div style="margin-bottom: 0.5rem;"><a class="footer-link" href="#collector">Collector Program</a></div>
                <div style="margin-bottom: 0.5rem;"><a class="footer-link" href="#safety">Partner Safety Kit</a></div>
                <div style="margin-bottom: 0.5rem;"><a class="footer-link" href="#faq">Frequently Asked Questions</a></div>
                <div style="margin-bottom: 0.5rem;"><a class="footer-link" href="#contact">Contact Support</a></div>
            </div>
        </div>
        <div style="border-top: 1px solid rgba(255,255,255,0.12); padding-top: 1.5rem; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; color: #8BAF9A; font-size: 0.85rem;">
            <div>&copy; 2026 WasteDash Technologies. All rights reserved. Built with Python &amp; Streamlit.</div>
            <div style="display: flex; gap: 18px;">
                <span>Privacy Policy</span>
                <span>Terms of Service</span>
                <span>Responsible Sorting Pledge</span>
            </div>
        </div>
    </div>
    """)

# -----------------------------------------------------------------------------
# PAGE 2: Dedicated Authentication Screen (Login / Register)
# -----------------------------------------------------------------------------
def render_auth_page():
    role = st.session_state.get("auth_role")

    # Step 1: Role selection screen (Customer vs Collector)
    if role not in ("customer", "collector"):
        render_html("""
        <div style="max-width: 600px; margin: 2rem auto 1.75rem auto; text-align: center;">
            <span class="category-badge wet" style="background:#EAF7EE; color:#1B4332; margin-bottom: 0.75rem; display: inline-block;">CHOOSE ACCOUNT TYPE</span>
            <h2 style="font-size: 2rem; color: #16382B; margin: 0.4rem 0 0.5rem 0; letter-spacing: -0.025em;">Continue as Customer or Collector</h2>
            <p style="color: #52796F; font-size: 0.95rem; line-height: 1.6; max-width: 480px; margin: 0 auto;">
                Customer and Collector accounts are separate and fixed at registration. Select how you want to use WasteDash.
            </p>
        </div>
        """)

        _, role_col1, role_col2, _ = st.columns([0.12, 0.38, 0.38, 0.12], gap="medium")
        with role_col1:
            render_html("""
            <div class="role-selection-card role-selection-card-customer">
                <span class="role-badge role-badge-customer" style="display:inline-block; margin-bottom: 0.65rem;">HOUSEHOLD / RESIDENT</span>
                <h3 style="color: #16382B; margin: 0 0 0.45rem 0; font-size: 1.3rem;">Customer</h3>
                <p style="color: #52796F; font-size: 0.875rem; line-height: 1.55; margin: 0;">
                    Schedule doorstep waste pickups, track live collection status, and keep your neighborhood clean.
                </p>
            </div>
            """)
            st.button("Continue as Customer →", key="choose_role_customer", type="primary", use_container_width=True, on_click=_set_auth_role, args=("customer",))

        with role_col2:
            render_html("""
            <div class="role-selection-card role-selection-card-collector">
                <span class="role-badge role-badge-collector" style="display:inline-block; margin-bottom: 0.65rem;">COLLECTION PARTNER</span>
                <h3 style="color: #16382B; margin: 0 0 0.45rem 0; font-size: 1.3rem;">Collector</h3>
                <p style="color: #52796F; font-size: 0.875rem; line-height: 1.55; margin: 0;">
                    Accept neighborhood pickup requests, verify waste segregation at the doorstep, and earn per trip.
                </p>
            </div>
            """)
            st.button("Continue as Collector →", key="choose_role_collector", type="primary", use_container_width=True, on_click=_set_auth_role, args=("collector",))

        render_html("<div style='height: 1.5rem;'></div>")
        _, back_c, _ = st.columns([0.35, 0.3, 0.35])
        with back_c:
            if st.button("← Return to Homepage", key="role_back_home_btn", use_container_width=True):
                navigate_to("Landing")
        return

    # Step 2: Dedicated Login / Sign Up screen for the chosen role
    role_name = "Collector" if role == "collector" else "Customer"
    badge_text = "COLLECTOR PORTAL" if role == "collector" else "CUSTOMER PORTAL"
    subtitle = (
        "Log in or create a Collection Partner account to accept neighborhood pickups."
        if role == "collector"
        else "Log in or create a Customer account to schedule doorstep waste pickups."
    )

    render_html(f"""
    <div style="max-width: 520px; margin: 1.75rem auto 0.5rem auto; text-align: center;">
        <span class="category-badge wet" style="background:#EAF7EE; color:#1B4332; display:inline-block; margin-bottom: 0.6rem;">{badge_text}</span>
        <h2 style="font-size: 1.9rem; color: #16382B; margin: 0 0 0.4rem 0; letter-spacing: -0.025em;">{role_name} Access</h2>
        <p style="color: #52796F; font-size: 0.92rem; line-height: 1.6;">{subtitle}</p>
    </div>
    """)

    _, auth_col2, _ = st.columns([1, 1.15, 1])
    with auth_col2:
        # Back button: clean secondary button spanning container, no truncation
        st.button("← Back to role selection", key="auth_change_role_btn", use_container_width=True, on_click=_set_auth_role, args=(None,))

        tab_login, tab_signup = st.tabs([f"{role_name} Log In", f"Create {role_name} Account"])

        with tab_login:
            render_html("<div style='height: 0.5rem;'></div>")
            with st.form(f"login_form_{role}"):
                contact = st.text_input("Email or Phone Number", placeholder="e.g. rahul@wastedash.in or +91 9876543210")
                password = st.text_input("Password", type="password", placeholder="Enter your account password")
                submitted = st.form_submit_button(f"Sign In as {role_name}", type="primary", use_container_width=True)

            if submitted:
                if not contact.strip() or not password:
                    st.error("Please enter both your email/phone and password.")
                else:
                    found = db.get_user_by_contact(contact)
                    if not (found and db.verify_password(password, found["password_hash"])):
                        st.error("Invalid credentials. Please verify your email/phone and password.")
                    elif found["role"] != role:
                        other = "Collector" if found["role"] == "collector" else "Customer"
                        st.error(f"This is a {other} account. Please use the {other} Login option instead.")
                    elif _start_user_session(found["id"]):
                        st.session_state.toast_msg = f"Welcome back, {found['name']}"
                        if is_quiz_passed(found):
                            if is_collector_user(found):
                                navigate_to("CollectorDashboard")
                            else:
                                navigate_to("CustomerDashboard")
                        else:
                            if is_collector_user(found):
                                st.session_state.toast_msg = "Please complete the mandatory Collector Onboarding Quiz first."
                            else:
                                st.session_state.toast_msg = "Please complete the mandatory quiz to activate your booking privileges"
                            navigate_to("Tutorial")

        with tab_signup:
            render_html("<div style='height: 0.5rem;'></div>")
            with st.form(f"signup_form_{role}"):
                new_name = st.text_input("Full Name", placeholder="e.g. Ananya Rao")
                new_contact = st.text_input("Email Address", placeholder="e.g. ananya@example.com")
                new_phone = st.text_input("Phone Number", placeholder="e.g. +91 9876543210")
                new_pass = st.text_input("Create Password (min. 8 characters)", type="password")
                new_pass_confirm = st.text_input("Confirm Password", type="password")
                render_html("<div style='height: 0.2rem;'></div>")
                signup_submit = st.form_submit_button(f"Create My {role_name} Account", type="primary", use_container_width=True)

            if signup_submit:
                phone_digits = "".join(ch for ch in new_phone if ch.isdigit())
                if not new_name.strip() or not new_contact.strip() or not new_phone.strip() or not new_pass:
                    st.error("Please fill in all required fields, including your phone number.")
                elif len(phone_digits) < 10 or len(phone_digits) > 15:
                    st.error("Please enter a valid phone number (10–15 digits).")
                elif len(new_pass) < 8:
                    st.error("Password must be at least 8 characters long.")
                elif new_pass != new_pass_confirm:
                    st.error("Passwords do not match. Please re-type.")
                else:
                    existing = db.get_user_by_contact(new_contact) or db.get_user_by_contact(new_phone)
                    if existing:
                        st.error("An account with this email or phone number already exists.")
                    else:
                        user_id = db.create_user(
                            name=new_name,
                            contact=new_contact,
                            password=new_pass,
                            role=role,
                            worker_enabled=1 if role == "collector" else 0,
                            phone=new_phone.strip(),
                        )
                        if _start_user_session(user_id):
                            st.session_state.quiz_completed = False
                            _clear_quiz_ui_state()
                            if role == "collector":
                                st.session_state.toast_msg = "Welcome! Please pass the mandatory Collector Onboarding Quiz to start accepting jobs."
                            else:
                                # Generate and persist the customer's personalized 5-question AI quiz
                                # (falls back cleanly if Groq is unavailable so registration always succeeds)
                                try:
                                    quiz_service.generate_quiz_for_customer(user_id)
                                except Exception:
                                    pass
                                st.session_state.toast_msg = "Welcome! Please pass the mandatory 5-question quiz (4/5+) to unlock collection bookings."
                            navigate_to("Tutorial")

        render_html("<div style='height: 1.5rem;'></div>")
        _, home_c, _ = st.columns([1, 2, 1])
        with home_c:
            if st.button("← Return to Homepage", key="back_home_btn", use_container_width=True):
                navigate_to("Landing")

# -----------------------------------------------------------------------------
# PAGE 3: Waste Segregation Tutorial & Interactive Quiz
# -----------------------------------------------------------------------------
def render_tutorial_page():
    is_collector = is_collector_user(user)

    if is_collector:
        _render_collector_quiz()
    else:
        _render_customer_quiz()


def _render_customer_quiz():
    """Customer onboarding: home waste segregation quiz."""
    render_html("""
    <div style="max-width: 800px; margin: 0 auto 1.5rem auto; text-align: center;">
        <span class="category-badge wet" style="background:#EAF7EE; color:#1B4332;">FIRST-TIME ONBOARDING</span>
        <h2 style="font-size: 2.2rem; color: #16382B; margin: 0.4rem 0 0.5rem 0;">Waste Segregation 101</h2>
        <p style="color: #52796F; font-size: 1.05rem; line-height: 1.5;">
            Proper segregation at home ensures that clean recyclables stay recyclable, food waste turns into nutrient compost, and our collection partners stay safe.
        </p>
    </div>
    """)

    # 3 Visual Explanatory Cards
    col_t1, col_t2, col_t3 = st.columns(3, gap="medium")

    with col_t1:
        render_html(f"""
        <div class="eco-card waste-card-wet" style="height: 100%;">
            <div class="waste-card-icon wet">{styles.SVG_WET_ICON.strip()}</div>
            <h3 style="color: #1B4332; margin-top: 0;">1. Wet Waste</h3>
            <div style="font-size: 0.85rem; color: #2D6A4F; font-weight: 700; margin-bottom: 0.5rem;">GREEN BIN (Organic)</div>
            <p style="color: #4A6356; font-size: 0.88rem; line-height: 1.5;">
                <b>Included:</b> Food scraps, fruit peels, vegetable ends, eggshells, tea bags, leftover bread, fallen leaves.<br><br>
                <b>Avoid:</b> Plastic bags, twist ties, milk packets, aluminum foil.
            </p>
        </div>
        """)

    with col_t2:
        render_html(f"""
        <div class="eco-card waste-card-dry" style="height: 100%;">
            <div class="waste-card-icon dry">{styles.SVG_DRY_ICON.strip()}</div>
            <h3 style="color: #0D47A1; margin-top: 0;">2. Dry Waste</h3>
            <div style="font-size: 0.85rem; color: #1976D2; font-weight: 700; margin-bottom: 0.5rem;">BLUE BIN (Recyclable)</div>
            <p style="color: #3F5E72; font-size: 0.88rem; line-height: 1.5;">
                <b>Included:</b> Flattened cardboard boxes, newspapers, plastic bottles (rinsed), beverage cans, clean glass bottles.<br><br>
                <b>Avoid:</b> Oily pizza grease boxes, soiled paper tissues.
            </p>
        </div>
        """)

    with col_t3:
        render_html(f"""
        <div class="eco-card waste-card-sanitary" style="height: 100%;">
            <div class="waste-card-icon sanitary">{styles.SVG_SANITARY_ICON.strip()}</div>
            <h3 style="color: #BF360C; margin-top: 0;">3. Sanitary Waste</h3>
            <div style="font-size: 0.85rem; color: #D84315; font-weight: 700; margin-bottom: 0.5rem;">RED / PAPER WRAP (Hygiene)</div>
            <p style="color: #6E4F47; font-size: 0.88rem; line-height: 1.5;">
                <b>Included:</b> Used sanitary pads, baby and adult diapers, grooming cotton, bandages.<br><br>
                <b>Rule:</b> Always wrap securely in newspaper or biodegradable pouch and mark with a red cross.
            </p>
        </div>
        """)

    render_html("<div style='height: 2rem;'></div>")

    # Load persisted AI quiz state (cached in session during in-page navigation; reloads from MongoDB on page refresh)
    if (
        st.session_state.get("ai_quiz_state") is not None
        and str(st.session_state.get("ai_quiz_state_uid")) == str(user["id"])
    ):
        quiz_state = st.session_state.ai_quiz_state
    else:
        try:
            quiz_state = quiz_service.get_customer_quiz_state(user["id"])
            st.session_state.ai_quiz_state = quiz_state
            st.session_state.ai_quiz_state_uid = user["id"]
        except quiz_service.QuizServiceError as exc:
            st.error(str(exc))
            return
        except Exception as exc:
            st.error(f"Unable to load your waste segregation quiz right now: {exc}")
            return

    quiz_id = quiz_state["quiz_id"]
    quiz_status = quiz_state["status"]

    if quiz_status == "in_progress":
        questions = quiz_state["questions"]
        total_q = len(questions)

        # Initialize / sync session state for this quiz (restoring saved draft answers on refresh)
        if st.session_state.get("ai_quiz_id") != quiz_id:
            st.session_state.ai_quiz_id = quiz_id
            st.session_state.ai_quiz_answers = dict(quiz_state.get("draft_answers") or {})
            st.session_state.ai_quiz_index = 0

        answers_map = st.session_state.ai_quiz_answers
        current_idx = max(0, min(int(st.session_state.get("ai_quiz_index", 0)), total_q - 1))
        answered_count = sum(1 for q in questions if answers_map.get(q["id"]) is not None)

        render_html(f"""
        <div style="max-width: 860px; margin: 0 auto 1.2rem auto; background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 10px; padding: 1.35rem 1.6rem; box-shadow: 0 1px 3px rgba(0, 0, 0, 0.04);">
            <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px;">
                <div>
                    <h3 style="color: #0F172A; margin: 0; font-size: 1.25rem; font-weight: 700;">Knowledge Check ({total_q} Questions)</h3>
                    <p style="color: #475569; font-size: 0.9rem; margin: 0.3rem 0 0 0;">
                        Answer all {total_q} practical waste segregation scenarios. Score at least <b>{quiz_service.PASS_THRESHOLD}/{total_q}</b> to unlock doorstep pickups.
                    </p>
                </div>
                <div style="background: #EAF7EE; color: #1B4332; padding: 0.45rem 0.95rem; border-radius: 999px; font-size: 0.84rem; font-weight: 700;">
                    Question {current_idx + 1} of {total_q} &nbsp;·&nbsp; {answered_count}/{total_q} Answered
                </div>
            </div>
        </div>
        """)

        st.progress(answered_count / total_q if total_q else 0.0)

        # Quick Question Navigation Pills
        nav_cols = st.columns(total_q)
        for i, q_item in enumerate(questions):
            is_curr = i == current_idx
            is_ans = answers_map.get(q_item["id"]) is not None
            pill_label = "Q" + str(i + 1) + (" · Done" if is_ans else "")
            with nav_cols[i]:
                if st.button(
                    pill_label,
                    key=f"ai_quiz_nav_{quiz_id}_{i}",
                    type="primary" if is_curr else "secondary",
                    use_container_width=True,
                ):
                    st.session_state.ai_quiz_index = i
                    st.rerun()

        render_html("<div style='height: 0.8rem;'></div>")

        # Active Question Card
        curr_q = questions[current_idx]
        curr_qid = curr_q["id"]
        curr_options = curr_q["options"]
        curr_cat = html.escape(curr_q.get("category", "Waste Segregation"))
        curr_text = html.escape(curr_q["question"])

        render_html(f"""
        <div class="eco-card" style="margin-bottom: 1rem; border-left: 5px solid #2D6A4F;">
            <span class="category-badge wet" style="background:#EAF7EE; color:#1B4332; font-size:0.75rem;">{curr_cat}</span>
            <h4 style="color: #16382B; margin: 0.65rem 0 0.2rem 0; font-size: 1.15rem; line-height: 1.45;">
                {current_idx + 1}. {curr_text}
            </h4>
        </div>
        """)

        saved_choice = answers_map.get(curr_qid)
        selected_idx = st.radio(
            f"Select your answer for Question {current_idx + 1}",
            options=list(range(len(curr_options))),
            index=saved_choice if (isinstance(saved_choice, int) and 0 <= saved_choice < len(curr_options)) else None,
            format_func=lambda idx: curr_options[idx],
            key=f"ai_quiz_radio_{quiz_id}_{curr_qid}",
            label_visibility="collapsed",
        )

        if selected_idx is not None and answers_map.get(curr_qid) != selected_idx:
            answers_map[curr_qid] = int(selected_idx)
            st.session_state.ai_quiz_answers = answers_map
            if st.session_state.get("ai_quiz_state"):
                st.session_state.ai_quiz_state["draft_answers"] = dict(answers_map)
            try:
                quiz_service.save_draft_answer(user["id"], quiz_id, answers_map)
            except Exception:
                pass
            st.rerun()

        render_html("<div style='height: 0.8rem;'></div>")

        # Previous / Next / Submit Controls
        ctrl_prev, ctrl_mid, ctrl_next = st.columns([1, 1.4, 1])
        with ctrl_prev:
            if st.button(
                "← Previous",
                key=f"ai_quiz_prev_{quiz_id}",
                disabled=(current_idx == 0),
                use_container_width=True,
            ):
                st.session_state.ai_quiz_index = max(0, current_idx - 1)
                st.rerun()

        with ctrl_next:
            if current_idx < total_q - 1:
                if st.button(
                    "Next →",
                    key=f"ai_quiz_next_{quiz_id}",
                    type="primary",
                    use_container_width=True,
                ):
                    st.session_state.ai_quiz_index = min(total_q - 1, current_idx + 1)
                    st.rerun()

        with ctrl_mid:
            all_answered = answered_count == total_q
            if st.button(
                "Submit Quiz & Verify",
                key=f"ai_quiz_submit_{quiz_id}",
                type="primary",
                disabled=not all_answered,
                use_container_width=True,
            ):
                try:
                    result = quiz_service.submit_customer_quiz(
                        customer_id=user["id"],
                        quiz_id=quiz_id,
                        answers=answers_map,
                    )
                    st.session_state.quiz_completed = bool(result["passed"])
                    _clear_quiz_ui_state()
                    st.rerun()
                except quiz_service.QuizServiceError as exc:
                    st.error(str(exc))

        if answered_count < total_q:
            missing_nums = [str(i + 1) for i, q in enumerate(questions) if answers_map.get(q["id"]) is None]
            st.caption(f"Answer remaining question(s) {', '.join(missing_nums)} to enable submission.")

    else:
        # Completed Quiz State (Graded exclusively on backend)
        score = quiz_state["score"]
        total_q = quiz_state["total"]
        passed = quiz_state["passed"]
        review_items = quiz_state.get("review", [])

        if passed:
            st.session_state.quiz_completed = True
            st.success(f"Passed! You scored {score}/{total_q}. You are certified for WasteDash collection bookings.")
        else:
            st.session_state.quiz_completed = False
            st.error(
                f"Score: {score}/{total_q} (Pass mark: {quiz_service.PASS_THRESHOLD}/{total_q}). "
                "Doorstep pickup booking remains locked. Review all explanations below and try a new quiz."
            )

        if not passed:
            if st.button("Start New Quiz Attempt", key="ai_quiz_retake_top", type="primary", use_container_width=True):
                try:
                    quiz_service.start_retake_quiz(user["id"])
                    _clear_quiz_ui_state()
                    st.rerun()
                except quiz_service.QuizServiceError as exc:
                    st.error(str(exc))

        render_html("<div style='height: 1rem;'></div>")
        st.markdown("### Detailed Review & Explanations")

        for idx, item in enumerate(review_items, start=1):
            is_ok = item["is_correct"]
            border_color = "#2E7D32" if is_ok else "#C62828"
            badge_bg = "#E8F5E9" if is_ok else "#FFEBEE"
            badge_fg = "#2E7D32" if is_ok else "#C62828"
            badge_text = "CORRECT" if is_ok else "INCORRECT"

            q_text = html.escape(item["question"])
            user_ans = html.escape(item["selected_option"] or "No answer selected")
            correct_ans = html.escape(item["correct_option"])
            explanation = html.escape(item["explanation"])

            render_html(f"""
            <div class="eco-card" style="margin-bottom: 1rem; border-left: 5px solid {border_color};">
                <div style="display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap;">
                    <span style="background: {badge_bg}; color: {badge_fg}; padding: 0.28rem 0.75rem; border-radius: 999px; font-size: 0.75rem; font-weight: 800;">
                        Q{idx} · {badge_text}
                    </span>
                </div>
                <h4 style="color: #16382B; margin: 0.65rem 0 0.6rem 0; font-size: 1.05rem; line-height: 1.45;">
                    {idx}. {q_text}
                </h4>
                <div style="font-size: 0.9rem; line-height: 1.55; color: #2F4F3E;">
                    <div><b>Your Answer:</b> <span style="color: {badge_fg}; font-weight: 600;">{user_ans}</span></div>
                    <div><b>Correct Answer:</b> <span style="color: #1B4332; font-weight: 700;">{correct_ans}</span></div>
                    <div style="margin-top: 0.5rem; background: #F4F9F5; border-radius: 10px; padding: 0.65rem 0.9rem; color: #355245;">
                        <b>Explanation:</b> {explanation}
                    </div>
                </div>
            </div>
            """)

    quiz_passed = is_quiz_passed(user)
    if quiz_passed:
        render_html("<div style='height: 1.2rem;'></div>")
        if st.button("Continue to Customer Dashboard →", key="ai_quiz_continue_bottom", type="primary", use_container_width=True):
            navigate_to("CustomerDashboard")
    else:
        render_html(f"""
        <div style="margin-top: 1.5rem; text-align: center; color: #7F4D0E; font-size: 0.92rem; background: #FFFBEB; border: 1px solid #FDE68A; padding: 0.9rem 1.2rem; border-radius: 14px; max-width: 800px; margin-left: auto; margin-right: auto;">
            <b>Mandatory Onboarding:</b> This quiz cannot be skipped. Score at least {quiz_service.PASS_THRESHOLD}/{quiz_service.TOTAL_QUESTIONS} to unlock your doorstep pickup booking privileges.
        </div>
        """)


def _render_collector_quiz():
    """Collector onboarding: customer handling & professional etiquette quiz."""
    render_html("""
    <div style="max-width: 800px; margin: 0 auto 1.5rem auto; text-align: center;">
        <span class="category-badge wet" style="background:#E8F4FD; color:#0D47A1;">COLLECTOR PARTNER ONBOARDING</span>
        <h2 style="font-size: 2.2rem; color: #16382B; margin: 0.4rem 0 0.5rem 0;">Collector Partner Onboarding & Customer Etiquette</h2>
        <p style="color: #52796F; font-size: 1.05rem; line-height: 1.5;">
            Review these professional standards before you start accepting jobs. Residents trust WasteDash partners to be courteous, safe, and reliable.
        </p>
    </div>
    """)

    col_c1, col_c2, col_c3 = st.columns(3, gap="medium")

    with col_c1:
        render_html("""
        <div class="eco-card" style="height: 100%; border-left: 4px solid #1565C0; background: #F0F7FF;">
            <div style="font-size: 1.4rem; font-weight: 700; color: #2D6A4F; margin-bottom: 0.5rem; letter-spacing: -0.02em;">01</div>
            <h3 style="color: #0D47A1; margin-top: 0;">1. Customer Handling & Arrival</h3>
            <div style="font-size: 0.85rem; color: #1565C0; font-weight: 700; margin-bottom: 0.5rem;">PROFESSIONAL ETIQUETTE</div>
            <p style="color: #3F5E72; font-size: 0.88rem; line-height: 1.5;">
                <b>On arrival:</b> Check resident notes for gate codes or entry instructions before ringing. Call via the app if the doorbell doesn't work.<br><br>
                <b>Conduct:</b> Greet politely, introduce yourself as the WasteDash Partner, never enter the residence, maintain quiet and clean collection.
            </p>
        </div>
        """)

    with col_c2:
        render_html("""
        <div class="eco-card" style="height: 100%; border-left: 4px solid #2E7D32; background: #F1F8F1;">
            <div style="font-size: 1.4rem; font-weight: 700; color: #2D6A4F; margin-bottom: 0.5rem; letter-spacing: -0.02em;">02</div>
            <h3 style="color: #1B4332; margin-top: 0;">2. Doorstep Verification</h3>
            <div style="font-size: 0.85rem; color: #2D6A4F; font-weight: 700; margin-bottom: 0.5rem;">SEGREGATION CHECKS</div>
            <p style="color: #4A6356; font-size: 0.88rem; line-height: 1.5;">
                <b>Before loading:</b> Visually verify segregation matches the booking type (Wet / Dry / Sanitary).<br><br>
                <b>Mixed waste:</b> Politely guide the resident on correct sorting. Never argue or force collection of unsegregated waste — escalate if unresolved.
            </p>
        </div>
        """)

    with col_c3:
        render_html("""
        <div class="eco-card" style="height: 100%; border-left: 4px solid #C62828; background: #FFF5F5;">
            <div style="font-size: 1.4rem; font-weight: 700; color: #2D6A4F; margin-bottom: 0.5rem; letter-spacing: -0.02em;">03</div>
            <h3 style="color: #BF360C; margin-top: 0;">3. Safety & Hygiene</h3>
            <div style="font-size: 0.85rem; color: #D84315; font-weight: 700; margin-bottom: 0.5rem;">PROTECTION PROTOCOLS</div>
            <p style="color: #6E4F47; font-size: 0.88rem; line-height: 1.5;">
                <b>Always wear:</b> Puncture-resistant heavy-duty gloves and a face mask during all collection.<br><br>
                <b>Sanitary waste:</b> Must be double-wrapped in paper and marked with a red cross. Never compress or touch directly. Handle last and dispose separately.
            </p>
        </div>
        """)

    render_html("<div style='height: 2rem;'></div>")

    render_html("""
    <div style="max-width: 800px; margin: 0 auto; background: #FFFFFF; border: 1px solid #BAE6FD; border-radius: 10px; padding: 1.5rem 1.75rem; box-shadow: 0 1px 3px rgba(14, 165, 233, 0.06);">
        <h3 style="color: #0369A1; margin-top: 0; font-size: 1.25rem; font-weight: 700;">Collector Certification Check (3 Questions)</h3>
        <p style="color: #475569; font-size: 0.9rem; margin-bottom: 1.25rem;">Answer all 3 questions correctly (min. 2/3) to unlock your Partner Hub and start accepting jobs.</p>
    </div>
    """)

    with st.form("collector_quiz_form"):
        cq1 = st.radio(
            "1. You arrive at a gated society where the resident has a specific entry note. What should you do first?",
            options=[
                "Ring the main bell repeatedly until someone opens the gate",
                "Check the resident's gate/entry notes in the app, then call politely if needed",
                "Skip the booking and mark it as inaccessible immediately",
                "Enter through any available alternate entrance"
            ],
            index=None
        )

        render_html("<div style='height: 0.8rem;'></div>")

        cq2 = st.radio(
            "2. A resident has mixed wet organic kitchen waste with dry recyclable plastic bottles in one bag. How do you handle this?",
            options=[
                "Collect it anyway to avoid conflict — segregation is not your responsibility",
                "Refuse the booking and leave without explanation",
                "Politely explain the segregation guidelines and guide the resident on correct sorting before collecting",
                "Silently sort it yourself on the spot and collect everything"
            ],
            index=None
        )

        render_html("<div style='height: 0.8rem;'></div>")

        cq3 = st.radio(
            "3. A resident hands you a red-marked sanitary waste bag containing diapers. What is the correct safety protocol?",
            options=[
                "Compress it tightly into your main collection bag to save space",
                "Wear heavy-duty protective gloves, verify it is double-wrapped in paper, never touch directly, and handle it last — disposing separately",
                "Ask the resident to dispose of it themselves as it is not covered",
                "Collect it bare-handed if no gloves are available to avoid delays"
            ],
            index=None
        )

        render_html("<div style='height: 1rem;'></div>")
        cquiz_submit = st.form_submit_button("Submit & Get Certified", type="primary", use_container_width=True)

    if cquiz_submit:
        if None in (cq1, cq2, cq3):
            st.warning("Please select an answer for all 3 questions before submitting.")
        else:
            cans1_correct = "Check the resident's gate/entry notes" in cq1
            cans2_correct = "Politely explain the segregation guidelines" in cq2
            cans3_correct = "Wear heavy-duty protective gloves" in cq3

            score = sum([cans1_correct, cans2_correct, cans3_correct])
            db.record_quiz_result(user["id"], score, 3, quiz_type="collector")

            if score == 3:
                st.success("Perfect 3/3! You are certified as a WasteDash Collector Partner. Welcome to the team!")
                st.session_state.quiz_completed = True
            elif score >= 2:
                st.success(f"Well done! You scored {score}/3. You are certified to start accepting collection jobs.")
                st.session_state.quiz_completed = True
            else:
                st.error(f"Score: {score}/3. You need at least 2/3 correct to become a certified partner. Please review the material above and try again.")
                st.session_state.quiz_completed = False

            st.markdown("#### Review & Explanations:")
            if cans1_correct:
                st.markdown("**Question 1 [Correct]:** Always read resident notes first — they may have specific entry codes or timing instructions critical for access.")
            else:
                st.markdown("**Question 1 [Review]:** Always **check the resident's entry notes in the app** first, then call politely if needed. Never ring repeatedly or enter unauthorized.")

            if cans2_correct:
                st.markdown("**Question 2 [Correct]:** Politely guiding residents on segregation maintains trust and ensures recyclables aren't contaminated.")
            else:
                st.markdown("**Question 2 [Review]:** **Politely explain and guide** the resident. Collecting mixed waste contaminates the entire stream. Never argue or silently sort.")

            if cans3_correct:
                st.markdown("**Question 3 [Correct]:** Sanitary waste carries infection risk — heavy-duty gloves, double-wrapping, and separate disposal are non-negotiable.")
            else:
                st.markdown("**Question 3 [Review]:** **Always use protective gloves**, verify double-wrapping, never compress or touch bare-handed. Handle sanitary waste last and dispose separately.")

    quiz_passed = is_quiz_passed(user)
    if quiz_passed:
        render_html("<div style='height: 1.2rem;'></div>")
        if st.button("Continue to Partner Hub →", type="primary", use_container_width=True):
            navigate_to("CollectorDashboard")
    else:
        render_html("""
        <div style="margin-top: 1.5rem; text-align: center; color: #0D47A1; font-size: 0.92rem; background: #E3F2FD; border: 1px solid #BBDEFB; padding: 0.9rem 1.2rem; border-radius: 14px; max-width: 800px; margin-left: auto; margin-right: auto;">
            <b>Mandatory Collector Certification:</b> This quiz cannot be skipped. Score at least 2/3 to unlock your Partner Hub and start accepting waste collection jobs.
        </div>
        """)


# -----------------------------------------------------------------------------
# PAGE 4: Customer Dashboard & Pickup Booking
# -----------------------------------------------------------------------------
def render_customer_dashboard():
    if is_collector_user(user):
        navigate_to("CollectorDashboard")
        return

    if not is_quiz_passed(user):
        st.session_state.toast_msg = "Please complete the mandatory quiz first"
        navigate_to("Tutorial")
        return

    with st.container(key="customer_dashboard_layout"):
        sidebar_col, content_col = st.columns([35, 65], gap="large")
        with sidebar_col:
            render_hero(user["name"].split()[0])
        with content_col:
            with st.container(key="customer_dashboard_scroll"):
                _render_customer_dashboard_content()


def _render_customer_dashboard_content():
    current_page = st.session_state.current_page
    active_tab = _CUSTOMER_TAB_BY_PAGE.get(current_page)
    if active_tab is None:
        active_tab = "bookings"
        st.session_state.current_page = _CUSTOMER_HOME_PAGE

    # Live MongoDB compliance, suspension & rewards summary
    compliance = inspection_service.get_customer_compliance_overview(user["id"])
    rewards = db.get_customer_rewards_summary(user["id"])
    suspension_status = compliance["suspension"]
    is_suspended = bool(suspension_status.get("is_suspended", False))
    violation_count = int(compliance["violation_count"])
    violation_threshold = int(compliance["violation_threshold"])
    customer_violations = compliance["violations"]
    points_balance = int(rewards["points_balance"])
    perfect_count = int(rewards["perfect_collections_count"])
    notice_scope = (str(user["id"]), violation_count)
    if st.session_state.get("segregation_notice_scope") != notice_scope:
        st.session_state["segregation_notice_scope"] = notice_scope
        st.session_state["segregation_notice_dismissed"] = False

    my_bookings = db.get_bookings_for_customer(user["id"])
    active_bookings = [b for b in my_bookings if b["status"] in ("Open", "open") or b["status"] in db.ACTIVE_BOOKING_STATUSES]
    completed_bookings = [b for b in my_bookings if b["status"] in db.COMPLETED_BOOKING_STATUSES]

    render_stats([
        ("Pickups", len(my_bookings)),
        ("Active Jobs", len(active_bookings)),
        ("Diverted", f"{len(completed_bookings) * 5} kg"),
        ("Points", points_balance),
        ("Violations", f"{violation_count}/{violation_threshold}"),
    ])

    if is_suspended:
        exp_str = html.escape(str(suspension_status.get("expires_at") or ""))
        start_str = html.escape(str(suspension_status.get("started_at") or ""))
        reason_str = html.escape(str(suspension_status.get("reason") or "Repeated confirmed waste segregation violations."))
        rel_pids = ", ".join(f"#{p}" for p in (suspension_status.get("related_pickup_ids") or []))
        render_html(f"""
        <div style="background: #FFEBEE; border: 2px solid #EF9A9A; border-radius: 18px; padding: 1.25rem 1.5rem; margin-bottom: 1.4rem; color: #7F1D1D;">
            <div style="font-size: 0.78rem; font-weight: 800; letter-spacing: 0.04em; color: #B71C1C; text-transform: uppercase;">
                ACCOUNT TEMPORARILY SUSPENDED (3 MINUTES)
            </div>
            <div style="font-size: 1.05rem; font-weight: 700; margin-top: 0.35rem;">
                New pickup bookings are disabled until {exp_str}
            </div>
            <div style="font-size: 0.9rem; margin-top: 0.4rem; line-height: 1.5;">
                <b>Reason:</b> {reason_str}<br>
                <b>Started:</b> {start_str} &nbsp;|&nbsp; <b>Expires:</b> {exp_str}
                {f"<br><b>Related Pickups:</b> {html.escape(rel_pids)}" if rel_pids else ""}
            </div>
            <div style="font-size: 0.84rem; margin-top: 0.45rem; color: #991B1B;">
                Your booking access will be restored automatically once the 3-minute suspension expires.
            </div>
        </div>
        """)
    elif violation_count > 0 and not st.session_state.get("segregation_notice_dismissed", False):
        with st.container(key="segregation_notice"):
            st.markdown(
                f"**Segregation Notice:** You have **{violation_count} of {violation_threshold}** "
                "confirmed segregation violation(s) on distinct pickups. "
                f"Reaching {violation_threshold} distinct pickups triggers an automatic 3-minute "
                "booking suspension. Review details on the **Violations** page."
            )
            if st.button("✕", key="dismiss_segregation_notice", help="Dismiss notice"):
                st.session_state["segregation_notice_dismissed"] = True
                st.rerun()

    # Keep the existing booking form nonce independent of page navigation.
    if "booking_form_nonce" not in st.session_state:
        st.session_state.booking_form_nonce = 0

    render_html("<div style='height: 1rem;'></div>")

    if active_tab == "bookings":
        st.markdown("### My Bookings")
        if not my_bookings:
            render_html("""
            <div class="eco-card" style="text-align: center; padding: 3rem 2rem;">
                <h3 style="color: #16382B;">No Bookings Scheduled Yet</h3>
                <p style="color: #52796F; max-width: 440px; margin: 0 auto 1.5rem auto;">
                    You have not scheduled any waste collections yet. Keep your home clutter-free by booking your first pickup on the Book page.
                </p>
            </div>
            """)
        else:
            # Active Bookings
            if active_bookings:
                st.markdown("### Active & Upcoming Pickups")
                for b in active_bookings:
                    status = b["status"]
                    is_in_prog = status in db.ACTIVE_BOOKING_STATUSES
                    is_done = status in db.COMPLETED_BOOKING_STATUSES
                    status_badge = {
                        "Open": ("#FFF3E0", "#E65100", "Open — Finding Nearby Collector"),
                        "in_progress": ("#E1F5FE", "#0277BD", f"In Progress — Assigned to {b['collector_name'] or 'Partner'}"),
                        "Accepted": ("#E1F5FE", "#0277BD", f"In Progress — Assigned to {b['collector_name'] or 'Partner'}"),
                        "Picked up": ("#EDE7F6", "#512DA8", "In Progress — Doorstep Collection"),
                    }.get(status, ("#E8F5E9", "#2E7D32", status))

                    render_html(f"""
                    <div class="eco-card" style="margin-bottom: 1rem; border-left: 6px solid #2D6A4F;">
                        <div style="display: flex; justify-content: space-between; align-items: flex-start; flex-wrap: wrap; gap: 10px;">
                            <div>
                                <span style="background: {status_badge[0]}; color: {status_badge[1]}; padding: 0.35rem 0.85rem; border-radius: 999px; font-size: 0.8rem; font-weight: 700;">
                                    {status_badge[2]}
                                </span>
                                <h3 style="color: #16382B; margin: 0.7rem 0 0.3rem 0; font-size: 1.35rem;">
                                    Booking #{b['id']} · {b['waste_type']}
                                </h3>
                                <div style="color: #52796F; font-size: 0.92rem; font-weight: 600;">
                                    Date: {b['pickup_date']} &nbsp;|&nbsp; Slot: {b['pickup_slot']} &nbsp;|&nbsp; Volume: {b['quantity']}
                                </div>
                            </div>
                        </div>

                        <!-- Progress Tracker -->
                        <div style="display: flex; align-items: center; gap: 8px; margin: 1.4rem 0 1rem 0; flex-wrap: wrap;">
                            <div class="timeline-step">
                                <div class="timeline-dot done">1</div>
                                <span style="font-size: 0.82rem; font-weight: 700; color: #16382B;">Requested</span>
                            </div>
                            <div style="width: 30px; height: 2px; background: {'#2D6A4F' if (is_in_prog or is_done) else '#DCE7DE'};"></div>
                            <div class="timeline-step">
                                <div class="timeline-dot {'done' if is_done else ('active' if is_in_prog else 'pending')}">2</div>
                                <span style="font-size: 0.82rem; font-weight: 700; color: #16382B;">In Progress</span>
                            </div>
                            <div style="width: 30px; height: 2px; background: {'#2D6A4F' if is_done else '#DCE7DE'};"></div>
                            <div class="timeline-step">
                                <div class="timeline-dot {'done' if is_done else 'pending'}">3</div>
                                <span style="font-size: 0.82rem; font-weight: 700; color: {'#16382B' if is_done else '#849A8F'};">Completed</span>
                            </div>
                        </div>

                        <div style="background: #F8FAF7; border-radius: 12px; padding: 0.8rem 1.1rem; margin-top: 0.8rem; font-size: 0.88rem;">
                            <div><b>Address:</b> {b['address']}</div>
                            <div style="margin-top: 4px;"><b>Waste types &amp; quantities:</b> {html.escape(_format_booking_waste_items(b))}</div>
                            {f"<div style='margin-top: 4px;'><b>Instructions:</b> {b['notes']}</div>" if b['notes'] else ""}
                            {f"<div style='margin-top: 6px; color: #0277BD;'><b>Assigned Partner:</b> {b['collector_name']} ({b['collector_contact']})</div>" if b['collector_name'] else "<div style='margin-top: 6px; color: #E65100;'>Waiting for collector assignment.</div>"}
                        </div>
                    </div>
                    """)

                    if is_in_prog:
                        with st.expander(f"Live Collection Tracking · Pickup #{b['id']}", expanded=True):
                            gps_ui.render_customer_live_map(
                                pickup_id=b["id"],
                                user=user,
                                collector_name=b.get("collector_name") or "Collector Partner",
                            )

                    if status == "Open":
                        render_html("<div style='height: 0.4rem;'></div>")
                        if st.button(f"Cancel Request #{b['id']}", key=f"cancel_btn_{b['id']}", type="secondary", use_container_width=True):
                            cancelled = db.update_booking_status(b["id"], "Cancelled", user["id"])
                            if cancelled:
                                st.session_state.toast_msg = f"Booking #{b['id']} has been cancelled"
                            else:
                                st.session_state.toast_msg = f"Booking #{b['id']} could not be cancelled because it is no longer open."
                            st.rerun()
                    render_html("<div style='height: 1.2rem;'></div>")

            # Completed & Past Bookings
            past_bookings = [b for b in my_bookings if b["status"] in db.COMPLETED_BOOKING_STATUSES or b["status"] == "Cancelled"]
            if past_bookings:
                render_html("<div style='height: 1.5rem;'></div>")
                st.markdown("### Past Collection History")
                for b in past_bookings:
                    is_completed = b["status"] in db.COMPLETED_BOOKING_STATUSES
                    badge_color = ("#E8F5E9", "#2E7D32") if is_completed else ("#ECEFF1", "#546E7A")

                    render_html(f"""
                    <div class="eco-card" style="margin-bottom: 0.85rem; padding: 1.2rem 1.4rem;">
                        <div style="display: flex; justify-content: space-between; align-items: center;">
                            <div>
                                <b style="color: #16382B; font-size: 1.05rem;">#{b['id']} · {b['waste_type']}</b>
                                <div style="color: #6D8578; font-size: 0.84rem;">Date: {b['pickup_date']} · Slot: {b['pickup_slot']} · {b['address']}</div>
                                <div style="color: #6D8578; font-size: 0.84rem;">Waste types &amp; quantities: {html.escape(_format_booking_waste_items(b))}</div>
                            </div>
                            <span style="background: {badge_color[0]}; color: {badge_color[1]}; padding: 0.3rem 0.8rem; border-radius: 999px; font-size: 0.76rem; font-weight: 700;">
                                {b['status'].upper()}
                            </span>
                        </div>
                    </div>
                    """)

    elif active_tab == "schedule":
        with st.container():
            if is_suspended:
                st.error(
                    f"Booking access is currently suspended until **{suspension_status.get('expires_at')}**. "
                    f"{suspension_status.get('reason') or ''}"
                )
            else:
                st.markdown("### Book a pickup")
                st.caption("Choose your waste types, pickup window, and address.")

                form_nonce = st.session_state.booking_form_nonce
                waste_options = {
                    "Wet waste (Organic kitchen scraps & peels)": "Wet waste",
                    "Dry waste (Paper, clean cardboard, plastic & glass)": "Dry waste",
                    "Sanitary waste (Securely wrapped diapers & pads)": "Sanitary waste",
                }
                volume_options = [
                    "1 small bag / bin (< 5 kg)",
                    "2-3 medium bags (5-15 kg)",
                    "Bulk / Large carton box (> 15 kg)",
                ]
                row_ids_key = f"bk_waste_row_ids_{form_nonce}"
                next_row_id_key = f"bk_next_waste_row_{form_nonce}"
                if row_ids_key not in st.session_state:
                    st.session_state[row_ids_key] = [0]
                    st.session_state[next_row_id_key] = 1
                row_ids = list(st.session_state[row_ids_key])

                selected_waste_items = []
                for row_number, row_id in enumerate(row_ids):
                    category_key = _waste_row_category_key(form_nonce, row_id)
                    quantity_key = _waste_row_quantity_key(form_nonce, row_id)
                    selected_elsewhere = {
                        waste_options[st.session_state[_waste_row_category_key(form_nonce, other_id)]]
                        for other_id in row_ids
                        if other_id != row_id
                        and st.session_state.get(_waste_row_category_key(form_nonce, other_id)) in waste_options
                    }
                    available_categories = [
                        label for label, category in waste_options.items()
                        if category not in selected_elsewhere
                    ]
                    if st.session_state.get(category_key) not in available_categories:
                        st.session_state[category_key] = available_categories[0]

                    row_columns = st.columns([5, 3, 1.8], vertical_alignment="bottom")
                    with row_columns[0]:
                        category_label = st.selectbox(
                            "Waste Category" if row_number == 0 else f"Waste Category {row_number + 1}",
                            options=available_categories,
                            key=category_key,
                        )
                    with row_columns[1]:
                        quantity = st.selectbox(
                            "Estimated Volume" if row_number == 0 else f"Estimated Volume {row_number + 1}",
                            options=volume_options,
                            key=quantity_key,
                        )
                    if row_id != 0:
                        with row_columns[2]:
                            st.button(
                                "Remove",
                                key=f"bk_remove_waste_row_{form_nonce}_{row_id}",
                                on_click=_remove_waste_type_row,
                                args=(form_nonce, row_id),
                            )
                    selected_waste_items.append(
                        {"waste_type": waste_options[category_label], "quantity": quantity}
                    )

                if len(row_ids) < len(waste_options):
                    st.button(
                        "+ Add another type of waste",
                        key=f"bk_add_waste_row_{form_nonce}",
                        on_click=_add_waste_type_row,
                        args=(form_nonce,),
                    )

                render_html("<div style='height:0.5rem;'></div>")
                date_column, time_column = st.columns(2)
                min_p_date = date.today()
                with date_column:
                    pickup_date_input = st.date_input(
                        "Pickup Date",
                        min_value=min_p_date,
                        value=min_p_date,
                        key=f"bk_date_{form_nonce}",
                    )
                with time_column:
                    slot_choice = st.selectbox(
                        "Available Time Window",
                        options=[
                            "8:00 AM – 10:00 AM (Morning Slot)",
                            "10:00 AM – 12:00 PM (Midday Slot)",
                            "12:00 PM – 2:00 PM (Early Afternoon)",
                            "2:00 PM – 4:00 PM (Afternoon Slot)",
                            "4:00 PM – 6:00 PM (Evening Slot)"
                        ],
                        index=0,
                        key=f"bk_slot_{form_nonce}"
                    )

                address_input = st.text_area(
                    "Pickup address",
                    placeholder="Apartment/House No., Building Name, Street, Locality, City",
                    help="Include landmark or floor details for easy access.",
                    key=f"bk_addr_{form_nonce}"
                )
                notes_input = st.text_input(
                    "Instructions (optional)",
                    placeholder="e.g. Leave by door, call on arrival, gate code 402",
                    key=f"bk_notes_{form_nonce}"
                )

                st.caption(
                    "Free neighborhood pickup. Keep each waste type in a separate bag or bin."
                )
                book_submit = st.button("Confirm pickup", type="primary", use_container_width=True)

                if book_submit:
                    if not address_input.strip():
                        st.error("Please enter your complete pickup address.")
                    elif pickup_date_input < date.today():
                        st.error("Please select today or a future date for pickup.")
                    else:
                        try:
                            new_b_id = db.create_booking(
                                customer_id=user["id"],
                                waste_type=selected_waste_items[0]["waste_type"],
                                quantity=selected_waste_items[0]["quantity"],
                                pickup_date=pickup_date_input,
                                pickup_slot=slot_choice.split(" (")[0],
                                address=address_input,
                                notes=notes_input,
                                waste_items=selected_waste_items,
                            )
                            st.session_state.booking_form_nonce = form_nonce + 1
                            st.session_state.current_page = _CUSTOMER_PAGE_BY_TAB["bookings"]
                            st.session_state.toast_msg = f"Booking #{new_b_id} successfully scheduled"
                            st.rerun()
                        except db.CustomerSuspendedError as exc:
                            st.error(str(exc))
                        except ValueError as exc:
                            st.error(str(exc))

    elif active_tab == "rewards":
        st.markdown("### My Rewards & Eco Points")
        progress_in_cycle = int(rewards["progress_in_cycle"])
        remaining_for_bonus = int(rewards["remaining_for_bonus"])
        milestone_target = int(rewards["milestone_target"])
        reward_txs = rewards["transactions"]

        rm1, rm2, rm3 = st.columns(3)
        with rm1:
            render_html(f"""
            <div class="metric-box">
                <div class="metric-box-title">Current Points Balance</div>
                <div class="metric-box-value" style="color: #2E7D32;">{points_balance} pts</div>
                <div class="metric-box-sub">Earned from responsible pickups</div>
            </div>
            """)
        with rm2:
            render_html(f"""
            <div class="metric-box">
                <div class="metric-box-title">Total Perfect Collections</div>
                <div class="metric-box-value">{perfect_count}</div>
                <div class="metric-box-sub">Cumulative verified clean pickups</div>
            </div>
            """)
        with rm3:
            render_html(f"""
            <div class="metric-box">
                <div class="metric-box-title">Next +10 Bonus Progress</div>
                <div class="metric-box-value" style="color: #1565C0;">{progress_in_cycle}/{milestone_target}</div>
                <div class="metric-box-sub">{remaining_for_bonus} more perfect {'collection' if remaining_for_bonus == 1 else 'collections'} for +10 pts</div>
            </div>
            """)

        render_html("<div style='height: 0.9rem;'></div>")
        plural = "collection" if remaining_for_bonus == 1 else "collections"
        render_html(f"""
        <div style="background: #EAF7EE; border: 1px solid #C7E8D2; border-radius: 14px; padding: 0.95rem 1.25rem; margin: 0.5rem 0 1.2rem 0; color: #1B4332; font-size: 0.94rem;">
            <b>Milestone Progress ({progress_in_cycle}/{milestone_target} perfect collections):</b>
            {remaining_for_bonus} more perfect {plural} to earn <b>10 bonus points</b>!
            <div style="font-size: 0.82rem; color: #4A6356; margin-top: 0.35rem;">
                <b>How points work:</b> +5 pts per completed collection &nbsp;·&nbsp; +10 bonus pts every 3 perfect collections &nbsp;·&nbsp; -2 pts for a verified segregation violation (balance never goes below 0; perfect count never resets).
            </div>
        </div>
        """)

        st.markdown("#### Recent Points Activity")
        if not reward_txs:
            render_html("""
            <div class="eco-card" style="text-align: center; padding: 2.2rem 1.8rem;">
                <h4 style="color: #16382B; margin-top: 0;">No Points Activity Yet</h4>
                <p style="color: #52796F; max-width: 460px; margin: 0 auto;">
                    Complete your first segregated pickup to earn +5 points and start building toward your +10 perfect collection bonus.
                </p>
            </div>
            """)
        else:
            for tx in reward_txs:
                pts = int(tx.get("points", 0))
                is_pos = pts >= 0
                pts_label = f"+{pts} pts" if is_pos else f"{pts} pts"
                badge_bg = "#E8F5E9" if is_pos else "#FFEBEE"
                badge_fg = "#2E7D32" if is_pos else "#C62828"
                border_col = "#2E7D32" if is_pos else "#C62828"
                tx_pid = html.escape(str(tx.get("pickup_id", "")))
                tx_reason = html.escape(str(tx.get("reason", "")))
                tx_ts = html.escape(str(tx.get("timestamp", "")))
                bal_after = int(tx.get("balance_after", 0))

                render_html(f"""
                <div class="eco-card" style="margin-bottom: 0.8rem; border-left: 5px solid {border_col}; padding: 1rem 1.3rem;">
                    <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px;">
                        <div>
                            <b style="color: #16382B; font-size: 0.98rem;">{tx_reason}</b>
                            <div style="color: #6D8578; font-size: 0.82rem; margin-top: 2px;">
                                Pickup #{tx_pid} &nbsp;·&nbsp; {tx_ts} &nbsp;·&nbsp; Balance after: {bal_after} pts
                            </div>
                        </div>
                        <span style="background: {badge_bg}; color: {badge_fg}; padding: 0.3rem 0.8rem; border-radius: 999px; font-size: 0.82rem; font-weight: 800;">
                            {pts_label}
                        </span>
                    </div>
                </div>
                """)

    elif active_tab == "violations":
        st.markdown("### Segregation Compliance & Suspension Status")
        if is_suspended:
            st.error(
                f"**Status: Suspended (3 Minutes)** — Active from `{suspension_status.get('started_at')}` "
                f"until `{suspension_status.get('expires_at')}`. {suspension_status.get('reason') or ''}"
            )
        else:
            st.success(
                f"**Status: Active (In Good Standing)** — Confirmed distinct-pickup violations: "
                f"**{violation_count} / {violation_threshold}**."
            )

        if not customer_violations:
            render_html("""
            <div class="eco-card" style="text-align: center; padding: 2.4rem 2rem; margin-top: 0.8rem;">
                <h4 style="color: #16382B; margin-top: 0;">No Confirmed Segregation Violations</h4>
                <p style="color: #52796F; max-width: 460px; margin: 0 auto;">
                    Great work! Keep sorting Wet, Dry, and Sanitary waste cleanly at source to maintain an uninterrupted pickup record.
                </p>
            </div>
            """)
        else:
            st.markdown("#### Confirmed Violation History (By Distinct Pickup)")
            for v in sorted(customer_violations, key=lambda x: str(x.get("first_detected_at") or ""), reverse=True):
                v_pid = html.escape(str(v.get("pickup_id", "")))
                v_date = html.escape(str(v.get("first_detected_at") or v.get("updated_at") or "N/A"))
                v_cat = html.escape(str(v.get("category", "mixed_waste")).replace("_", " ").title())
                v_desc = html.escape(str(v.get("anomaly_description") or "Segregation anomaly confirmed during inspection."))
                v_conf = int(round(float(v.get("confidence", 0.0)) * 100))
                render_html(f"""
                <div class="eco-card" style="margin-bottom: 0.9rem; border-left: 5px solid #C62828; padding: 1.1rem 1.35rem;">
                    <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px;">
                        <span style="background: #FFEBEE; color: #C62828; padding: 0.25rem 0.75rem; border-radius: 999px; font-size: 0.76rem; font-weight: 800;">
                            PICKUP #{v_pid} · {v_cat}
                        </span>
                        <span style="color: #6D8578; font-size: 0.82rem; font-weight: 600;">
                            Date: {v_date} &nbsp;·&nbsp; Confidence: {v_conf}%
                        </span>
                    </div>
                    <div style="margin-top: 0.55rem; color: #1F3A2C; font-size: 0.92rem; line-height: 1.5;">
                        <b>Description:</b> {v_desc}
                    </div>
                </div>
                """)

# -----------------------------------------------------------------------------
# Collector Image Input Helpers (Upload Image & Browser Webcam Capture)
# -----------------------------------------------------------------------------
MAX_INSPECTION_IMAGE_BYTES = 10 * 1024 * 1024  # 10 MB
ALLOWED_INSPECTION_FORMATS = {"JPEG", "PNG", "WEBP"}


def _validate_inspection_image(uploaded_file):
    """
    Validate an uploaded or camera-captured image file.
    Checks non-empty payload, size limit, image integrity (via Pillow), and allowed formats.
    Returns (is_valid: bool, result_or_error: dict | str).
    """
    if uploaded_file is None:
        return False, "No image provided."

    try:
        raw_bytes = uploaded_file.getvalue()
    except Exception:
        return False, "Could not read the selected file. Please try again."

    if not raw_bytes:
        return False, "The selected image file is empty. Please choose a valid photograph."

    if len(raw_bytes) > MAX_INSPECTION_IMAGE_BYTES:
        size_mb = len(raw_bytes) / (1024 * 1024)
        return False, f"Image is too large ({size_mb:.1f} MB). Please upload an image under 10 MB."

    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            img_format = (img.format or "").upper()
            width, height = img.size
            img.verify()
    except (UnidentifiedImageError, OSError, ValueError):
        return False, "Invalid or corrupted image file. Please select a valid JPG, PNG, or WEBP photograph."

    if img_format not in ALLOWED_INSPECTION_FORMATS:
        return False, f"Unsupported image format '{img_format or 'unknown'}'. Allowed formats: JPG, PNG, WEBP."

    if width <= 0 or height <= 0:
        return False, "Invalid image dimensions. Please capture or upload another photo."

    return True, {
        "bytes": raw_bytes,
        "filename": getattr(uploaded_file, "name", "waste_photo.jpg") or "waste_photo.jpg",
        "format": img_format,
        "width": width,
        "height": height,
        "size_kb": round(len(raw_bytes) / 1024, 1),
    }


def _render_ai_inspection_result_card(result):
    """Render structured Gemini Vision inspection result using WasteDash eco-card styling."""
    status = str(result.get("status", "uncertain")).lower()
    conf_pct = int(round(float(result.get("confidence_score", 0.0)) * 100))
    category_raw = str(result.get("violation_category", "uncertain")).replace("_", " ").title()
    anomaly_desc = html.escape(str(result.get("anomaly_description", "None")))
    explanation = html.escape(str(result.get("explanation", "")))
    visible_items = result.get("visible_items") or []
    items_str = ", ".join(html.escape(str(i)) for i in visible_items) if visible_items else "No specific waste items clearly identified"
    model_used = html.escape(str(result.get("model") or "Gemini Vision"))
    source_tag = (
        "AI Vision"
        if result.get("source") == "gemini"
        else "Manual Check"
        if result.get("source") == "manual" or result.get("manual_check")
        else "Fallback · Manual Check Available"
    )
    assessment_label = (
        "Manual verification"
        if result.get("source") == "manual" or result.get("manual_check")
        else f"Confidence: {conf_pct}% &nbsp;·&nbsp; {source_tag} ({model_used})"
    )

    status_styles = {
        "confirmed": ("#FFEBEE", "#C62828", "#C62828", "VIOLATION CONFIRMED"),
        "not_detected": ("#E8F5E9", "#2E7D32", "#2E7D32", "NO VIOLATION DETECTED"),
        "uncertain": ("#FFF8E1", "#E65100", "#F57C00", "UNCERTAIN — MANUAL CHECK NEEDED"),
    }
    badge_bg, badge_fg, border_col, badge_label = status_styles.get(
        status, ("#FFF8E1", "#E65100", "#F57C00", "UNCERTAIN")
    )

    violation_note = ""
    if status == "confirmed":
        v_count = result.get("customer_violation_count")
        is_new = result.get("counted_as_new_violation")
        if v_count is not None:
            note_text = (
                f"Logged as confirmed violation for this pickup (Customer distinct-pickup violations: {v_count})."
                if is_new
                else f"Additional photo preserved in history — this pickup is already counted once (Customer distinct-pickup violations: {v_count})."
            )
            if result.get("customer_suspended"):
                exp = result.get("suspension_expires_at") or ""
                note_text += f" Customer flagged & automatically suspended for 3 minutes (until {exp})."
            violation_note = f"<div style='margin-top: 0.45rem; font-size: 0.83rem; color: #B71C1C; font-weight: 600;'>{html.escape(note_text)}</div>"

    render_html(f"""
    <div class="eco-card" style="margin: 0.7rem 0; border-left: 5px solid {border_col}; padding: 1.2rem 1.4rem;">
        <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px;">
            <span style="background: {badge_bg}; color: {badge_fg}; padding: 0.32rem 0.85rem; border-radius: 999px; font-size: 0.78rem; font-weight: 800;">
                {badge_label}
            </span>
            <span style="background: #F4F9F5; color: #1B4332; padding: 0.28rem 0.75rem; border-radius: 999px; font-size: 0.78rem; font-weight: 700;">
                {assessment_label}
            </span>
        </div>
        <div style="margin-top: 0.85rem; font-size: 0.9rem; line-height: 1.55; color: #1F3A2C;">
            <div><b>Violation Category:</b> {html.escape(category_raw)}</div>
            <div><b>Anomaly Description:</b> {anomaly_desc}</div>
            <div><b>Visible Items:</b> {items_str}</div>
            <div style="margin-top: 0.55rem; background: #F8FAF7; border-radius: 10px; padding: 0.65rem 0.9rem; color: #355245;">
                <b>Explanation:</b> {explanation}
            </div>
            {violation_note}
        </div>
    </div>
    """)


def _make_inspection_preview(photo_bytes):
    with Image.open(io.BytesIO(photo_bytes)) as image:
        image.thumbnail((720, 260), Image.Resampling.LANCZOS)
        preview_width = image.width
        image_format = (image.format or "JPEG").upper()
        if image_format == "JPEG":
            image = image.convert("RGB")
        output = io.BytesIO()
        image.save(output, format=image_format)
    return output.getvalue(), preview_width


def _inspection_type_key(waste_type):
    return str(waste_type).strip().casefold().replace(" ", "_")


def _booking_inspection_items(booking):
    items = booking.get("waste_items")
    if isinstance(items, list) and items:
        return [
            {
                "waste_type": str(item.get("waste_type") or "").strip(),
                "quantity": str(item.get("quantity") or "").strip(),
            }
            for item in items
            if isinstance(item, dict) and str(item.get("waste_type") or "").strip()
        ]
    return [
        {"waste_type": item.strip(), "quantity": str(booking.get("quantity") or "")}
        for item in str(booking.get("waste_type") or "").split("+")
        if item.strip()
    ]


def _queue_collector_inspection(bid, waste_type, photos):
    type_key = _inspection_type_key(waste_type)
    st.session_state[f"insp_pending_{bid}_{type_key}"] = {
        "photos": [dict(photo) for photo in photos],
        "waste_type": waste_type,
    }
    st.session_state[f"insp_running_{bid}_{type_key}"] = True


def _start_collector_retake(bid, waste_type):
    type_key = _inspection_type_key(waste_type)
    st.session_state[f"insp_retake_{bid}_{type_key}"] = True
    st.session_state.setdefault("collector_inspection_drafts", {}).setdefault(bid, {})[waste_type] = []


def _cancel_collector_retake(bid, waste_type):
    type_key = _inspection_type_key(waste_type)
    if st.session_state.get("collector_camera_owner") == (str(bid), type_key):
        _close_collector_camera()
    retake_key = f"insp_retake_{bid}_{type_key}"
    st.session_state[retake_key] = False
    st.session_state.setdefault("collector_inspection_drafts", {}).setdefault(bid, {})[waste_type] = []
    for mode in ("upload", "camera"):
        nonce_key = f"insp_{mode}_nonce_{bid}_{type_key}"
        st.session_state[nonce_key] = st.session_state.get(nonce_key, 0) + 1


def _add_collector_uploads(bid, waste_type, widget_key, nonce_key):
    photos = st.session_state.collector_inspection_drafts[bid][waste_type]
    existing = {photo["bytes"] for photo in photos}
    errors = []
    for uploaded_file in st.session_state.get(widget_key, []):
        valid, payload = _validate_inspection_image(uploaded_file)
        if not valid:
            errors.append(f"{html.escape(uploaded_file.name)}: {payload}")
        elif payload["bytes"] not in existing:
            payload["source"] = "upload"
            photos.append(payload)
            existing.add(payload["bytes"])
    # Consume this selection once, so thumbnail removal survives later reruns.
    st.session_state[nonce_key] = st.session_state.get(nonce_key, 0) + 1
    st.session_state[f"{nonce_key}_errors"] = errors


def _render_inspection_thumbnails(photos, bid, waste_type, removable=False):
    type_key = _inspection_type_key(waste_type)
    with st.container(horizontal=True):
        for index, photo in enumerate(photos):
            with st.container(width=150):
                preview, width = _make_inspection_preview(photo["bytes"])
                st.image(preview, width=min(width, 140))
                st.caption(f"Photo {index + 1} ({photo.get('source', 'upload')}): "
                           f"{html.escape(photo['filename'])}")
                if removable:
                    st.button(
                        "Remove",
                        key=f"insp_remove_photo_{bid}_{type_key}_{index}",
                        on_click=_remove_collector_draft_photo,
                        args=(bid, waste_type, index),
                    )


def _remove_collector_draft_photo(bid, waste_type, photo_index):
    drafts = st.session_state.setdefault("collector_inspection_drafts", {}).setdefault(bid, {})
    photos = drafts.get(waste_type, [])
    if 0 <= photo_index < len(photos):
        photos.pop(photo_index)


def _render_compact_inspection_result(result):
    status = str(result.get("ai_result") or result.get("status") or "uncertain").lower()
    label = {
        "confirmed": "Violation confirmed",
        "not_detected": "No violation detected",
        "uncertain": "Needs review",
    }.get(status, "Needs review")
    st.markdown(f"**Result:** {label}")
    explanation = html.escape(str(result.get("explanation") or ""))
    if explanation:
        st.markdown(explanation)
    visible_items = result.get("visible_items") or []
    if visible_items:
        st.caption("Visible: " + ", ".join(html.escape(str(value)) for value in visible_items))
    if result.get("manual_check"):
        st.caption("Resolved by collector manual check.")


def _render_collector_image_input(booking, pickup_inspections=None):
    """
    Render a photo-submission workflow for every waste type in an active pickup.
    """
    bid = booking["id"]
    if "collector_inspection_photos" not in st.session_state:
        st.session_state.collector_inspection_photos = {}
    if "collector_inspection_drafts" not in st.session_state:
        st.session_state.collector_inspection_drafts = {}
    items = _booking_inspection_items(booking)
    if not items:
        st.error("This pickup has no valid waste types to inspect.")
        return

    photos_by_type = st.session_state.collector_inspection_photos.get(bid, {})
    if not isinstance(photos_by_type, dict):
        photos_by_type = {}
    for waste_type in list(photos_by_type):
        stored_photos = photos_by_type[waste_type]
        if isinstance(stored_photos, dict) and "bytes" in stored_photos:
            photos_by_type[waste_type] = [stored_photos]
        elif not isinstance(stored_photos, list):
            photos_by_type[waste_type] = []
    drafts_by_type = st.session_state.collector_inspection_drafts.get(bid, {})
    if not isinstance(drafts_by_type, dict):
        drafts_by_type = {}
    st.session_state.collector_inspection_photos[bid] = photos_by_type
    st.session_state.collector_inspection_drafts[bid] = drafts_by_type

    submissions_by_type = db.get_inspection_submissions_by_type(
        booking,
        pickup_inspections or [],
        collector_id=user["id"],
    )

    pending_waste_types = db.get_pending_waste_types(bid, user["id"])
    checked_count = max(0, len(items) - len(pending_waste_types))
    st.markdown(f"**{checked_count} of {len(items)} type{'s' if len(items) != 1 else ''} checked**")
    st.progress(checked_count / len(items))

    for item in items:
        waste_type = item["waste_type"]
        type_key = _inspection_type_key(waste_type)
        running_key = f"insp_running_{bid}_{type_key}"
        pending_key = f"insp_pending_{bid}_{type_key}"
        retake_key = f"insp_retake_{bid}_{type_key}"
        upload_nonce_key = f"insp_upload_nonce_{bid}_{type_key}"
        camera_nonce_key = f"insp_camera_nonce_{bid}_{type_key}"
        upload_nonce = st.session_state.get(upload_nonce_key, 0)
        camera_nonce = st.session_state.get(camera_nonce_key, 0)
        photo_history = submissions_by_type.get(waste_type.casefold(), {})
        latest_submission = photo_history.get("latest")
        latest_resolved_submission = photo_history.get("latest_resolved")
        visible_submission = latest_resolved_submission or latest_submission
        is_resolved = latest_resolved_submission is not None
        result_status = str((visible_submission or {}).get("status") or "").lower()
        draft_photos = drafts_by_type.setdefault(waste_type, [])
        is_retaking = bool(st.session_state.get(retake_key, False))

        if result_status == "confirmed":
            status_label, status_color, status_bg = "Violation", "#B42318", "#FEE4E2"
        elif result_status == "not_detected":
            status_label, status_color, status_bg = "Clean", "#16794B", "#E8F5E9"
        elif result_status == "uncertain":
            status_label, status_color, status_bg = "Needs review", "#8A5A00", "#FFF4CC"
        else:
            status_label, status_color, status_bg = "Pending", "#52665A", "#EEF2EF"

        card_key = f"inspection_card_{bid}_{type_key}"
        with st.container(key=card_key, border=True):
            render_html(
                f"<div style='display:flex;align-items:center;justify-content:space-between;gap:0.75rem;flex-wrap:wrap;'>"
                f"<div style='font-size:1.1rem;font-weight:700;color:#16382B;line-height:1.35;'>"
                f"{html.escape(waste_type)} · {html.escape(item['quantity'])}</div>"
                f"<span style='display:inline-block;background:{status_bg};color:{status_color};"
                f"padding:0.35rem 0.7rem;border-radius:999px;font-size:0.78rem;font-weight:700;"
                f"white-space:nowrap;'>{status_label}</span></div>"
            )

            if is_resolved:
                saved_photos = photos_by_type.get(waste_type, [])
                if saved_photos:
                    _render_inspection_thumbnails(saved_photos, bid, waste_type)
                else:
                    for photo_index, record in enumerate(
                        (visible_submission or {}).get("records", []),
                        start=1,
                    ):
                        filename = (record.get("image_meta") or {}).get("filename") or "Photo unavailable"
                        st.caption(f"Photo {photo_index}: {html.escape(str(filename))}")
                result_label = (
                    "Violation: at least one photo shows a segregation issue."
                    if result_status == "confirmed"
                    else "Clean: every photo in the submission was clean."
                )
                render_html(f"""
                <div style="background:#d8ead9;border:1px solid #cfdfcf;border-radius:12px;
                            padding:0.85rem 1rem;color:#14422a;font-weight:600;">
                    {result_label}
                </div>
                """)
                with st.expander(
                    "Photo inspection details",
                    expanded=False,
                    key=f"insp_details_{bid}_{type_key}",
                ):
                    for photo_index, record in enumerate(
                        (visible_submission or {}).get("records", []),
                        start=1,
                    ):
                        st.markdown(f"**Photo {photo_index}**")
                        _render_compact_inspection_result(record)
                if not is_retaking:
                    st.button(
                        "Retake photos",
                        key=f"insp_retake_button_{bid}_{type_key}",
                        on_click=_start_collector_retake,
                        args=(bid, waste_type),
                    )

            if latest_submission and not latest_submission["resolved"]:
                unclear_names = ", ".join(
                    html.escape(name) for name in latest_submission["unclear_photos"]
                )
                previous_result_note = (
                    " The previous resolved result remains in effect."
                    if is_resolved
                    else ""
                )
                st.warning(
                    f"Needs review: {unclear_names or 'some photos were not resolved'}. "
                    "Add replacement photos and inspect them as a new submission."
                    + previous_result_note
                )
                with st.expander(
                    "Latest submission photo results",
                    expanded=False,
                    key=f"insp_latest_submission_{bid}_{type_key}",
                ):
                    for photo_index, record in enumerate(latest_submission["records"], start=1):
                        filename = (record.get("image_meta") or {}).get("filename") or "Unnamed photo"
                        st.markdown(f"**Photo {photo_index}: {html.escape(str(filename))}**")
                        _render_compact_inspection_result(record)

            if not is_resolved or is_retaking:
                if is_retaking:
                    st.button(
                        "Cancel retake",
                        key=f"insp_cancel_retake_{bid}_{type_key}",
                        on_click=_cancel_collector_retake,
                        args=(bid, waste_type),
                    )
                photo_method = st.radio(
                    "Photo method",
                    ("Upload photo", "Take photo"),
                    horizontal=True,
                    label_visibility="collapsed",
                    key=f"insp_photo_method_{bid}_{type_key}",
                    on_change=_close_collector_camera,
                )
                camera_notice_key = f"insp_camera_notice_{bid}_{type_key}"
                camera_notice = st.session_state.pop(camera_notice_key, None)
                if camera_notice:
                    st.warning(camera_notice)

                if photo_method == "Upload photo":
                    upload_key = f"insp_upload_{bid}_{type_key}_{upload_nonce}"
                    st.file_uploader(
                        f"Upload {waste_type} photos (JPG, PNG, WEBP, max 10 MB each)",
                        type=["jpg", "jpeg", "png", "webp"],
                        accept_multiple_files=True,
                        key=upload_key,
                        max_upload_size=10,
                        on_change=_add_collector_uploads,
                        args=(bid, waste_type, upload_key, upload_nonce_key),
                    )
                    for error in st.session_state.pop(f"{upload_nonce_key}_errors", []):
                        st.error(error)
                else:
                    camera_open_key = _inspection_camera_open_key(bid, type_key)
                    camera_is_open = (
                        bool(st.session_state.get(camera_open_key, False))
                        and st.session_state.get("collector_camera_owner") == (str(bid), type_key)
                    )
                    if not camera_is_open:
                        st.button(
                            "Open camera",
                            key=f"insp_open_camera_{bid}_{type_key}",
                            on_click=_open_collector_camera,
                            args=(bid, type_key),
                        )
                    else:
                        st.button(
                            "Close camera",
                            key=f"insp_close_camera_{bid}_{type_key}",
                            on_click=_close_collector_camera,
                        )
                        camera_file = st.camera_input(
                            f"Take photo — capture a {waste_type} photo",
                            key=f"insp_camera_{bid}_{type_key}_{camera_nonce}",
                        )
                        if camera_file is not None:
                            is_valid, payload = _validate_inspection_image(camera_file)
                            if not is_valid:
                                st.error(payload)
                            else:
                                payload["source"] = "camera"
                                existing_bytes = {photo["bytes"] for photo in draft_photos}
                                if payload["bytes"] in existing_bytes:
                                    st.session_state[camera_notice_key] = (
                                        f"{payload['filename']} is already in this submission."
                                    )
                                else:
                                    draft_photos.append(payload)
                                _close_collector_camera()
                                st.rerun()

                is_running = bool(st.session_state.get(running_key))
                if draft_photos:
                    _render_inspection_thumbnails(draft_photos, bid, waste_type, removable=True)
                    st.button(
                        f"Inspect photos ({len(draft_photos)})",
                        key=f"insp_submit_{bid}_{type_key}",
                        type="primary",
                        use_container_width=True,
                        disabled=is_running,
                        on_click=_queue_collector_inspection,
                        args=(bid, waste_type, draft_photos),
                    )

                if is_running:
                    pending = st.session_state[pending_key]
                    inspection_progress = st.progress(
                        0.0,
                        text=f"0 of {len(pending['photos'])} checked",
                    )

                    def _update_inspection_progress(done, total):
                        inspection_progress.progress(
                            done / total,
                            text=f"{done} of {total} checked",
                        )

                    try:
                        with st.spinner(f"Analyzing {waste_type} photo submission..."):
                            submission_result = inspection_service.inspect_booking_waste_submission(
                                collector_id=user["id"],
                                booking_id=bid,
                                photos=[
                                    {
                                        "bytes": photo["bytes"],
                                        "filename": photo["filename"],
                                        "image_source": photo.get("source", "upload"),
                                    }
                                    for photo in pending["photos"]
                                ],
                                waste_type=pending["waste_type"],
                                progress_callback=_update_inspection_progress,
                            )
                        if submission_result["resolved"]:
                            resolved_photos = [dict(photo) for photo in pending["photos"]]
                            for photo in resolved_photos:
                                photo["submitted_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                            photos_by_type[waste_type] = resolved_photos
                            st.session_state[retake_key] = False
                        drafts_by_type[waste_type] = []
                        st.session_state[upload_nonce_key] = upload_nonce + 1
                        st.session_state[camera_nonce_key] = camera_nonce + 1
                        if is_resolved and not submission_result["resolved"]:
                            st.session_state.toast_msg = (
                                f"{waste_type} retake needs review. The previous successful result is kept; "
                                "remove or replace unclear photos."
                            )
                        else:
                            st.session_state.toast_msg = (
                                f"{waste_type} photo submission for Pickup #{bid}: "
                                f"{submission_result['status'].replace('_', ' ').title()}"
                            )
                        st.rerun()
                    except inspection_service.InspectionDuplicateError as exc:
                        st.warning(str(exc))
                    except inspection_service.InspectionError as exc:
                        st.error(str(exc))
                    finally:
                        inspection_progress.empty()
                        st.session_state[running_key] = False
                        st.session_state.pop(pending_key, None)

            if latest_submission and not latest_submission["resolved"]:
                for record in latest_submission["records"]:
                    if (
                        record.get("source") != "fallback"
                        or record.get("error_code") not in db.MANUAL_CHECK_ERROR_CODES
                        or record.get("ai_result") != "uncertain"
                    ):
                        continue
                    filename = (record.get("image_meta") or {}).get("filename") or "Unclear photo"
                    with st.expander(
                        f"Manual check · {filename}",
                        expanded=False,
                        key=f"insp_manual_{bid}_{type_key}_{record['inspection_id']}",
                    ):
                        violation_categories = sorted(
                            gemini_vision_service.VALID_VIOLATION_CATEGORIES - {"none", "uncertain"}
                        )
                        manual_category = st.selectbox(
                            f"Manual violation category for {waste_type}",
                            violation_categories,
                            format_func=lambda value: value.replace("_", " ").title(),
                            key=f"insp_manual_category_{bid}_{type_key}_{record['inspection_id']}",
                        )
                        clean_col, violation_col = st.columns(2, vertical_alignment="center")
                        with clean_col:
                            clean_clicked = st.button(
                                "No violation",
                                key=f"insp_manual_clean_{bid}_{type_key}_{record['inspection_id']}",
                                use_container_width=True,
                            )
                        with violation_col:
                            violation_clicked = st.button(
                                "Confirm violation",
                                key=f"insp_manual_violation_{bid}_{type_key}_{record['inspection_id']}",
                                use_container_width=True,
                            )
                        if clean_clicked:
                            try:
                                inspection_service.resolve_inspection_manual_check(
                                    collector_id=user["id"],
                                    booking_id=bid,
                                    inspection_id=record["inspection_id"],
                                    status="not_detected",
                                )
                                st.rerun()
                            except inspection_service.InspectionError as exc:
                                st.error(str(exc))
                        if violation_clicked:
                            try:
                                inspection_service.resolve_inspection_manual_check(
                                    collector_id=user["id"],
                                    booking_id=bid,
                                    inspection_id=record["inspection_id"],
                                    status="confirmed",
                                    violation_category=manual_category,
                                )
                                st.rerun()
                            except inspection_service.InspectionError as exc:
                                st.error(str(exc))

    pending_waste_types = db.get_pending_waste_types(bid, user["id"])
    if pending_waste_types:
        st.warning("Pending inspection results: " + ", ".join(pending_waste_types))
    else:
        st.caption("Every booked waste type has a resolved inspection.")
    if st.button(
        "Complete pickup",
        key=f"complete_pickup_{bid}",
        type="primary",
        use_container_width=True,
        disabled=bool(pending_waste_types),
    ):
        completed_ok = db.complete_booking(bid, user["id"])
        if completed_ok:
            st.session_state.get("collector_inspection_photos", {}).pop(bid, None)
            st.session_state.get("collector_inspection_results", {}).pop(bid, None)
            st.session_state.get("collector_inspection_drafts", {}).pop(bid, None)
            st.session_state.toast_msg = f"Pickup #{bid} completed and logged."
            st.rerun()
        else:
            pending_waste_types = db.get_pending_waste_types(bid, user["id"])
            if pending_waste_types:
                st.warning(
                    "Complete each waste-type inspection before completing this pickup: "
                    + ", ".join(pending_waste_types)
                )
            else:
                st.error("Pickup could not be completed. Refresh and verify that it is still assigned to you.")


@st.dialog("AI Waste Inspection Required")
def _show_inspection_required_popup():
    st.warning("Required: Upload or capture a waste photograph and submit it for AI inspection above to unlock 'Complete Pickup'.")


def _render_collector_navbar(coll_tab, open_count, active_count, completed_count, inspection_count):
    with st.container(key="wastedash_nav"):
        nav_brand, nav_links = st.columns([0.75, 2.8], vertical_alignment="center")
        with nav_brand:
            render_html('<div class="wastedash-brand">WasteDash</div>')

        with nav_links:
            collector_nav_items = (
                ("open", f"Open Requests ({open_count})", "nav_collector_open"),
                ("active", f"In-Progress ({active_count})", "nav_collector_active"),
                ("completed", f"Completed", "nav_collector_completed"),
                ("inspections", f"AI History", "nav_collector_inspections"),
            )
            nav_columns = st.columns(
                [len(label) + 4 for _, label, _ in collector_nav_items] + [len("Logout") + 4],
                vertical_alignment="center",
            )
            for column, (tab_name, label, key) in zip(nav_columns, collector_nav_items):
                with column:
                    st.button(
                        label,
                        key=key,
                        type="primary" if coll_tab == tab_name else "secondary",
                        use_container_width=True,
                        on_click=_set_page,
                        args=(_COLLECTOR_PAGE_BY_TAB[tab_name],),
                    )

            with nav_columns[4]:
                if st.button("Logout", key="nav_logout", use_container_width=True):
                    logout()


# -----------------------------------------------------------------------------
# PAGE 5: Collector Dashboard & Work Queue
# -----------------------------------------------------------------------------
def render_collector_dashboard():
    if not is_collector_user(user):
        navigate_to("CustomerDashboard")
        return

    if not is_quiz_passed(user):
        st.session_state.toast_msg = "Please complete the mandatory Collector Onboarding Quiz first."
        navigate_to("Tutorial")
        return

    first_name = user["name"].split()[0]
    online = bool(user["online_status"]) if "online_status" in user.keys() else True

    coll_tab = _COLLECTOR_TAB_BY_PAGE.get(st.session_state.current_page)
    if coll_tab is None:
        coll_tab = "open"
        st.session_state.current_page = _COLLECTOR_PAGE_BY_TAB[coll_tab]

    open_requests = db.get_open_bookings() if online else []
    my_collections = db.get_collector_bookings(user["id"])
    collector_inspections = inspection_service.get_collector_inspection_history(user["id"])
    active_jobs = [b for b in my_collections if b["status"] in db.ACTIVE_BOOKING_STATUSES]
    completed_jobs = [b for b in my_collections if b["status"] in db.COMPLETED_BOOKING_STATUSES]
    estimated_earnings = len(completed_jobs) * 75  # Estimated projection (INR 75 avg per pickup)
    camera_owner = st.session_state.get("collector_camera_owner")
    if camera_owner and (
        coll_tab != "active"
        or str(camera_owner[0]) not in {str(job["id"]) for job in active_jobs}
    ):
        _close_collector_camera()

    _render_collector_navbar(
        coll_tab,
        len(open_requests),
        len(active_jobs),
        len(completed_jobs),
        len(collector_inspections),
    )

    if coll_tab == "open":
        render_html(f"""
        <div class="partner-portal-hero" style="background: #0F291E; border-radius: 12px; padding: 1.75rem 2rem; color: white; margin-bottom: 1.5rem; border: 1px solid #1E3D30; box-shadow: 0 1px 3px rgba(0,0,0,0.06);">
            <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 14px;">
                <div>
                    <span class="role-badge role-badge-collector" style="margin-bottom: 0.5rem;">COLLECTION PARTNER HUB</span>
                    <h1 style="color: white; margin: 0.25rem 0 0.4rem 0; font-size: clamp(1.6rem, 2.8vw, 2.1rem); font-weight: 700; letter-spacing: -0.02em;">Partner Portal — {first_name}</h1>
                    <p style="color: #CBD5E1; font-size: 0.925rem; margin: 0; max-width: 580px;">
                        Accept neighborhood pickup jobs, navigate to collection addresses, and verify segregation at the doorstep.
                    </p>
                </div>
                <div style="background: rgba(255,255,255,0.08); border-radius: 8px; padding: 0.75rem 1.25rem; border: 1px solid rgba(255,255,255,0.14); text-align: center;">
                    <div style="font-size: 0.7rem; color: #94A3B8; font-weight: 600; text-transform: uppercase;">Duty Status</div>
                    <div style="font-size: 1.15rem; font-weight: 700; color: {'#4ADE80' if online else '#FBBF24'}; margin-top: 2px;">
                        {'ONLINE & READY' if online else 'OFFLINE (PAUSED)'}
                    </div>
                </div>
            </div>
        </div>
        """)

        new_online = st.toggle("Accepting New Collection Requests (Online Duty)", value=online)
        st.caption("Turn this off when taking a break or outside working hours.")
        if new_online != online:
            db.set_collector_online_status(user["id"], new_online)
            st.rerun()

        render_html("<div style='height: 0.8rem;'></div>")

        m1, m2, m3, m4 = st.columns(4)
        with m1:
            render_html(f"""
            <div class="metric-box">
                <div class="metric-box-title">Nearby Open Requests</div>
                <div class="metric-box-value">{len(open_requests)}</div>
                <div class="metric-box-sub">{'Available to accept' if new_online else 'Turn duty online to view'}</div>
            </div>
            """)
        with m2:
            render_html(f"""
            <div class="metric-box">
                <div class="metric-box-title">Active Assigned Jobs</div>
                <div class="metric-box-value">{len(active_jobs)}</div>
                <div class="metric-box-sub">In progress today</div>
            </div>
            """)
        with m3:
            render_html(f"""
            <div class="metric-box">
                <div class="metric-box-title">Completed Collections</div>
                <div class="metric-box-value">{len(completed_jobs)}</div>
                <div class="metric-box-sub">Successfully recycled</div>
            </div>
            """)
        with m4:
            render_html(f"""
            <div class="metric-box">
                <div class="metric-box-title">Estimated Earnings</div>
                <div class="metric-box-value" style="color: #2E7D32;">INR {estimated_earnings}</div>
                <div class="metric-box-sub">Estimated (~INR 75/trip)</div>
            </div>
            """)

        render_html("<div style='height: 1.5rem;'></div>")

        if not new_online:
            st.info("You are currently OFFLINE. Toggle 'Accepting New Collection Requests' to Online above to see available requests.")
        elif not open_requests:
            render_html("""
            <div class="eco-card" style="text-align: center; padding: 2.8rem 2rem;">
                <h3 style="color: #16382B;">All Caught Up in Your Neighborhood</h3>
                <p style="color: #52796F; max-width: 440px; margin: 0 auto;">
                    There are no unassigned pickup requests right now. New requests will appear here as soon as residents book.
                </p>
            </div>
            """)
        else:
            # Check if this collector already has an active job
            has_active = db.collector_has_active_job(user["id"])

            if has_active:
                render_html("""
                <div style="background: #FFF8E1; border: 1px solid #FFD54F; border-radius: 14px; padding: 1rem 1.4rem; margin-bottom: 1.4rem; color: #6D4C00; font-size: 0.95rem;">
                    <b>One Job at a Time:</b> You already have an active job in progress. Complete or hand over your current pickup before accepting a new one.
                </div>
                """)

            st.markdown("### Available Pickup Requests Near You")
            st.caption("Review address and waste type. Click 'Accept Pickup' to claim. (First collector to accept gets the job.)")

            for b in open_requests:
                render_html(f"""
                <div class="eco-card" style="margin-bottom: 1.2rem; border-top: 4px solid #2D6A4F;">
                    <div style="display: flex; justify-content: space-between; align-items: flex-start; flex-wrap: wrap;">
                        <div>
                            <span class="category-badge wet" style="background:#EAF7EE; color:#1B4332;">OPEN REQUEST · #{b['id']}</span>
                            <h3 style="color: #16382B; margin: 0.5rem 0 0.2rem 0; font-size: 1.35rem;">
                                {b['waste_type']} ({b['quantity']})
                            </h3>
                            <div style="color: #52796F; font-size: 0.84rem;">
                                {html.escape(_format_booking_waste_items(b))}
                            </div>
                            <div style="color: #2D6A4F; font-weight: 700; font-size: 0.95rem;">
                                Date: {b['pickup_date']} &nbsp;|&nbsp; Slot: {b['pickup_slot']}
                            </div>
                        </div>
                        <div style="text-align: right;">
                            <div style="background: #E8F5E9; border-radius: 12px; padding: 0.5rem 0.9rem; display: inline-block;">
                                <div style="font-size: 1.15rem; font-weight: 800; color: #2E7D32;">INR 60 - 80</div>
                                <div style="font-size: 0.72rem; color: #43A047; font-weight: 600;">EST. PAYOUT</div>
                            </div>
                        </div>
                    </div>

                    <div style="background: #F8FAF7; border-radius: 12px; padding: 0.9rem 1.1rem; margin: 1rem 0; font-size: 0.9rem;">
                        <div><b>Address:</b> {b['address']}</div>
                        <div><b>Resident:</b> {b['customer_name']} {f'({b["customer_contact"]})' if b['customer_contact'] else ''}</div>
                        {f"<div style='margin-top: 4px;'><b>Resident Note:</b> {b['notes']}</div>" if b['notes'] else ""}
                    </div>
                </div>
                """)

                render_html("<div style='height: 0.4rem;'></div>")
                if has_active:
                    st.button(
                        f"Accept Pickup #{b['id']} (Complete active job first)",
                        key=f"accept_job_disabled_{b['id']}",
                        disabled=True,
                        use_container_width=True,
                    )
                else:
                    # Concurrency-safe atomic Accept button (backend enforces 1 active job & single assignment)
                    if st.button(f"Accept Pickup #{b['id']}", key=f"accept_job_{b['id']}", type="primary", use_container_width=True):
                        if db.collector_has_active_job(user["id"]):
                            st.error("You already have an active pickup in progress. Complete your current pickup before accepting another.")
                        else:
                            success = db.accept_booking(b["id"], user["id"])
                            if success:
                                st.session_state.current_page = _COLLECTOR_PAGE_BY_TAB["active"]
                                st.session_state.toast_msg = f"Pickup #{b['id']} accepted and moved to In-Progress Jobs."
                                st.rerun()
                            else:
                                st.error(f"Pickup #{b['id']} is no longer available (already claimed or you have an active job).")
                                st.rerun()
                render_html("<div style='height: 1.4rem;'></div>")

    elif coll_tab == "active":
        if not active_jobs:
            render_html("""
            <div class="eco-card" style="text-align: center; padding: 2.8rem 2rem;">
                <h3 style="color: #16382B;">No Active Pickups in Progress</h3>
                <p style="color: #52796F; max-width: 440px; margin: 0 auto;">
                    Accept a request from the Open Requests tab to start a doorstep collection.
                </p>
            </div>
            """)
        else:
            for b in active_jobs:
                active_pickup_key = f"active_pickup_{b['id']}"
                with st.container(key=active_pickup_key):
                    st.markdown("### Your Active In-Progress Pickup")
                    nav = navigation_utils.get_authorized_navigation_details(b, user)
                    pickup_addr_display = (
                        html.escape(nav["address"])
                        if nav["address"]
                        else "<span style='color: #B71C1C;'>Pickup address not provided by customer.</span>"
                    )
                    render_html(f"""
                    <div class="eco-card" style="margin: 0; border-left: 6px solid #0277BD;">
                        <div style="display: flex; justify-content: space-between; align-items: flex-start; flex-wrap: wrap; gap: 10px;">
                            <div>
                                <span style="background: #E1F5FE; color: #0277BD; padding: 0.35rem 0.85rem; border-radius: 999px; font-size: 0.78rem; font-weight: 700;">
                                    IN PROGRESS · ASSIGNED TO YOU
                                </span>
                                <h3 style="color: #16382B; margin: 0.6rem 0 0.2rem 0; font-size: 1.35rem;">
                                    Pickup #{b['id']} · {html.escape(str(b['waste_type']))}
                                </h3>
                                <div style="color: #52796F; font-size: 0.92rem;">
                                    Date: {html.escape(str(b['pickup_date']))} &nbsp;|&nbsp; Slot: {html.escape(str(b['pickup_slot']))} &nbsp;|&nbsp; Volume: {html.escape(str(b['quantity']))}
                                </div>
                                <div style="color: #52796F; font-size: 0.84rem;">
                                    Waste types &amp; quantities: {html.escape(_format_booking_waste_items(b))}
                                </div>
                            </div>
                        </div>

                        <div style="background: #F8FAF7; border-radius: 12px; padding: 0.9rem 1.1rem; margin: 1rem 0 0; font-size: 0.9rem;">
                            <div><b>Pickup Address:</b> {pickup_addr_display}</div>
                            <div style="margin-top: 4px;"><b>Resident Contact:</b> {html.escape(str(b['customer_name']))} · Phone: <b>{html.escape(str(b['customer_contact']))}</b></div>
                            {f"<div style='margin-top: 4px;'><b>Entry Note:</b> {html.escape(str(b['notes']))}</div>" if b.get('notes') else ""}
                        </div>
                    </div>
                    """)

                    if nav["allowed"]:
                        if nav["url"]:
                            st.link_button(
                                "Navigate to Pickup",
                                nav["url"],
                                type="primary",
                                use_container_width=True,
                            )
                        else:
                            st.warning("Pickup address is missing for this booking. Please contact the resident before navigating.")

                    # Live GPS sharing (10s browser Geolocation -> FastAPI; never completes pickup)
                    gps_ui.render_collector_gps_broadcaster(pickup_id=b["id"], user=user, booking=b)
                    pickup_inspections = [
                        ins for ins in collector_inspections if str(ins.get("pickup_id")) == str(b["id"])
                    ]

                    # Doorstep AI waste inspection (uploading/capturing/analyzing NEVER completes the pickup)
                    _render_collector_image_input(b, pickup_inspections)

    elif coll_tab == "completed":
        if not completed_jobs:
            render_html("""
            <div class="eco-card" style="text-align: center; padding: 2.8rem 2rem;">
                <h3 style="color: #16382B;">No Completed Pickups Yet</h3>
                <p style="color: #52796F; max-width: 440px; margin: 0 auto;">
                    Completed pickups will be logged here alongside your estimated payout calculations.
                </p>
            </div>
            """)
        else:
            st.markdown(f"### Completed Collection History ({len(completed_jobs)})")
            st.caption("Note: Payout figures are estimated projections based on trip volume and waste category.")

            for b in completed_jobs:
                render_html(f"""
                <div class="eco-card" style="margin-bottom: 0.85rem; padding: 1.1rem 1.4rem;">
                    <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap;">
                        <div>
                            <b style="color: #16382B; font-size: 1.05rem;">Job #{b['id']} · {b['waste_type']}</b>
                            <div style="color: #6D8578; font-size: 0.84rem;">Date: {b['pickup_date']} · {b['address']} · Customer: {b['customer_name']}</div>
                            <div style="color: #6D8578; font-size: 0.84rem;">Waste types &amp; quantities: {html.escape(_format_booking_waste_items(b))}</div>
                        </div>
                        <div style="text-align: right;">
                            <span style="background: #E8F5E9; color: #2E7D32; padding: 0.3rem 0.8rem; border-radius: 999px; font-size: 0.78rem; font-weight: 700;">
                                COMPLETED · +INR 75 (Est.)
                            </span>
                        </div>
                    </div>
                </div>
                """)

    elif coll_tab == "inspections":
        if not collector_inspections:
            render_html("""
            <div class="eco-card" style="text-align: center; padding: 2.8rem 2rem;">
                <h3 style="color: #16382B;">No AI Waste Inspections Yet</h3>
                <p style="color: #52796F; max-width: 460px; margin: 0 auto;">
                    Upload or capture doorstep waste photos from your In-Progress Jobs tab to inspect segregation with Gemini Vision. All results are preserved here.
                </p>
            </div>
            """)
        else:
            st.markdown(f"### AI Waste Inspection History ({len(collector_inspections)})")
            st.caption("All photographs submitted for Gemini Vision verification are preserved below.")
            for ins in collector_inspections:
                pid_str = html.escape(str(ins.get("pickup_id", "")))
                ts_str = html.escape(str(ins.get("timestamp") or ins.get("created_at") or ""))
                exp_cat = html.escape(str(ins.get("expected_waste_type") or "N/A"))
                img_ref = html.escape(str(ins.get("image_reference") or ""))
                st.markdown(f"**Pickup #{pid_str}** · Booked: {exp_cat} · `{ts_str}` · `{img_ref}`")
                _render_ai_inspection_result_card(ins)

# -----------------------------------------------------------------------------
# Main Router
# -----------------------------------------------------------------------------
gps_ui.flush_browser_cleanup()
page = st.session_state.get("current_page", "Landing")

if user is not None:
    is_coll = is_collector_user(user)
    quiz_passed = is_quiz_passed(user)

    if is_coll:
        # Collectors: must pass quiz before accessing hub; block landing/auth/customer pages
        if not quiz_passed:
            if page not in ("Tutorial",):
                page = "Tutorial"
                st.session_state.current_page = page
        else:
            if page in ("Landing", "Auth", "Tutorial") or page in _CUSTOMER_DASHBOARD_PAGES:
                page = "CollectorDashboard"
                st.session_state.current_page = page
    else:
        # Customer accounts: Quiz is mandatory and cannot be skipped
        if not quiz_passed:
            page = "Tutorial"
            st.session_state.current_page = page
        elif page in ("Landing", "Auth") or page in _COLLECTOR_DASHBOARD_PAGES:
            page = "CustomerDashboard"
            st.session_state.current_page = page

_sync_collector_camera_page(page)

if page == "Landing":
    if user is not None:
        if is_collector_user(user):
            render_collector_dashboard()
        else:
            render_customer_dashboard()
    else:
        render_landing_page()
elif page == "Auth":
    if user is not None:
        if is_collector_user(user):
            render_collector_dashboard()
        else:
            render_customer_dashboard()
    else:
        render_auth_page()
elif page == "Tutorial":
    render_tutorial_page()
elif page in _CUSTOMER_DASHBOARD_PAGES:
    render_customer_dashboard()
elif page in _COLLECTOR_DASHBOARD_PAGES:
    render_collector_dashboard()
else:
    render_landing_page()
