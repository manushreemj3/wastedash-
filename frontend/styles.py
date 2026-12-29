# WasteDash Design System and Styles
# Production-grade SaaS design system for community waste management

CUSTOM_CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');

/* Reset and base font */
html, body, .stApp {
    font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
    color: #0F172A;
    -webkit-font-smoothing: antialiased;
}

h1, h2, h3, h4, .brand-font {
    font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
    letter-spacing: -0.02em;
    font-weight: 700;
    color: #0F172A;
}

p, label, .stMarkdown, .stText {
    font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
}

/* Ensure Material Symbols / Streamlit icons are never overridden */
[data-testid="stIconMaterial"],
[data-testid*="stIcon"],
[data-testid*="Icon"],
.material-symbols-rounded,
.material-symbols-outlined,
.material-symbols-sharp,
span[translate="no"] {
    font-family: 'Material Symbols Rounded' !important;
    font-feature-settings: 'liga' 1 !important;
    -webkit-font-feature-settings: 'liga' 1 !important;
    font-weight: normal !important;
    font-style: normal !important;
    line-height: 1 !important;
    letter-spacing: normal !important;
    text-transform: none !important;
    white-space: nowrap !important;
    word-wrap: normal !important;
    direction: ltr !important;
    display: inline-block !important;
}

/* Streamlit renders its interface icons as Material Symbols ligatures.
   Keep them out of the global Inter override or names such as
   "arrow_drop_down" render as overlapping text instead of icons. */
[data-testid="stIconMaterial"] {
    font-family: 'Material Symbols Rounded' !important;
    font-style: normal !important;
    font-weight: normal !important;
}

/* Background */
.stApp {
    background-color: #F8FAFC !important;
}

/* Hide default streamlit decorations */
#MainMenu {visibility: hidden;}
footer {visibility: hidden;}
div[data-testid="InputInstructions"] {
    display: none !important;
}
div[data-testid="stElementContainer"]:has(iframe[height="0"]),
div[data-testid="stElementContainer"]:has(iframe[style*="height: 0px"]),
div[data-testid="stElementContainer"]:has(iframe[style*="height:0px"]),
div[data-testid="stElementContainer"][class*="st-key-gps_token_refresh_signal_"] {
    display: none !important;
}
[class*="st-key-active_pickup_"] {
    width: 100% !important;
    max-width: 900px !important;
    margin: 0 auto !important;
    box-sizing: border-box !important;
}
div[data-testid="stVerticalBlock"][class*="st-key-active_pickup_"] {
    gap: 1rem !important;
}
header[data-testid="stHeader"] {
    display: none !important;
}
.stDeployButton {display: none;}
[data-testid="stDecoration"] {display: none;}

/* Disable Streamlit stale-element fade-out / dimming during reruns and navigation */
[data-stale="true"],
[data-stale="true"] *,
.element-container,
.stElementContainer,
div[data-testid="stVerticalBlock"],
div[data-testid="stHorizontalBlock"],
div[data-testid="stAppViewContainer"] {
    opacity: 1 !important;
    transition: none !important;
    animation: none !important;
}

/* Main container spacing */
.block-container {
    padding-top: 1.5rem !important;
    padding-bottom: 3.5rem !important;
    padding-left: 2rem !important;
    padding-right: 2rem !important;
    max-width: 100% !important;
    box-sizing: border-box !important;
}

@media (max-width: 640px) {
    .block-container {
        padding-left: 1rem !important;
        padding-right: 1rem !important;
    }

    div[data-testid="stHorizontalBlock"] {
        flex-wrap: wrap !important;
    }

    div[data-testid="stHorizontalBlock"] > div[data-testid="column"] {
        flex: 1 1 100% !important;
        min-width: 100% !important;
    }

    .stTabs [data-baseweb="tab-list"] {
        flex-wrap: nowrap;
        overflow-x: auto;
    }

    .stTabs [data-baseweb="tab"] {
        white-space: nowrap;
    }
}

/* Top Navigation Bar */
.wastedash-nav, .ecogo-nav {
    display: flex;
    align-items: center;
    justify-content: space-between;
    background: #FFFFFF;
    border: 1px solid #E2E8F0;
    border-radius: 10px;
    padding: 0.75rem 1.25rem;
    margin-bottom: 1.25rem;
    box-shadow: 0 1px 2px 0 rgba(0, 0, 0, 0.04);
}

.nav-brand {
    display: flex;
    align-items: center;
    gap: 10px;
    text-decoration: none;
    color: #0F172A;
}

.nav-brand-title {
    font-family: 'Inter', sans-serif;
    font-size: 1.35rem;
    font-weight: 700;
    letter-spacing: -0.025em;
    line-height: 1.1;
    color: #0F172A;
    display: flex;
    align-items: center;
    gap: 6px;
}

.nav-brand-tagline {
    font-size: 0.68rem;
    color: #64748B;
    font-weight: 600;
    letter-spacing: 0.05em;
    text-transform: uppercase;
}

.nav-pill {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 0.3rem 0.75rem;
    background: #F0FDF4;
    border: 1px solid #BBF7D0;
    border-radius: 6px;
    font-size: 0.78rem;
    font-weight: 600;
    color: #166534;
}

.role-badge {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    padding: 0.25rem 0.65rem;
    border-radius: 6px;
    font-size: 0.72rem;
    font-weight: 600;
    letter-spacing: 0.02em;
}
.role-badge-customer {
    background: #F0FDF4;
    color: #166534;
    border: 1px solid #BBF7D0;
}
.role-badge-collector {
    background: #FFFBEB;
    color: #B45309;
    border: 1px solid #FDE68A;
}

/* Hero Section */
.hero-box {
    background: #0F291E;
    border-radius: 12px;
    padding: 2.25rem 2rem;
    color: #FFFFFF;
    box-shadow: 0 1px 3px 0 rgba(0, 0, 0, 0.06);
    border: 1px solid #1E3D30;
    margin-bottom: 1.5rem;
    position: relative;
    overflow: hidden;
}

.hero-badge {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    background: rgba(255, 255, 255, 0.08);
    border: 1px solid rgba(255, 255, 255, 0.16);
    padding: 0.25rem 0.75rem;
    border-radius: 6px;
    font-size: 0.74rem;
    font-weight: 600;
    color: #86EFAC;
    letter-spacing: 0.04em;
    margin-bottom: 0.85rem;
}

.hero-title {
    font-family: 'Inter', sans-serif;
    font-size: clamp(1.9rem, 3.2vw, 2.6rem);
    font-weight: 700;
    letter-spacing: -0.03em;
    line-height: 1.15;
    color: #FFFFFF;
    margin: 0 0 0.75rem 0;
}

.hero-subtitle {
    font-size: 0.98rem;
    line-height: 1.55;
    color: #CBD5E1;
    max-width: 540px;
    margin-bottom: 1.25rem;
    font-weight: 400;
}

.hero-features {
    display: flex;
    flex-wrap: wrap;
    gap: 12px;
    margin-top: 1.25rem;
}

.hero-feature-item {
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: 0.825rem;
    color: #CBD5E1;
    font-weight: 500;
}

/* General Cards */
.eco-card {
    background: #FFFFFF;
    border: 1px solid #E2E8F0;
    border-radius: 10px;
    padding: 1.35rem 1.5rem;
    box-shadow: 0 1px 3px 0 rgba(0, 0, 0, 0.04), 0 1px 2px -1px rgba(0, 0, 0, 0.02);
    transition: border-color 0.15s ease, box-shadow 0.15s ease;
    box-sizing: border-box;
}

.eco-card-h100 {
    height: 100%;
}

.eco-card:hover {
    border-color: #CBD5E1;
    box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.05);
}

/* Waste Category Cards */
.waste-card-wet {
    border-top: 3px solid #166534;
}

.waste-card-dry {
    border-top: 3px solid #0284C7;
}

.waste-card-sanitary {
    border-top: 3px solid #EA580C;
}

.waste-card-icon {
    width: 44px;
    height: 44px;
    border-radius: 8px;
    display: flex;
    align-items: center;
    justify-content: center;
    margin-bottom: 1rem;
}

.waste-card-icon.wet {
    background: #F0FDF4;
    color: #166534;
}

.waste-card-icon.dry {
    background: #F0F9FF;
    color: #0284C7;
}

.waste-card-icon.sanitary {
    background: #FFF7ED;
    color: #EA580C;
}

.category-badge {
    display: inline-block;
    padding: 0.2rem 0.55rem;
    border-radius: 4px;
    font-size: 0.7rem;
    font-weight: 700;
    letter-spacing: 0.04em;
    margin-bottom: 0.6rem;
}

.category-badge.wet { background: #F0FDF4; color: #166534; border: 1px solid #BBF7D0; }
.category-badge.dry { background: #F0F9FF; color: #0284C7; border: 1px solid #BAE6FD; }
.category-badge.sanitary { background: #FFF7ED; color: #C2410C; border: 1px solid #FED7AA; }

/* Steps Section */
.step-number {
    font-family: 'Inter', sans-serif;
    font-size: 1.75rem;
    font-weight: 700;
    color: #166534;
    line-height: 1;
    margin-bottom: 0.5rem;
    letter-spacing: -0.03em;
}

/* Stat Metrics */
.metric-box {
    background: #FFFFFF;
    border: 1px solid #E2E8F0;
    border-radius: 10px;
    padding: 1.1rem 1.25rem;
    box-shadow: 0 1px 2px rgba(0, 0, 0, 0.04);
}

.metric-box-title {
    font-size: 0.72rem;
    font-weight: 600;
    color: #64748B;
    text-transform: uppercase;
    letter-spacing: 0.05em;
}

.metric-box-value {
    font-family: 'Inter', sans-serif;
    font-size: 1.75rem;
    font-weight: 700;
    letter-spacing: -0.02em;
    color: #0F172A;
    margin: 0.25rem 0 0.1rem 0;
}

.metric-box-sub {
    font-size: 0.78rem;
    color: #64748B;
}

/* Status Timeline (Live Tracker) */
.timeline-container {
    background: #FFFFFF;
    border: 1px solid #E2E8F0;
    border-radius: 10px;
    padding: 1.25rem 1.5rem;
    margin: 1rem 0;
    box-shadow: 0 1px 2px rgba(0, 0, 0, 0.04);
}

.timeline-step {
    display: flex;
    align-items: center;
    gap: 12px;
    position: relative;
}

.timeline-dot {
    width: 24px;
    height: 24px;
    border-radius: 50%;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 0.72rem;
    font-weight: 700;
}

.timeline-dot.done {
    background: #166534;
    color: white;
}

.timeline-dot.active {
    background: #0284C7;
    color: white;
    box-shadow: 0 0 0 3px rgba(2, 132, 199, 0.2);
}

.timeline-dot.pending {
    background: #F1F5F9;
    color: #94A3B8;
    border: 1px solid #E2E8F0;
}

/* Buttons Styling — do NOT force 100% width globally;
   use_container_width on the Python side controls that via Streamlit's own class */
div.stButton {
    margin: 0.2rem 0 !important;
}

div.stButton > button,
div[data-testid="stFormSubmitButton"] > button,
button[data-testid="baseButton-primary"],
button[data-testid="baseButton-secondary"],
button[kind="primary"],
button[kind="secondary"],
button[kind="formSubmit"] {
    border-radius: 8px !important;
    font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif !important;
    font-weight: 600 !important;
    font-size: 0.875rem !important;
    padding: 0.5rem 1rem !important;
    min-height: 2.5rem !important;
    transition: all 0.15s ease !important;
    border: 1px solid transparent !important;
    box-sizing: border-box !important;
    box-shadow: 0 1px 2px 0 rgba(0, 0, 0, 0.05) !important;
}

/* Primary Button: Solid Emerald 800 */
div.stButton > button[kind="primary"],
div[data-testid="stFormSubmitButton"] > button,
button[data-testid="baseButton-primary"],
button[kind="primary"],
button[kind="formSubmit"] {
    background: #166534 !important;
    color: #FFFFFF !important;
    border: 1px solid #14532D !important;
}

div.stButton > button[kind="primary"]:hover,
div[data-testid="stFormSubmitButton"] > button:hover,
button[data-testid="baseButton-primary"]:hover,
button[kind="primary"]:hover,
button[kind="formSubmit"]:hover {
    background: #14532D !important;
    border-color: #0F3E22 !important;
    transform: none !important;
}

/* Secondary Button: Clean Neutral */
div.stButton > button[kind="secondary"],
button[data-testid="baseButton-secondary"],
button[kind="secondary"] {
    background: #FFFFFF !important;
    border: 1px solid #CBD5E1 !important;
    color: #0F172A !important;
}

div.stButton > button[kind="secondary"]:hover,
button[data-testid="baseButton-secondary"]:hover,
button[kind="secondary"]:hover {
    background: #F8FAFC !important;
    border-color: #94A3B8 !important;
    color: #0F172A !important;
    transform: none !important;
}

/* Radio & Checkbox focus and selection accents */
div[data-testid="stRadio"] [aria-checked="true"] {
    color: #166534 !important;
}
div[data-testid="stRadio"] label,
div[data-testid="stCheckbox"] label {
    font-weight: 500 !important;
    color: #1E293B !important;
    font-size: 0.9rem !important;
}

/* Streamlit Forms & Inputs */
div[data-testid="stForm"] {
    background: #FFFFFF;
    border: 1px solid #E2E8F0;
    border-radius: 10px;
    padding: 1.5rem 1.75rem !important;
    box-shadow: 0 1px 3px rgba(0, 0, 0, 0.04);
}

div[data-testid="stFormSubmitButton"] {
    margin-top: 1.25rem !important;
    margin-bottom: 0.25rem !important;
    width: 100% !important;
    clear: both !important;
}

div[data-testid="stTextInput"] input,
div[data-testid="stTextArea"] textarea,
div[data-testid="stSelectbox"] select {
    border-radius: 8px !important;
    border: 1px solid #CBD5E1 !important;
    background-color: #FFFFFF !important;
    color: #0F172A !important;
    font-size: 0.9rem !important;
}

div[data-testid="stTextInput"] input:focus,
div[data-testid="stTextArea"] textarea:focus {
    border-color: #166534 !important;
    box-shadow: 0 0 0 2px rgba(22, 101, 52, 0.15) !important;
}

/* Tabs */
.stTabs [data-baseweb="tab-list"] {
    gap: 4px;
    background-color: #F1F5F9;
    padding: 4px;
    border-radius: 8px;
    border: 1px solid #E2E8F0;
}

.stTabs [data-baseweb="tab"] {
    border-radius: 6px;
    padding: 6px 14px;
    font-weight: 600;
    font-size: 0.85rem;
    color: #64748B;
    border: none !important;
}

.stTabs [aria-selected="true"] {
    background-color: #FFFFFF !important;
    color: #0F172A !important;
    box-shadow: 0 1px 2px rgba(0, 0, 0, 0.06) !important;
}

.stTabs [data-baseweb="tab-highlight"] {
    display: none !important;
}

.stTabs [data-baseweb="tab-border"] {
    display: none !important;
}

/* Baseweb Radio and Selection Elements */
div[data-testid="stRadio"] div[data-baseweb="radio"] input:checked + div {
    border-color: #166534 !important;
    background-color: #166534 !important;
}

div[data-testid="stRadio"] div[data-baseweb="radio"] div:first-child {
    border-color: #94A3B8 !important;
}

div[data-testid="stRadio"] svg {
    fill: #166534 !important;
}

/* Datepicker & Calendar Accent */
[data-baseweb="calendar"] button[aria-selected="true"] {
    background-color: #166534 !important;
}

/* Hide Streamlit dev warnings / header clutter */
div[data-testid="stStatusWidget"] {display: none !important;}
div[data-testid="stToolbar"] {display: none !important;}
header[data-testid="stHeader"] .stDeployButton {display: none !important;}

/* Footer */
.wastedash-footer, .ecogo-footer {
    background: #0F172A;
    color: #94A3B8;
    border-radius: 10px;
    padding: 2.25rem 2rem 1.5rem 2rem;
    margin-top: 3rem;
    border: 1px solid #1E293B;
}

.footer-col-title {
    font-weight: 600;
    font-size: 0.875rem;
    color: #F8FAFC;
    margin-bottom: 0.75rem;
    letter-spacing: 0.02em;
}

.footer-link {
    color: #94A3B8;
    text-decoration: none;
    font-size: 0.825rem;
    display: block;
    margin-bottom: 0.45rem;
    transition: color 0.15s ease;
}

.footer-link:hover {
    color: #F8FAFC;
}

/* Alert boxes */
.stAlert {
    border-radius: 8px !important;
    border: 1px solid #E2E8F0 !important;
}

/* Radio button horizontal styling */
div[role="radiogroup"] {
    gap: 8px;
}

/* ------------------------------------------------------------------ */
/* Password toggle button: display eye SVG, eliminate all text traces */
/* ------------------------------------------------------------------ */
div[data-testid="stTextInput"] button {
    display: inline-flex !important;
    align-items: center !important;
    justify-content: center !important;
    background: transparent !important;
    border: none !important;
    padding: 0 8px !important;
    cursor: pointer !important;
    position: relative !important;
    min-width: 32px !important;
    width: 32px !important;
    height: 32px !important;
    box-shadow: none !important;
    margin: 0 !important;
    overflow: hidden !important;
}

/* Suppress all text nodes inside password button so 'visibility' or 'visibili' is 100% gone */
div[data-testid="stTextInput"] button * {
    font-size: 0 !important;
    line-height: 0 !important;
    color: transparent !important;
    visibility: hidden !important;
    display: inline-block !important;
    width: 0 !important;
    height: 0 !important;
    overflow: hidden !important;
}

/* Vector SVG eye icon on button pseudo-element */
div[data-testid="stTextInput"] button::before {
    content: "" !important;
    display: block !important;
    width: 20px !important;
    height: 20px !important;
    background-repeat: no-repeat !important;
    background-position: center !important;
    background-size: contain !important;
    pointer-events: none !important;
    /* Default: eye icon (obscured password state) */
    background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='20' height='20' viewBox='0 0 24 24' fill='none' stroke='%2364748B' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M2 12s3-7 10-7 10 7 10 7-3 7-10 7-10-7-10-7Z'/%3E%3Ccircle cx='12' cy='12' r='3'/%3E%3C/svg%3E") !important;
}

/* Revealed state (click to hide) */
div[data-testid="stTextInput"] button[aria-label*="Hide"]::before,
div[data-testid="stTextInput"] button[aria-label*="hide"]::before,
div[data-testid="stTextInput"] button[aria-pressed="true"]::before {
    background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='20' height='20' viewBox='0 0 24 24' fill='none' stroke='%2364748B' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M9.88 9.88a3 3 0 1 0 4.24 4.24'/%3E%3Cpath d='M10.73 5.08A10.43 10.43 0 0 1 12 5c7 0 10 7 10 7a13.16 13.16 0 0 1-1.67 2.68'/%3E%3Cpath d='M6.61 6.61A13.526 13.526 0 0 0 2 12s3 7 10 7a9.74 9.74 0 0 0 5.39-1.61'/%3E%3Cline x1='2' x2='22' y1='2' y2='22'/%3E%3C/svg%3E") !important;
}

div[data-testid="stTextInput"] button:hover::before {
    filter: brightness(0.7);
}

/* ------------------------------------------------------------------ */
/* Expander summary chevron: eliminate text overlap ('arrow_down')     */
/* ------------------------------------------------------------------ */
[data-testid="stExpander"] summary,
.stExpander summary {
    display: flex !important;
    align-items: center !important;
    gap: 10px !important;
    padding: 0.75rem 1.1rem !important;
    cursor: pointer !important;
}

[data-testid="stExpander"] summary [data-testid="stIconMaterial"],
.stExpander summary [data-testid="stIconMaterial"] {
    font-size: 0 !important;
    line-height: 0 !important;
    color: transparent !important;
    width: 20px !important;
    min-width: 20px !important;
    height: 20px !important;
    display: inline-flex !important;
    align-items: center !important;
    justify-content: center !important;
    overflow: hidden !important;
    position: relative !important;
    flex-shrink: 0 !important;
}

[data-testid="stExpander"] summary [data-testid="stIconMaterial"]::before,
.stExpander summary [data-testid="stIconMaterial"]::before {
    content: "" !important;
    display: block !important;
    width: 16px !important;
    height: 16px !important;
    background-repeat: no-repeat !important;
    background-position: center !important;
    background-size: contain !important;
    background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='16' height='16' viewBox='0 0 24 24' fill='none' stroke='%23475569' stroke-width='2.5' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='m6 9 6 6 6-6'/%3E%3C/svg%3E") !important;
}

[data-testid="stExpander"]:not([open]) summary [data-testid="stIconMaterial"]::before,
.stExpander:not([open]) summary [data-testid="stIconMaterial"]::before {
    background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='16' height='16' viewBox='0 0 24 24' fill='none' stroke='%23475569' stroke-width='2.5' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='m9 18 6-6-6-6'/%3E%3C/svg%3E") !important;
}

/* Homepage / role-selection return buttons: subtle */
div.stButton > button[data-testid*="back_home_btn"],
div.stButton > button[data-testid*="role_back_home_btn"] {
    background: transparent !important;
    border: 1px solid #CBD5E1 !important;
    color: #52796F !important;
    font-size: 0.82rem !important;
    padding: 0.35rem 0.85rem !important;
    min-height: 2.1rem !important;
}

div.stButton > button[data-testid*="back_home_btn"]:hover,
div.stButton > button[data-testid*="role_back_home_btn"]:hover {
    background: #F0FDF4 !important;
    border-color: #86EFAC !important;
    color: #166534 !important;
}
</style>
"""

# Custom SVG illustrations for crisp retina rendering
SVG_LOGO = """
<svg width="34" height="34" viewBox="0 0 48 48" fill="none" xmlns="http://www.w3.org/2000/svg">
  <rect width="48" height="48" rx="10" fill="#166534"/>
  <path d="M24 10C16.268 10 10 16.268 10 24C10 28.3 11.95 32.14 15 34.72V29.5C14.07 27.92 13.5 26.04 13.5 24C13.5 18.2 18.2 13.5 24 13.5C27.05 13.5 29.8 14.81 31.7 16.9L28 20.6H38V10.6L34.2 14.4C31.65 11.7 28.02 10 24 10Z" fill="#86EFAC"/>
  <path d="M34.5 24C34.5 29.8 29.8 34.5 24 34.5C20.95 34.5 18.2 33.19 16.3 31.1L20 27.4H10V37.4L13.8 33.6C16.35 36.3 19.98 38 24 38C31.732 38 38 31.732 38 24C38 19.7 36.05 15.86 33 13.28V18.5C33.93 20.08 34.5 21.96 34.5 24Z" fill="#DCFCE7"/>
  <circle cx="24" cy="24" r="3.5" fill="#22C55E"/>
</svg>
"""

SVG_HERO_ILLUSTRATION = """<svg width="100%" height="280" viewBox="0 0 520 280" fill="none" xmlns="http://www.w3.org/2000/svg" style="max-width: 480px; display: block; margin: auto;">
<defs>
<linearGradient id="roadGrad" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#1E293B"/><stop offset="100%" stop-color="#0F172A"/></linearGradient>
</defs>
<rect x="0" y="0" width="520" height="280" rx="8" fill="#F8FAFC"/>
<path d="M0 220 L520 220 L520 280 L0 280 Z" fill="url(#roadGrad)"/>
<path d="M40 250 H90 M140 250 H200 M250 250 H310 M360 250 H420 M470 250 H510" stroke="#64748B" stroke-width="2" stroke-dasharray="8 8" stroke-linecap="round"/>
<rect x="60" y="110" width="50" height="110" rx="4" fill="#E2E8F0"/>
<rect x="70" y="125" width="12" height="15" rx="2" fill="#94A3B8"/>
<rect x="90" y="125" width="12" height="15" rx="2" fill="#94A3B8"/>
<rect x="70" y="155" width="12" height="15" rx="2" fill="#94A3B8"/>
<rect x="90" y="155" width="12" height="15" rx="2" fill="#94A3B8"/>
<rect x="125" y="130" width="55" height="90" rx="4" fill="#CBD5E1"/>
<rect x="135" y="145" width="14" height="16" rx="2" fill="#94A3B8"/>
<rect x="155" y="145" width="14" height="16" rx="2" fill="#94A3B8"/>
<g transform="translate(185, 135)">
<rect x="20" y="25" width="150" height="60" rx="8" fill="#FFFFFF" stroke="#CBD5E1" stroke-width="1.5"/>
<rect x="115" y="32" width="45" height="32" rx="4" fill="#F0FDF4"/>
<path d="M125 36 H154 V58 H125 Z" fill="#166534" fill-opacity="0.15"/>
<rect x="20" y="60" width="150" height="12" fill="#166534"/>
<text x="26" y="69" fill="#FFFFFF" font-family="'Inter', sans-serif" font-size="8" font-weight="700" letter-spacing="0.8">WASTEDASH</text>
<circle cx="50" cy="85" r="14" fill="#0F172A"/>
<circle cx="50" cy="85" r="7" fill="#E2E8F0"/>
<circle cx="140" cy="85" r="14" fill="#0F172A"/>
<circle cx="140" cy="85" r="7" fill="#E2E8F0"/>
</g>
<g transform="translate(375, 168)">
<rect x="0" y="8" width="26" height="44" rx="3" fill="#166534"/>
<rect x="-2" y="4" width="30" height="5" rx="2" fill="#14532D"/>
<circle cx="13" cy="24" r="5" fill="#86EFAC"/>
</g>
<g transform="translate(410, 168)">
<rect x="0" y="8" width="26" height="44" rx="3" fill="#0284C7"/>
<rect x="-2" y="4" width="30" height="5" rx="2" fill="#0369A1"/>
<circle cx="13" cy="24" r="5" fill="#7DD3FC"/>
</g>
<g transform="translate(445, 168)">
<rect x="0" y="8" width="26" height="44" rx="3" fill="#EA580C"/>
<rect x="-2" y="4" width="30" height="5" rx="2" fill="#C2410C"/>
<circle cx="13" cy="24" r="5" fill="#FDBA74"/>
</g>
</svg>"""

# Waste Category SVG Icons
SVG_WET_ICON = """
<svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="#166534" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
  <path d="M12 2v20M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6"/>
</svg>
"""

SVG_DRY_ICON = """
<svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="#0284C7" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
  <path d="M21 8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16Z"/>
  <path d="m3.3 7 8.7 5 8.7-5"/>
  <path d="M12 22V12"/>
</svg>
"""

SVG_SANITARY_ICON = """
<svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="#EA580C" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
  <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10"/>
  <path d="m9 12 2 2 4-4"/>
</svg>
"""
