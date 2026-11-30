import html
import io
import streamlit as st
from datetime import datetime, date, timedelta
import textwrap
from PIL import Image, UnidentifiedImageError
import styles
import db
import quiz_service
import inspection_service
import gps_ui
import navigation_utils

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

# Inject modern Swiggy/Zomato inspired CSS and font styling
st.markdown(styles.CUSTOM_CSS, unsafe_allow_html=True)

if not db_connected:
    st.error(
        "⚠️ **MongoDB Connection Notice**: Unable to connect to MongoDB Atlas.\n\n"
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

def navigate_to(page_name):
    st.session_state.current_page = page_name
    st.rerun()


def _clear_quiz_ui_state():
    for key in ("ai_quiz_id", "ai_quiz_answers", "ai_quiz_index", "ai_quiz_state", "ai_quiz_state_uid"):
        st.session_state.pop(key, None)


def logout():
    st.session_state.user_id = None
    st.session_state.current_page = "Landing"
    st.session_state.quiz_completed = False
    _clear_quiz_ui_state()
    gps_ui.clear_gps_session_state()
    st.session_state.pop("collector_inspection_photos", None)
    st.session_state.pop("collector_inspection_results", None)
    st.session_state.pop("cust_active_tab", None)
    st.session_state.pop("booking_form_nonce", None)
    st.session_state.pop("coll_active_tab", None)
    st.session_state.auth_role = None
    st.session_state.toast_msg = "You have been logged out"
    st.rerun()

# -----------------------------------------------------------------------------
# Top Navigation Bar (Header)
# -----------------------------------------------------------------------------
def render_navbar():
    nav_col1, nav_col2 = st.columns([1.3, 1.7], vertical_alignment="center")

    with nav_col1:
        render_html(f"""
        <div style="display: flex; align-items: center; gap: 12px; padding: 2px 0;">
            {styles.SVG_LOGO.strip()}
            <div>
                <div style="font-family: 'Outfit', sans-serif; font-size: 1.55rem; font-weight: 800; line-height: 1.1; color: #1B4332;">WasteDash</div>
                <div style="font-size: 0.72rem; color: #52796F; font-weight: 700; letter-spacing: 0.05em; text-transform: uppercase;">Waste, sorted. World, better.</div>
            </div>
        </div>
        """)

    with nav_col2:
        if user is None:
            # Public navigation
            b_spacer, b1, b2 = st.columns([0.6, 1.1, 1.6])
            with b1:
                if st.button("Home", key="nav_home", use_container_width=True):
                    navigate_to("Landing")
            with b2:
                if st.button("Log In / Register", key="nav_auth", type="primary", use_container_width=True):
                    st.session_state.auth_role = None
                    navigate_to("Auth")
        else:
            # Logged-in navigation: strictly own dashboard + Logout. Mode switching is removed.
            is_collector = is_collector_user(user)
            quiz_passed = is_quiz_passed(user)

            b_spacer, b1, b2 = st.columns([0.6, 1.7, 1.0])
            with b1:
                if is_collector:
                    if quiz_passed:
                        is_hub_active = st.session_state.get("current_page") == "CollectorDashboard"
                        if st.button("Partner Hub", key="nav_hub", type="primary" if is_hub_active else "secondary", use_container_width=True):
                            navigate_to("CollectorDashboard")
                    else:
                        if st.button("Mandatory Quiz", key="nav_collector_quiz", type="primary", use_container_width=True):
                            navigate_to("Tutorial")
                else:
                    if quiz_passed:
                        is_bookings_active = st.session_state.get("current_page") == "CustomerDashboard"
                        if st.button("My Bookings", key="nav_bookings", type="primary" if is_bookings_active else "secondary", use_container_width=True):
                            navigate_to("CustomerDashboard")
                    else:
                        if st.button("Mandatory Quiz", key="nav_customer_quiz", type="primary", use_container_width=True):
                            navigate_to("Tutorial")

            with b2:
                if st.button("Logout", key="nav_logout", use_container_width=True):
                    logout()

    render_html("<hr style='margin: 0.8rem 0 1.8rem 0; border: none; border-top: 1px solid #E6ECE8;'>")

render_navbar()

# -----------------------------------------------------------------------------
# PAGE 1: Landing Page (Homepage)
# -----------------------------------------------------------------------------
def render_landing_page():
    # 1. Hero Section: Headline, CTAs on left, Illustration on right
    hero_left, hero_right = st.columns([1.15, 0.85], gap="large", vertical_alignment="center")

    with hero_left:
        render_html("""
        <div style="background: linear-gradient(135deg, #16382B 0%, #1E503C 55%, #2D6A4F 100%); border-radius: 26px; padding: 2.6rem 2.4rem; color: white; box-shadow: 0 16px 40px rgba(22, 56, 43, 0.16); border: 1px solid rgba(255, 255, 255, 0.12); margin-bottom: 1.2rem;">
            <div class="hero-badge">
                <span style="display:inline-block; width:8px; height:8px; border-radius:50%; background:#74C69D;"></span>
                RELIABLE NEIGHBOURHOOD WASTE MANAGEMENT
            </div>
            <div class="hero-title" style="margin: 0.6rem 0 0.8rem 0; font-size: clamp(2rem, 3.6vw, 3rem);">
                Waste, sorted.<br><span style="background: linear-gradient(90deg, #95D5B2 0%, #D8F3DC 100%); -webkit-background-clip: text; -webkit-text-fill-color: transparent;">World, better.</span>
            </div>
            <div class="hero-subtitle" style="font-size: 1.05rem; line-height: 1.55; margin-bottom: 0;">
                Schedule a pickup, sort responsibly, and help build a cleaner neighbourhood. On-demand doorstep collection for segregated wet, dry, and sanitary waste.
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
                    st.warning("⚠️ Each account has a fixed role. You are signed in as a Customer. To collect waste, please register a separate Collector account.")
        render_html("<div style='height: 0.6rem;'></div>")

        # Key Features Row
        render_html("""
        <div class="hero-features" style="margin-top: 1.2rem; background: #FFFFFF; border-radius: 16px; padding: 1rem 1.4rem; border: 1px solid #E5EFE7; box-shadow: 0 4px 16px rgba(22, 62, 47, 0.04);">
            <div style="display: flex; gap: 20px; flex-wrap: wrap;">
                <div style="display: flex; align-items: center; gap: 8px; color: #1B4332; font-size: 0.86rem; font-weight: 700;">
                    <span style="display:inline-block; width:6px; height:6px; border-radius:50%; background:#2D6A4F;"></span> 30-Min Window Pickups
                </div>
                <div style="display: flex; align-items: center; gap: 8px; color: #1B4332; font-size: 0.86rem; font-weight: 700;">
                    <span style="display:inline-block; width:6px; height:6px; border-radius:50%; background:#2D6A4F;"></span> 100% Landfill Diversion
                </div>
                <div style="display: flex; align-items: center; gap: 8px; color: #1B4332; font-size: 0.86rem; font-weight: 700;">
                    <span style="display:inline-block; width:6px; height:6px; border-radius:50%; background:#2D6A4F;"></span> Flexible Partner Earnings
                </div>
            </div>
        </div>
        """)

    with hero_right:
        render_html("""
        <div style="background: #FFFFFF; border: 1px solid #E2EFE5; border-radius: 26px; padding: 1.4rem; box-shadow: 0 12px 32px rgba(22, 62, 47, 0.06); text-align: center;">
        """ + styles.SVG_HERO_ILLUSTRATION + """
            <div style="display: flex; justify-content: center; gap: 18px; margin-top: 12px; font-size: 0.82rem; font-weight: 700; color: #1B4332;">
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
        <div style="background: linear-gradient(135deg, #184230 0%, #255C43 100%); border-radius: 26px; padding: 2.4rem 2.6rem; color: white;">
            <span style="background: rgba(255, 255, 255, 0.16); padding: 0.35rem 0.9rem; border-radius: 999px; font-size: 0.78rem; font-weight: 700; color: #D8F3DC; text-transform: uppercase; letter-spacing: 0.05em;">
                PARTNER OPPORTUNITY
            </span>
            <h2 style="color: white; font-size: 2rem; margin: 1rem 0 0.8rem 0;">Earn by Collecting Waste in Your Area</h2>
            <p style="color: #D8F3DC; font-size: 1.02rem; line-height: 1.6; margin-bottom: 1.5rem;">
                Turn your free hours into supplemental income while keeping your locality spotless. Pick up sorted waste requests on your own schedule with zero minimum commitments.
            </p>
            <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 14px; margin-bottom: 1.5rem;">
                <div style="background: rgba(255, 255, 255, 0.1); border-radius: 14px; padding: 0.9rem 1.1rem;">
                    <div style="font-size: 1.3rem; font-weight: 800; color: #95D5B2;">INR 60 - 120</div>
                    <div style="font-size: 0.82rem; color: #E2ECE5;">Estimated payout per pickup trip</div>
                </div>
                <div style="background: rgba(255, 255, 255, 0.1); border-radius: 14px; padding: 0.9rem 1.1rem;">
                    <div style="font-size: 1.3rem; font-weight: 800; color: #95D5B2;">Flexible Hours</div>
                    <div style="font-size: 0.82rem; color: #E2ECE5;">Accept jobs only when you are online</div>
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
                st.warning("⚠️ You are signed in as a Customer. Accounts have fixed roles. To collect waste, please register a separate Collector account.")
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
                    <span style="font-family: 'Outfit', sans-serif; font-size: 1.6rem; font-weight: 800; color: #FFFFFF;">WasteDash</span>
                </div>
                <p style="color: #9EC0AD; font-size: 0.92rem; line-height: 1.6; max-width: 320px;">
                    WasteDash connects households with local waste collection partners to make segregated doorstep garbage collection effortless and rewarding.
                </p>
                <div style="color: #74C69D; font-size: 0.85rem; font-weight: 700; margin-top: 0.8rem;">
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
        <div style="max-width: 660px; margin: 1.5rem auto 1.6rem auto; text-align: center;">
            <span class="category-badge wet" style="background:#EAF7EE; color:#1B4332;">CHOOSE ACCOUNT TYPE</span>
            <h2 style="font-size: 2.2rem; color: #16382B; margin: 0.4rem 0 0.5rem 0;">Continue as Customer or Collector</h2>
            <p style="color: #52796F; font-size: 1rem;">
                Customer and Collector accounts are separate and fixed at registration. Select how you want to use WasteDash.
            </p>
        </div>
        """)

        _, role_col1, role_col2, _ = st.columns([0.1, 0.4, 0.4, 0.1], gap="large")
        with role_col1:
            render_html("""
            <div class="eco-card" style="text-align: center; border-top: 5px solid #2D6A4F; margin-bottom: 0.8rem;">
                <span class="role-badge role-badge-customer">HOUSEHOLD / RESIDENT</span>
                <h3 style="color: #16382B; margin: 0.8rem 0 0.5rem 0; font-size: 1.45rem;">Customer</h3>
                <p style="color: #52796F; font-size: 0.92rem; line-height: 1.55; margin-bottom: 0.4rem;">
                    Schedule doorstep waste pickups, track live collection status, and keep your neighborhood clean.
                </p>
            </div>
            """)
            if st.button("Continue as Customer →", key="choose_role_customer", type="primary", use_container_width=True):
                st.session_state.auth_role = "customer"
                st.rerun()

        with role_col2:
            render_html("""
            <div class="eco-card" style="text-align: center; border-top: 5px solid #1565C0; margin-bottom: 0.8rem;">
                <span class="role-badge role-badge-collector">COLLECTION PARTNER</span>
                <h3 style="color: #16382B; margin: 0.8rem 0 0.5rem 0; font-size: 1.45rem;">Collector</h3>
                <p style="color: #52796F; font-size: 0.92rem; line-height: 1.55; margin-bottom: 0.4rem;">
                    Accept neighborhood pickup requests, verify waste segregation at the doorstep, and earn per trip.
                </p>
            </div>
            """)
            if st.button("Continue as Collector →", key="choose_role_collector", type="primary", use_container_width=True):
                st.session_state.auth_role = "collector"
                st.rerun()

        render_html("<div style='height: 1.6rem;'></div>")
        _, back_c, _ = st.columns([0.3, 0.4, 0.3])
        with back_c:
            if st.button("Return to Homepage", key="role_back_home_btn", use_container_width=True):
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
    <div style="max-width: 580px; margin: 1.2rem auto 1rem auto; text-align: center;">
        <span class="category-badge wet" style="background:#EAF7EE; color:#1B4332;">{badge_text}</span>
        <h2 style="font-size: 2.1rem; color: #16382B; margin: 0.4rem 0 0.5rem 0;">{role_name} Access</h2>
        <p style="color: #52796F; font-size: 1rem;">{subtitle}</p>
    </div>
    """)

    auth_col1, auth_col2, auth_col3 = st.columns([0.15, 0.7, 0.15])
    with auth_col2:
        if st.button("← Change Account Type (Customer / Collector)", key="auth_change_role_btn", use_container_width=True):
            st.session_state.auth_role = None
            st.rerun()

        render_html("<div style='height: 0.4rem;'></div>")
        tab_login, tab_signup = st.tabs([f"{role_name} Log In", f"Create {role_name} Account"])

        with tab_login:
            render_html("<div style='height: 0.6rem;'></div>")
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
                    else:
                        st.session_state.user_id = found["id"]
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

            # Quick demo login for the selected role
            render_html("<div style='text-align: center; color: #718F83; font-size: 0.85rem; margin: 1.4rem 0 0.8rem 0;'>Instant Demo Sign-in for Evaluation:</div>")
            if role == "customer":
                if st.button("Demo Customer (Rahul)", key="demo_cust_btn", use_container_width=True):
                    found = db.get_user_by_contact("rahul@wastedash.in") or db.get_user_by_contact("rahul@ecogo.in")
                    if found and found["role"] == "customer":
                        st.session_state.user_id = found["id"]
                        st.session_state.toast_msg = "Logged in as Customer (Rahul Sharma)"
                        navigate_to("CustomerDashboard")
            else:
                if st.button("Demo Collector (Priya)", key="demo_coll_btn", use_container_width=True):
                    found = db.get_user_by_contact("priya@wastedash.in") or db.get_user_by_contact("priya@ecogo.in")
                    if found and found["role"] == "collector":
                        st.session_state.user_id = found["id"]
                        st.session_state.toast_msg = "Logged in as Collector (Priya Patel)"
                        navigate_to("CollectorDashboard")
            render_html("<div style='height: 0.6rem;'></div>")

        with tab_signup:
            render_html("<div style='height: 0.6rem;'></div>")
            with st.form(f"signup_form_{role}"):
                new_name = st.text_input("Full Name", placeholder="e.g. Ananya Rao")
                new_contact = st.text_input("Email Address", placeholder="e.g. ananya@example.com")
                new_phone = st.text_input("Phone Number", placeholder="e.g. +91 9876543210")
                new_pass = st.text_input("Create Password (min. 8 characters)", type="password")
                new_pass_confirm = st.text_input("Confirm Password", type="password")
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
                        st.session_state.user_id = user_id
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

        render_html("<div style='height: 1.2rem;'></div>")
        if st.button("Return to Homepage", key="back_home_btn", use_container_width=True):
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
        <div style="max-width: 860px; margin: 0 auto 1.2rem auto; background: #FFFFFF; border: 1px solid #E3ECE5; border-radius: 22px; padding: 1.8rem 2rem; box-shadow: 0 8px 24px rgba(22, 62, 47, 0.05);">
            <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px;">
                <div>
                    <h3 style="color: #16382B; margin: 0; font-size: 1.4rem;">Knowledge Check ({total_q} Questions)</h3>
                    <p style="color: #52796F; font-size: 0.94rem; margin: 0.3rem 0 0 0;">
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
            pill_label = f"Q{i + 1} {'✓' if is_ans else ''}".strip()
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
            🔒 <b>Mandatory Onboarding:</b> This quiz cannot be skipped. Score at least {quiz_service.PASS_THRESHOLD}/{quiz_service.TOTAL_QUESTIONS} to unlock your doorstep pickup booking privileges.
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
            <div style="font-size: 2rem; margin-bottom: 0.6rem;">🤝</div>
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
            <div style="font-size: 2rem; margin-bottom: 0.6rem;">🗂️</div>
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
            <div style="font-size: 2rem; margin-bottom: 0.6rem;">🧤</div>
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
    <div style="max-width: 800px; margin: 0 auto; background: #FFFFFF; border: 1px solid #BBDEFB; border-radius: 22px; padding: 2rem 2.2rem; box-shadow: 0 8px 24px rgba(13, 71, 161, 0.06);">
        <h3 style="color: #0D47A1; margin-top: 0; font-size: 1.4rem;">Collector Certification Check (3 Questions)</h3>
        <p style="color: #52796F; font-size: 0.95rem; margin-bottom: 1.5rem;">Answer all 3 questions correctly (min. 2/3) to unlock your Partner Hub and start accepting jobs.</p>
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
            🔒 <b>Mandatory Collector Certification:</b> This quiz cannot be skipped. Score at least 2/3 to unlock your Partner Hub and start accepting waste collection jobs.
        </div>
        """)


# -----------------------------------------------------------------------------
# PAGE 4: Customer Dashboard & Pickup Booking
# -----------------------------------------------------------------------------
def render_customer_dashboard():
    # Role & Quiz Guards
    if is_collector_user(user):
        navigate_to("CollectorDashboard")
        return

    if not is_quiz_passed(user):
        st.session_state.toast_msg = "Please complete the mandatory quiz first"
        navigate_to("Tutorial")
        return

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

    # Welcome Header & Metrics
    first_name = user["name"].split()[0]
    my_bookings = db.get_bookings_for_customer(user["id"])
    active_bookings = [b for b in my_bookings if b["status"] in ("Open", "open") or b["status"] in db.ACTIVE_BOOKING_STATUSES]
    completed_bookings = [b for b in my_bookings if b["status"] in db.COMPLETED_BOOKING_STATUSES]

    if is_suspended:
        exp_str = html.escape(str(suspension_status.get("expires_at") or ""))
        start_str = html.escape(str(suspension_status.get("started_at") or ""))
        reason_str = html.escape(str(suspension_status.get("reason") or "Repeated confirmed waste segregation violations."))
        rel_pids = ", ".join(f"#{p}" for p in (suspension_status.get("related_pickup_ids") or []))
        render_html(f"""
        <div style="background: #FFEBEE; border: 2px solid #EF9A9A; border-radius: 18px; padding: 1.25rem 1.5rem; margin-bottom: 1.4rem; color: #7F1D1D;">
            <div style="font-size: 0.78rem; font-weight: 800; letter-spacing: 0.04em; color: #B71C1C; text-transform: uppercase;">
                ACCOUNT TEMPORARILY SUSPENDED (1 HOUR)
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
                Your booking access will be restored automatically once the 1-hour suspension expires.
            </div>
        </div>
        """)
    elif violation_count > 0:
        render_html(f"""
        <div style="background: #FFF8E1; border: 1px solid #FFD54F; border-radius: 16px; padding: 1rem 1.35rem; margin-bottom: 1.3rem; color: #6D4C00; font-size: 0.9rem;">
            <b>Segregation Notice:</b> You have <b>{violation_count} of {violation_threshold}</b> confirmed segregation violation(s) on distinct pickups.
            Reaching {violation_threshold} distinct pickups triggers an automatic 1-hour booking suspension. Review details in the <b>Violations &amp; Status</b> tab.
        </div>
        """)

    render_html(f"""
    <div style="background: linear-gradient(135deg, #184230 0%, #2D6A4F 100%); border-radius: 24px; padding: 2.2rem 2.4rem; color: white; margin-bottom: 2rem; box-shadow: 0 12px 36px rgba(22, 62, 47, 0.12);">
        <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 15px;">
            <div>
                <span class="role-badge role-badge-customer" style="margin-bottom: 0.6rem;">MY BOOKINGS</span>
                <h1 style="color: white; margin: 0.3rem 0; font-size: clamp(1.8rem, 3.5vw, 2.4rem);">My Bookings · {first_name}</h1>
                <p style="color: #D8F3DC; font-size: 1rem; margin: 0; max-width: 600px;">
                    Track your active waste collection requests, schedule a new pickup, and view segregation compliance.
                </p>
            </div>
            <div style="display: flex; gap: 12px; flex-wrap: wrap;">
                <div style="background: rgba(255,255,255,0.12); border-radius: 16px; padding: 0.9rem 1.3rem; text-align: center; border: 1px solid rgba(255,255,255,0.2);">
                    <div style="font-size: 1.8rem; font-weight: 800; color: #FFFFFF; font-family: 'Outfit';">{len(my_bookings)}</div>
                    <div style="font-size: 0.78rem; color: #D8F3DC; font-weight: 600; text-transform: uppercase;">Total Pickups</div>
                </div>
                <div style="background: rgba(255,255,255,0.12); border-radius: 16px; padding: 0.9rem 1.3rem; text-align: center; border: 1px solid rgba(255,255,255,0.2);">
                    <div style="font-size: 1.8rem; font-weight: 800; color: #74C69D; font-family: 'Outfit';">{len(active_bookings)}</div>
                    <div style="font-size: 0.78rem; color: #D8F3DC; font-weight: 600; text-transform: uppercase;">Active Jobs</div>
                </div>
                <div style="background: rgba(255,255,255,0.12); border-radius: 16px; padding: 0.9rem 1.3rem; text-align: center; border: 1px solid rgba(255,255,255,0.2);">
                    <div style="font-size: 1.8rem; font-weight: 800; color: #95D5B2; font-family: 'Outfit';">{len(completed_bookings) * 5} kg</div>
                    <div style="font-size: 0.78rem; color: #D8F3DC; font-weight: 600; text-transform: uppercase;">Waste Diverted</div>
                </div>
                <div style="background: rgba(255,255,255,0.12); border-radius: 16px; padding: 0.9rem 1.3rem; text-align: center; border: 1px solid rgba(255,255,255,0.2);">
                    <div style="font-size: 1.8rem; font-weight: 800; color: #FFE082; font-family: 'Outfit';">{points_balance}</div>
                    <div style="font-size: 0.78rem; color: #D8F3DC; font-weight: 600; text-transform: uppercase;">Reward Points</div>
                </div>
                <div style="background: rgba(255,255,255,0.12); border-radius: 16px; padding: 0.9rem 1.3rem; text-align: center; border: 1px solid rgba(255,255,255,0.2);">
                    <div style="font-size: 1.8rem; font-weight: 800; color: {'#FF8A80' if violation_count > 0 else '#B7E4C7'}; font-family: 'Outfit';">{violation_count}/{violation_threshold}</div>
                    <div style="font-size: 0.78rem; color: #D8F3DC; font-weight: 600; text-transform: uppercase;">Violations</div>
                </div>
            </div>
        </div>
    </div>
    """)

    # Stateful 4-tab navigation so submitting a booking programmatically switches to "My Bookings & Live Tracking"
    if "cust_active_tab" not in st.session_state:
        st.session_state.cust_active_tab = "bookings"
    if "booking_form_nonce" not in st.session_state:
        st.session_state.booking_form_nonce = 0

    active_tab = st.session_state.cust_active_tab
    tcol1, tcol2, tcol3, tcol4 = st.columns(4)
    with tcol1:
        if st.button(
            f"My Bookings ({len(my_bookings)})",
            key="cust_nav_bookings",
            type="primary" if active_tab == "bookings" else "secondary",
            use_container_width=True,
        ):
            st.session_state.cust_active_tab = "bookings"
            st.rerun()
    with tcol2:
        if st.button(
            "Schedule a New Pickup",
            key="cust_nav_schedule",
            type="primary" if active_tab == "schedule" else "secondary",
            use_container_width=True,
        ):
            st.session_state.cust_active_tab = "schedule"
            st.rerun()
    with tcol3:
        if st.button(
            f"My Rewards ({points_balance} pts)",
            key="cust_nav_rewards",
            type="primary" if active_tab == "rewards" else "secondary",
            use_container_width=True,
        ):
            st.session_state.cust_active_tab = "rewards"
            st.rerun()
    with tcol4:
        if st.button(
            f"Violations & Status ({violation_count})",
            key="cust_nav_violations",
            type="primary" if active_tab == "violations" else "secondary",
            use_container_width=True,
        ):
            st.session_state.cust_active_tab = "violations"
            st.rerun()

    render_html("<div style='height: 1rem;'></div>")

    if active_tab == "bookings":
        if not my_bookings:
            render_html("""
            <div class="eco-card" style="text-align: center; padding: 3rem 2rem;">
                <h3 style="color: #16382B;">No Bookings Scheduled Yet</h3>
                <p style="color: #52796F; max-width: 440px; margin: 0 auto 1.5rem auto;">
                    You have not scheduled any waste collections yet. Keep your home clutter-free by booking your first pickup in the "Schedule a New Pickup" tab.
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
                            {f"<div style='margin-top: 4px;'><b>Instructions:</b> {b['notes']}</div>" if b['notes'] else ""}
                            {f"<div style='margin-top: 6px; color: #0277BD;'><b>Assigned Partner:</b> {b['collector_name']} ({b['collector_contact']})</div>" if b['collector_name'] else "<div style='margin-top: 6px; color: #E65100;'>Waiting for collector assignment.</div>"}
                        </div>
                    </div>
                    """)

                    if is_in_prog:
                        with st.expander(f"Live Collector GPS Map · Pickup #{b['id']}", expanded=True):
                            gps_ui.render_customer_live_map(
                                pickup_id=b["id"],
                                user=user,
                                collector_name=b.get("collector_name") or "Collector Partner",
                            )

                    if status == "Open":
                        render_html("<div style='height: 0.4rem;'></div>")
                        if st.button(f"Cancel Request #{b['id']}", key=f"cancel_btn_{b['id']}", type="secondary", use_container_width=True):
                            db.update_booking_status(b["id"], "Cancelled")
                            st.session_state.toast_msg = f"Booking #{b['id']} has been cancelled"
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
                            </div>
                            <span style="background: {badge_color[0]}; color: {badge_color[1]}; padding: 0.3rem 0.8rem; border-radius: 999px; font-size: 0.76rem; font-weight: 700;">
                                {b['status'].upper()}
                            </span>
                        </div>
                    </div>
                    """)

    elif active_tab == "schedule":
        if is_suspended:
            st.error(
                f"Booking access is currently suspended until **{suspension_status.get('expires_at')}**. "
                f"{suspension_status.get('reason') or ''}"
            )
        else:
            render_html("""
            <div style="margin-bottom: 1.2rem;">
                <h3 style="color: #16382B; margin-bottom: 0.2rem;">Book Your Doorstep Collection</h3>
                <p style="color: #52796F; font-size: 0.95rem;">Select your sorted waste category, preferred collection time, and address.</p>
            </div>
            """)

            form_nonce = st.session_state.booking_form_nonce
            with st.form(f"customer_booking_form_{form_nonce}"):
                st.markdown("#### 1. Select Waste Category")
                waste_type = st.radio(
                    "Waste Category",
                    options=["Wet waste (Organic kitchen scraps & peels)", "Dry waste (Paper, clean cardboard, plastic & glass)", "Sanitary waste (Securely wrapped diapers & pads)"],
                    index=0,
                    key=f"bk_waste_{form_nonce}",
                    label_visibility="collapsed"
                )

                # Extract clean title
                waste_clean = "Wet waste" if "Wet" in waste_type else ("Dry waste" if "Dry" in waste_type else "Sanitary waste")

                render_html("<div style='height: 0.8rem;'></div>")
                col_b1, col_b2 = st.columns(2)

                with col_b1:
                    st.markdown("#### 2. Select Date & Window")
                    min_p_date = date.today()
                    pickup_date_input = st.date_input("Pickup Date", min_value=min_p_date, value=min_p_date, key=f"bk_date_{form_nonce}")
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
                    quantity_choice = st.selectbox(
                        "Estimated Volume",
                        options=["1 small bag / bin (< 5 kg)", "2-3 medium bags (5-15 kg)", "Bulk / Large carton box (> 15 kg)"],
                        index=0,
                        key=f"bk_qty_{form_nonce}"
                    )

                with col_b2:
                    st.markdown("#### 3. Pickup Address & Instructions")
                    address_input = st.text_area(
                        "Complete Address",
                        placeholder="Apartment/House No., Building Name, Street, Locality, City",
                        help="Include landmark or floor details for easy access.",
                        key=f"bk_addr_{form_nonce}"
                    )
                    notes_input = st.text_input(
                        "Optional Gate or Contact Instructions",
                        placeholder="e.g. Leave by door, call on arrival, gate code 402",
                        key=f"bk_notes_{form_nonce}"
                    )

                render_html("<div style='height: 1.2rem;'></div>")
                book_submit = st.form_submit_button("Confirm & Schedule Pickup", type="primary", use_container_width=True)

            render_html("""
            <div style="background: #F4F9F5; border: 1px solid #CDE2D4; border-radius: 14px; padding: 1rem 1.2rem; margin: 1rem 0; font-size: 0.88rem; color: #1B4332; line-height: 1.5;">
                <b>Free Neighborhood Pickup:</b> Our verified partner will arrive during your chosen slot. Please keep your waste segregated as selected.
            </div>
            """)

            if book_submit:
                if not address_input.strip():
                    st.error("Please enter your complete pickup address.")
                elif pickup_date_input < date.today():
                    st.error("Please select today or a future date for pickup.")
                else:
                    try:
                        new_b_id = db.create_booking(
                            customer_id=user["id"],
                            waste_type=waste_clean,
                            quantity=quantity_choice,
                            pickup_date=pickup_date_input,
                            pickup_slot=slot_choice.split(" (")[0],
                            address=address_input,
                            notes=notes_input
                        )
                        # Reset form fields cleanly and navigate straight to My Bookings & Live Tracking
                        st.session_state.booking_form_nonce = form_nonce + 1
                        st.session_state.cust_active_tab = "bookings"
                        st.session_state.toast_msg = f"Booking #{new_b_id} successfully scheduled"
                        st.rerun()
                    except db.CustomerSuspendedError as exc:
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
        st.progress(progress_in_cycle / milestone_target if milestone_target else 0.0)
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
                f"**Status: Suspended (1 Hour)** — Active from `{suspension_status.get('started_at')}` "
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
    source_tag = "AI Vision" if result.get("source") == "gemini" else "Fallback / Manual Check"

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
                note_text += f" Customer flagged & automatically suspended for 1 hour (until {exp})."
            violation_note = f"<div style='margin-top: 0.45rem; font-size: 0.83rem; color: #B71C1C; font-weight: 600;'>{html.escape(note_text)}</div>"

    render_html(f"""
    <div class="eco-card" style="margin: 0.7rem 0; border-left: 5px solid {border_col}; padding: 1.2rem 1.4rem;">
        <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px;">
            <span style="background: {badge_bg}; color: {badge_fg}; padding: 0.32rem 0.85rem; border-radius: 999px; font-size: 0.78rem; font-weight: 800;">
                {badge_label}
            </span>
            <span style="background: #F4F9F5; color: #1B4332; padding: 0.28rem 0.75rem; border-radius: 999px; font-size: 0.78rem; font-weight: 700;">
                Confidence: {conf_pct}% &nbsp;·&nbsp; {source_tag} ({model_used})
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


def _render_collector_image_input(booking):
    """
    Render waste photo capture/upload UI + Gemini Vision inspection result
    for an active Accepted pickup.
    """
    bid = booking["id"]
    if "collector_inspection_photos" not in st.session_state:
        st.session_state.collector_inspection_photos = {}
    if "collector_inspection_results" not in st.session_state:
        st.session_state.collector_inspection_results = {}
    nonce_key = f"insp_nonce_{bid}"
    if nonce_key not in st.session_state:
        st.session_state[nonce_key] = 0
    nonce = st.session_state[nonce_key]

    submitted_photo = st.session_state.collector_inspection_photos.get(bid)
    inspection_result = st.session_state.collector_inspection_results.get(bid)

    render_html(f"""
    <div style="background: #F4F9F5; border: 1px solid #CDE2D4; border-radius: 16px; padding: 1rem 1.25rem; margin: 0.6rem 0 0.8rem 0;">
        <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px;">
            <div>
                <span style="background: #EAF7EE; color: #1B4332; padding: 0.25rem 0.7rem; border-radius: 999px; font-size: 0.72rem; font-weight: 800;">
                    AI WASTE INSPECTION · PICKUP #{bid}
                </span>
                <div style="color: #16382B; font-weight: 700; font-size: 1rem; margin-top: 0.45rem;">
                    Attach Doorstep Waste Photograph for Gemini Vision Check
                </div>
                <div style="color: #52796F; font-size: 0.85rem; margin-top: 0.15rem;">
                    Upload a photograph from your laptop or capture one live using your webcam.
                </div>
            </div>
        </div>
    </div>
    """)

    if submitted_photo is not None and inspection_result is not None:
        source_label = "Webcam Capture" if submitted_photo["source"] == "camera" else "Uploaded Photo"
        safe_name = html.escape(submitted_photo["filename"])

        _render_ai_inspection_result_card(inspection_result)

        prev_col, action_col = st.columns([1.2, 1], vertical_alignment="center")
        with prev_col:
            st.image(
                submitted_photo["bytes"],
                caption=f"{source_label}: {safe_name} ({submitted_photo['submitted_at']})",
                use_container_width=True,
            )
        with action_col:
            st.caption(
                f"Inspected {submitted_photo['format']} ({submitted_photo['width']}×{submitted_photo['height']}px · "
                f"{submitted_photo['size_kb']} KB). If the result is uncertain, capture a clearer photo."
            )
            if st.button(
                "Retake / Replace Photo & Re-Inspect",
                key=f"insp_replace_{bid}",
                type="secondary",
                use_container_width=True,
            ):
                st.session_state.collector_inspection_photos.pop(bid, None)
                st.session_state.collector_inspection_results.pop(bid, None)
                st.session_state[nonce_key] = nonce + 1
                st.rerun()
        return

    mode = st.radio(
        "Choose photo input method",
        options=["Upload Image", "Use Camera"],
        horizontal=True,
        key=f"insp_mode_{bid}",
        label_visibility="collapsed",
    )

    candidate_file = None
    source_type = "upload"

    if mode == "Upload Image":
        source_type = "upload"
        candidate_file = st.file_uploader(
            "Select a waste photograph from your laptop (JPG, JPEG, PNG, WEBP — max 10 MB)",
            type=["jpg", "jpeg", "png", "webp"],
            accept_multiple_files=False,
            key=f"insp_upload_{bid}_{nonce}",
        )
    else:
        source_type = "camera"
        render_html("""
        <div style="background: #FFFFFF; border: 1px solid #DCE7DE; border-radius: 12px; padding: 0.7rem 1rem; margin-bottom: 0.6rem; font-size: 0.84rem; color: #355245; line-height: 1.45;">
            <b>Webcam Tips (localhost):</b> Click <b>Allow</b> if your browser asks for camera permission.
            If no camera is detected, the webcam is busy in another app, or permission is blocked,
            enable Camera access in your browser's site settings or switch to <b>Upload Image</b> above.
        </div>
        """)
        candidate_file = st.camera_input(
            "Live Camera Preview — click 'Take Photo' to capture",
            key=f"insp_camera_{bid}_{nonce}",
        )

    if candidate_file is not None:
        is_valid, payload = _validate_inspection_image(candidate_file)
        if not is_valid:
            st.error(payload)
            if st.button("Clear Invalid File", key=f"insp_clear_bad_{bid}_{nonce}", use_container_width=True):
                st.session_state[nonce_key] = nonce + 1
                st.rerun()
            return

        # Preview before submission + Retake / Submit controls
        render_html("""
        <div style="font-size: 0.86rem; font-weight: 700; color: #16382B; margin: 0.6rem 0 0.35rem 0;">
            Preview Before Submission
        </div>
        """)
        p_col1, p_col2 = st.columns([1.2, 1], vertical_alignment="center")
        with p_col1:
            st.image(
                payload["bytes"],
                caption=f"{payload['filename']} · {payload['format']} · {payload['width']}×{payload['height']}px · {payload['size_kb']} KB",
                use_container_width=True,
            )
        with p_col2:
            if st.button(
                "Submit Photo for AI Inspection",
                key=f"insp_submit_{bid}_{nonce}",
                type="primary",
                use_container_width=True,
            ):
                with st.spinner("Analyzing waste photograph with Gemini Vision..."):
                    try:
                        ai_result = inspection_service.inspect_booking_waste_image(
                            collector_id=user["id"],
                            booking_id=bid,
                            image_bytes=payload["bytes"],
                            filename=payload["filename"],
                            image_source=source_type,
                        )
                        payload["source"] = source_type
                        payload["submitted_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                        st.session_state.collector_inspection_photos[bid] = payload
                        st.session_state.collector_inspection_results[bid] = ai_result
                        st.session_state.toast_msg = f"AI Inspection complete for Pickup #{bid}: {ai_result['status'].replace('_', ' ').title()}"
                        st.rerun()
                    except inspection_service.InspectionDuplicateError as exc:
                        st.warning(str(exc))
                    except inspection_service.InspectionError as exc:
                        st.error(str(exc))

            retake_label = "Retake Photo" if source_type == "camera" else "Choose Another Image"
            if st.button(
                retake_label,
                key=f"insp_retake_{bid}_{nonce}",
                type="secondary",
                use_container_width=True,
            ):
                st.session_state[nonce_key] = nonce + 1
                st.rerun()


@st.dialog("AI Waste Inspection Required")
def _show_inspection_required_popup():
    st.warning("Required: Upload or capture a waste photograph and submit it for AI inspection above to unlock 'Complete Pickup'.")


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

    # Collector Header Banner
    render_html(f"""
    <div style="background: linear-gradient(135deg, #1A4332 0%, #205740 60%, #2C6D51 100%); border-radius: 24px; padding: 2.2rem 2.4rem; color: white; margin-bottom: 1.8rem; box-shadow: 0 12px 36px rgba(22, 62, 47, 0.12);">
        <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 15px;">
            <div>
                <span class="role-badge role-badge-collector" style="margin-bottom: 0.6rem;">COLLECTION PARTNER HUB</span>
                <h1 style="color: white; margin: 0.3rem 0; font-size: clamp(1.8rem, 3.5vw, 2.4rem);">Partner Portal — {first_name}</h1>
                <p style="color: #D8F3DC; font-size: 1rem; margin: 0; max-width: 600px;">
                    Accept neighborhood pickup jobs, navigate to collection addresses, and earn estimated rewards for keeping the city clean.
                </p>
            </div>
            <div style="background: rgba(255,255,255,0.12); border-radius: 18px; padding: 1rem 1.6rem; border: 1px solid rgba(255,255,255,0.22); text-align: center;">
                <div style="font-size: 0.8rem; color: #D8F3DC; font-weight: 700; text-transform: uppercase;">Duty Status</div>
                <div style="font-size: 1.35rem; font-weight: 800; color: {'#74C69D' if online else '#FFA726'}; margin-top: 4px;">
                    {'ONLINE & READY' if online else 'OFFLINE (PAUSED)'}
                </div>
            </div>
        </div>
    </div>
    """)

    # Online / Offline Toggle
    new_online = st.toggle("Accepting New Collection Requests (Online Duty)", value=online, help="Turn this off when taking a break or outside working hours.")
    if new_online != online:
        db.set_collector_online_status(user["id"], new_online)
        st.rerun()

    render_html("<div style='height: 0.8rem;'></div>")

    # Collector Stats & Earnings Summary
    open_requests = db.get_open_bookings() if new_online else []
    my_collections = db.get_collector_bookings(user["id"])
    collector_inspections = inspection_service.get_collector_inspection_history(user["id"])
    active_jobs = [b for b in my_collections if b["status"] in db.ACTIVE_BOOKING_STATUSES]
    completed_jobs = [b for b in my_collections if b["status"] in db.COMPLETED_BOOKING_STATUSES]
    estimated_earnings = len(completed_jobs) * 75  # Estimated projection (INR 75 avg per pickup)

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

    # Stateful 4-tab navigation so accepting a pickup immediately switches to "In-Progress Jobs"
    if "coll_active_tab" not in st.session_state:
        st.session_state.coll_active_tab = "open"

    coll_tab = st.session_state.coll_active_tab
    ct1, ct2, ct3, ct4 = st.columns(4)
    with ct1:
        if st.button(
            f"Open Requests ({len(open_requests)})",
            key="coll_nav_open",
            type="primary" if coll_tab == "open" else "secondary",
            use_container_width=True,
        ):
            st.session_state.coll_active_tab = "open"
            st.rerun()
    with ct2:
        if st.button(
            f"In-Progress Jobs ({len(active_jobs)})",
            key="coll_nav_active",
            type="primary" if coll_tab == "active" else "secondary",
            use_container_width=True,
        ):
            st.session_state.coll_active_tab = "active"
            st.rerun()
    with ct3:
        if st.button(
            f"Completed & Earnings ({len(completed_jobs)})",
            key="coll_nav_completed",
            type="primary" if coll_tab == "completed" else "secondary",
            use_container_width=True,
        ):
            st.session_state.coll_active_tab = "completed"
            st.rerun()
    with ct4:
        if st.button(
            f"AI Inspection History ({len(collector_inspections)})",
            key="coll_nav_inspections",
            type="primary" if coll_tab == "inspections" else "secondary",
            use_container_width=True,
        ):
            st.session_state.coll_active_tab = "inspections"
            st.rerun()

    render_html("<div style='height: 1rem;'></div>")

    if coll_tab == "open":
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
                    🚫 <b>One Job at a Time:</b> You already have an active job in progress. Complete or hand over your current pickup before accepting a new one.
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
                                st.session_state.coll_active_tab = "active"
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
            st.markdown("### Your Active In-Progress Pickup")
            for b in active_jobs:
                nav = navigation_utils.get_authorized_navigation_details(b, user)
                pickup_addr_display = (
                    html.escape(nav["address"])
                    if nav["address"]
                    else "<span style='color: #B71C1C;'>Pickup address not provided by customer.</span>"
                )
                render_html(f"""
                <div class="eco-card" style="margin-bottom: 1rem; border-left: 6px solid #0277BD;">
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
                        </div>
                    </div>

                    <div style="background: #F8FAF7; border-radius: 12px; padding: 0.9rem 1.1rem; margin: 1rem 0; font-size: 0.9rem;">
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

                render_html("<div style='height: 0.4rem;'></div>")
                # Live GPS sharing (10s browser Geolocation -> FastAPI; never completes pickup)
                gps_ui.render_collector_gps_broadcaster(pickup_id=b["id"], user=user, booking=b)
                render_html("<div style='height: 0.5rem;'></div>")
                pickup_inspections = [ins for ins in collector_inspections if str(ins.get("pickup_id")) == str(b["id"])]

                # Doorstep AI waste inspection (uploading/capturing/analyzing NEVER completes the pickup)
                _render_collector_image_input(b)
                if pickup_inspections and not st.session_state.get("collector_inspection_results", {}).get(b["id"]):
                    prev = pickup_inspections[0]
                    prev_ref = prev.get("image_meta", {}).get("filename") or prev.get("image_reference") or "previous photo"
                    prev_ts = prev.get("timestamp") or prev.get("created_at") or ""
                    with st.expander(f"Previously Saved AI Inspection ({prev_ref} · {prev_ts})", expanded=False):
                        _render_ai_inspection_result_card(prev)

                render_html("<div style='height: 0.8rem;'></div>")

                # Separate, explicit Complete Pickup action (opens popup if AI waste inspection not yet submitted)
                has_inspection = bool(pickup_inspections) or (
                    st.session_state.get("collector_inspection_results", {}).get(b["id"]) is not None
                )
                if st.button(
                    f"Complete Pickup #{b['id']}",
                    key=f"complete_pickup_{b['id']}",
                    type="primary",
                    use_container_width=True,
                ):
                    if not has_inspection:
                        _show_inspection_required_popup()
                    else:
                        completed_ok = db.complete_booking(b["id"], user["id"])
                        if completed_ok:
                            st.session_state.get("collector_inspection_photos", {}).pop(b["id"], None)
                            st.session_state.get("collector_inspection_results", {}).pop(b["id"], None)
                            st.session_state.toast_msg = f"Pickup #{b['id']} completed and logged."
                            st.rerun()
                        else:
                            _show_inspection_required_popup()

                if has_inspection:
                    st.caption("AI inspection recorded. Click 'Complete Pickup' when you have finished doorstep collection.")
                else:
                    st.caption("Required: Upload or capture a waste photograph and submit it for AI inspection above to unlock 'Complete Pickup'.")
                render_html("<div style='height: 1.4rem;'></div>")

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
            if page in ("Landing", "Auth", "CustomerDashboard", "Tutorial"):
                page = "CollectorDashboard"
                st.session_state.current_page = page
    else:
        # Customer accounts: Quiz is mandatory and cannot be skipped
        if not quiz_passed:
            page = "Tutorial"
            st.session_state.current_page = page
        elif page in ("Landing", "Auth", "CollectorDashboard"):
            page = "CustomerDashboard"
            st.session_state.current_page = page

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
elif page == "CustomerDashboard":
    render_customer_dashboard()
elif page == "CollectorDashboard":
    render_collector_dashboard()
else:
    render_landing_page()
