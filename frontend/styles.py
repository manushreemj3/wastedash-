# WasteDash Design System and Styles
# Production-grade SaaS design system for community waste management

CUSTOM_CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Poppins:wght@400;500;600;700&display=swap');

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

.role-selection-card {
    box-sizing: border-box;
    min-height: 240px;
    padding: 1.4rem 1.4rem 1rem;
    margin-bottom: 0.6rem;
    display: flex;
    flex-direction: column;
    justify-content: flex-start;
    align-items: center;
    background: #FFFFFF;
    border: 1px solid #E2E8F0;
    border-radius: 10px;
    box-shadow: 0 1px 3px rgba(0, 0, 0, 0.05);
    text-align: center;
}

.role-selection-card-customer {
    border-top: 4px solid #2D6A4F;
}

.role-selection-card-collector {
    border-top: 4px solid #1565C0;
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

/* WasteDash visual refresh */
html, body, .stApp,
h1, h2, h3, h4, p, label, .stMarkdown, .stText,
.stApp *,
button, input, textarea, select, [data-baseweb] {
    font-family: 'Poppins', sans-serif !important;
}

html, body, .stApp {
    color: #14210f !important;
}

.stApp [data-testid="stIconMaterial"],
.stApp [data-testid*="stIcon"],
.stApp [data-testid*="Icon"],
.stApp .material-symbols-rounded,
.stApp .material-symbols-outlined,
.stApp .material-symbols-sharp,
.stApp span[translate="no"] {
    font-family: 'Material Symbols Rounded' !important;
}

.stApp [style*="color: #16382B"],
.stApp [style*="color: #1F3A2C"],
.stApp [style*="color: #0F172A"] {
    color: #14210f !important;
}

.stApp {
    background: #F2F7F1 !important;
}

.block-container {
    width: 100% !important;
    max-width: 100% !important;
    margin: 0 !important;
    padding: 0.1rem 2rem 3rem !important;
}

@media (max-width: 760px) {
    .block-container {
        padding: 0.1rem 16px 2rem !important;
    }

    div[data-testid="stHorizontalBlock"] {
        flex-wrap: wrap !important;
        gap: 0.75rem !important;
    }

    div[data-testid="stHorizontalBlock"] > div[data-testid="column"] {
        flex: 1 1 100% !important;
        min-width: 100% !important;
    }

    .st-key-active_pickup_ [data-testid="stVerticalBlock"]:has(> [class*="st-key-inspection_card_"]) {
        grid-template-columns: minmax(0, 1fr) !important;
    }

    .st-key-wastedash_nav [data-testid="stHorizontalBlock"] {
        flex-wrap: wrap !important;
    }

    .st-key-wastedash_nav [data-testid="stHorizontalBlock"] > [data-testid="column"],
    .st-key-wastedash_nav [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {
        flex: 1 1 100% !important;
        min-width: 100% !important;
    }
}

.hero-box,
.booking-hero-card,
.customer-booking-hero {
    background: #15422C !important;
    border-color: #15422C !important;
    border-radius: 24px !important;
}

.booking-hero-card,
.customer-booking-hero {
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    box-sizing: border-box;
    min-height: 640px;
    padding: 2rem !important;
    color: #fff !important;
}

.partner-portal-hero {
    background: #15422C !important;
    border-color: #15422C !important;
    border-radius: 24px !important;
}

.partner-portal-hero h1,
.partner-portal-hero h2,
.partner-portal-hero h3,
.partner-portal-hero h4,
.partner-portal-hero p,
.customer-dashboard-hero h1,
.customer-dashboard-hero h2,
.customer-dashboard-hero h3,
.customer-dashboard-hero h4,
.customer-dashboard-hero p,
.hero-box h1,
.hero-box h2,
.hero-box h3,
.hero-box h4,
.hero-box p,
.customer-booking-hero h1,
.customer-booking-hero h2,
.customer-booking-hero h3,
.customer-booking-hero h4,
.customer-booking-hero p {
    color: #fff !important;
}

.hero-subtitle {
    color: #fff !important;
}

.customer-dashboard-hero {
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    min-height: 480px;
    box-sizing: border-box;
}

.customer-dashboard-truck {
    display: block;
    width: 85%;
    max-width: 460px;
    height: auto;
    min-height: 0;
    flex-shrink: 1;
    object-fit: contain;
    max-height: 40vh;
    margin: 2rem auto 0;
}

.st-key-customer_dashboard_layout {
    width: 100% !important;
}

.customer-side-panel {
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    min-height: 0;
    box-sizing: border-box;
    height: calc(100vh - 7.25rem);
    padding: 2rem;
    background: #15422C;
    border: 1px solid #15422C;
    border-radius: 24px;
    color: #fff;
}

.customer-side-panel h1,
.customer-side-panel p {
    color: #fff !important;
}

.customer-side-panel h1 {
    margin: 0 0 1.25rem;
    font-size: clamp(2rem, 3vw, 2.8rem);
    line-height: 1.12;
    letter-spacing: -0.03em;
}

.customer-side-panel p {
    margin: 0;
    font-size: 1rem;
    line-height: 1.6;
}

.customer-stat-grid {
    display: grid;
    grid-template-columns: repeat(5, minmax(0, 1fr));
    gap: 0.75rem;
    margin-bottom: 1.25rem;
}

.customer-stat-card {
    display: flex;
    flex-direction: column;
    justify-content: center;
    min-height: 88px;
    box-sizing: border-box;
    padding: 0.85rem 1rem;
    background: #fff;
    border: 1px solid #D8E3D7;
    border-radius: 14px;
}

.customer-stat-card span {
    color: #738a76;
    font-size: 0.75rem;
    font-weight: 600;
    line-height: 1.3;
}

.customer-stat-card strong {
    margin-top: 0.35rem;
    color: #14210f;
    font-size: 1.35rem;
    line-height: 1.2;
}

.st-key-segregation_notice {
    position: relative !important;
    box-sizing: border-box !important;
    margin-bottom: 1.3rem !important;
    padding: 1rem 3.25rem 1rem 1.1rem !important;
    background: #FFF8E1 !important;
    border: 1px solid #FFD54F !important;
    border-radius: 16px !important;
    color: #6D4C00 !important;
}

.st-key-segregation_notice [data-testid="stMarkdownContainer"] p {
    margin: 0 !important;
    color: #6D4C00 !important;
}

div.st-key-segregation_notice .st-key-dismiss_segregation_notice {
    position: absolute !important;
    top: 10px !important;
    right: 10px !important;
    width: 28px !important;
    height: 28px !important;
    margin: 0 !important;
    padding: 0 !important;
    z-index: 1 !important;
}

div.st-key-segregation_notice .st-key-dismiss_segregation_notice div.stButton,
div.st-key-segregation_notice .st-key-dismiss_segregation_notice button {
    box-sizing: border-box !important;
    width: 28px !important;
    min-width: 28px !important;
    max-width: 28px !important;
    height: 28px !important;
    min-height: 28px !important;
    max-height: 28px !important;
    margin: 0 !important;
    padding: 0 !important;
    border: 0 !important;
    border-radius: 50% !important;
    background: transparent !important;
    color: #6B4E00 !important;
    box-shadow: none !important;
    display: flex !important;
    align-items: center !important;
    justify-content: center !important;
    line-height: 1 !important;
}

div.st-key-segregation_notice div.st-key-dismiss_segregation_notice div.stButton > button:hover {
    background: #FFF1CC !important;
    border-color: transparent !important;
    color: #6B4E00 !important;
}

div.st-key-segregation_notice .st-key-dismiss_segregation_notice button:focus-visible {
    outline: 2px solid #D6B95D !important;
    outline-offset: 1px !important;
}

div.st-key-segregation_notice .st-key-dismiss_segregation_notice button p {
    margin: 0 !important;
    color: inherit !important;
}

@media (min-width: 641px) {
    /* Accounts for top padding, navbar, the Streamlit block gap, and 16px below the panel. */
    #stMain:has(.st-key-customer_dashboard_layout) {
        height: 100vh !important;
        overflow: hidden !important;
    }

    #stMain:has(.st-key-customer_dashboard_layout) .block-container {
        height: 100% !important;
        max-height: 100% !important;
        overflow: hidden !important;
        padding-bottom: 0.5rem !important;
    }

    .st-key-customer_dashboard_layout {
        height: calc(100vh - 7.25rem) !important;
        max-height: calc(100vh - 7.25rem) !important;
        overflow: hidden !important;
    }

    .st-key-customer_dashboard_layout > [data-testid="stVerticalBlock"] {
        height: 100% !important;
        min-height: 0 !important;
    }

    .st-key-customer_dashboard_layout [data-testid="stHorizontalBlock"]:has(.hero-panel) {
        height: 100% !important;
        min-height: 0 !important;
        align-items: stretch !important;
    }

    .st-key-customer_dashboard_layout [data-testid="stHorizontalBlock"]:has(.hero-panel) > [data-testid="column"] {
        height: 100% !important;
        min-height: 0 !important;
    }

    .customer-side-panel {
        height: calc(100vh - 7.25rem) !important;
        max-height: calc(100vh - 7.25rem) !important;
    }

    .st-key-customer_dashboard_scroll {
        box-sizing: border-box !important;
        height: calc(100vh - 7.25rem) !important;
        max-height: calc(100vh - 7.25rem) !important;
        min-height: 0 !important;
        overflow-x: hidden !important;
        overflow-y: auto !important;
        overscroll-behavior: contain;
    }
}

.partner-portal-hero h1,
.partner-portal-hero p {
    color: #fff !important;
}

.booking-hero-card h1,
.booking-hero-card p,
.customer-booking-hero h1,
.customer-booking-hero p {
    color: #fff !important;
}

.eco-card,
.metric-box,
.timeline-container,
div[data-testid="stForm"],
div[data-testid="stVerticalBlockBorderWrapper"] {
    background: #fff;
    border: 1px solid #D8E3D7 !important;
    border-radius: 14px !important;
    box-shadow: none !important;
}

.eco-card {
    padding: 1.25rem 1.4rem;
}

.metric-box {
    padding: 1rem 1.1rem;
}

.metric-box-title,
.metric-box-sub {
    color: #738a76 !important;
}

.metric-box-value {
    color: #14210f !important;
}

.st-key-wastedash_nav {
    width: 100% !important;
    box-sizing: border-box !important;
    background: transparent !important;
    border: 0 !important;
    border-radius: 0 !important;
    padding: 0 !important;
    margin-bottom: 1.25rem !important;
    box-shadow: none !important;
}

.st-key-wastedash_nav [data-testid="stHorizontalBlock"] {
    flex-wrap: nowrap !important;
    align-items: center !important;
    gap: 0.5rem !important;
}

.st-key-wastedash_nav [data-testid="stHorizontalBlock"] > [data-testid="column"],
.st-key-wastedash_nav [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {
    min-width: 0 !important;
}

.wastedash-brand {
    color: #14210F !important;
    font-family: 'Poppins', sans-serif !important;
    font-size: 1.35rem;
    font-weight: 700;
    letter-spacing: -0.02em;
    white-space: nowrap;
}

div.stButton > button,
div[data-testid="stFormSubmitButton"] > button,
button[data-testid="baseButton-primary"],
button[data-testid="baseButton-secondary"],
button[kind="primary"],
button[kind="secondary"],
button[kind="formSubmit"] {
    border-radius: 999px !important;
    font-family: 'Poppins', sans-serif !important;
    border-color: #cfdfcf !important;
}

div.stButton > button[kind="primary"],
div[data-testid="stFormSubmitButton"] > button,
button[data-testid="baseButton-primary"],
button[kind="primary"],
button[kind="formSubmit"] {
    background: #0F3321 !important;
    border-color: #0F3321 !important;
    color: #fff !important;
}

div.stButton > button[kind="secondary"],
button[data-testid="baseButton-secondary"],
button[kind="secondary"] {
    background: #fff !important;
    border-color: #738a76 !important;
    color: #14210f !important;
}

div[data-testid="stTextInput"] input,
div[data-testid="stTextArea"] textarea,
div[data-testid="stDateInput"] input,
div[data-testid="stSelectbox"] [data-baseweb="select"] > div,
div[data-testid="stTimeInput"] input {
    border-radius: 10px !important;
    border-color: #738a76 !important;
    color: #14210f !important;
}

div[data-testid="stTextInput"] input:focus,
div[data-testid="stTextArea"] textarea:focus,
div[data-testid="stDateInput"] input:focus {
    border-color: #1f6b3f !important;
    box-shadow: 0 0 0 2px rgba(31, 107, 63, 0.14) !important;
}

[data-testid="stProgressBar"] > div > div,
[data-testid="stProgressBar"] [role="progressbar"] > div {
    background: #1f6b3f !important;
}

.category-badge,
.nav-pill,
.role-badge {
    border-radius: 999px !important;
}

.category-badge.wet,
.category-badge.dry,
.category-badge.sanitary {
    background: #d8ead9 !important;
    color: #14422a !important;
    border-color: #cfdfcf !important;
}

.stTabs [data-baseweb="tab-list"] {
    background: #fff !important;
    border-color: #cfdfcf !important;
    border-radius: 999px !important;
}

.stTabs [data-baseweb="tab"] {
    border-radius: 999px !important;
}

.stTabs [aria-selected="true"] {
    background: #A9D6AE !important;
    color: #14210F !important;
}

.timeline-dot.done {
    background: #15422C !important;
}

.hero-title,
.hero-subtitle,
.hero-feature-item {
    max-width: none !important;
}

h1, h2, h3, h4 {
    color: #14210f !important;
}

.hero-title,
.customer-booking-hero h1,
.customer-booking-hero p {
    color: #fff !important;
}

div[style*="background: #0F291E"] {
    background: #15422C !important;
    border-color: #15422C !important;
    border-radius: 20px !important;
}

.customer-booking-hero .customer-booking-truck {
    display: block;
    width: 85%;
    height: auto;
    max-width: 356px;
    margin: auto auto 0;
    object-fit: contain;
}

[class*="st-key-inspection_card_"] {
    border-color: #D8E3D7 !important;
    border-radius: 14px !important;
    background: #fff !important;
}

div[data-testid="stFileUploader"],
div[data-testid="stCameraInput"] {
    border: 1px solid #D8E3D7 !important;
    border-radius: 14px !important;
    background: #fff !important;
    padding: 0.9rem !important;
}

div[data-testid="stFileUploader"] button,
div[data-testid="stCameraInput"] button {
    border-radius: 999px !important;
    background: #0F3321 !important;
    color: #fff !important;
}

[data-testid="stProgressBar"] > div:first-child {
    background: #d8ead9 !important;
}

.st-key-active_pickup_ [data-testid="stVerticalBlock"]:has(> [class*="st-key-inspection_card_"]) {
    display: grid !important;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    align-items: start;
    column-gap: 1rem;
}

.st-key-active_pickup_ [data-testid="stVerticalBlock"]:has(> [class*="st-key-inspection_card_"]) > *:not([class*="st-key-inspection_card_"]) {
    grid-column: 1 / -1;
}

@media (max-width: 760px) {
    .st-key-active_pickup_ [data-testid="stVerticalBlock"]:has(> [class*="st-key-inspection_card_"]) {
        grid-template-columns: minmax(0, 1fr) !important;
    }

}

div.st-key-wastedash_nav [class*="st-key-nav_home"] button[kind="primary"],
div.st-key-wastedash_nav [class*="st-key-nav_bookings"] button[kind="primary"],
div.st-key-wastedash_nav [class*="st-key-nav_customer_book"] button[kind="primary"],
div.st-key-wastedash_nav [class*="st-key-nav_rewards"] button[kind="primary"],
div.st-key-wastedash_nav [class*="st-key-nav_violations"] button[kind="primary"],
div.st-key-wastedash_nav [class*="st-key-nav_customer_quiz"] button[kind="primary"],
div.st-key-wastedash_nav [class*="st-key-nav_collector_quiz"] button[kind="primary"],
div.st-key-wastedash_nav [class*="st-key-nav_collector_open"] button[kind="primary"],
div.st-key-wastedash_nav [class*="st-key-nav_collector_active"] button[kind="primary"],
div.st-key-wastedash_nav [class*="st-key-nav_collector_completed"] button[kind="primary"],
div.st-key-wastedash_nav [class*="st-key-nav_collector_inspections"] button[kind="primary"] {
    background: #A9D6AE !important;
    border-color: #A9D6AE !important;
    color: #14210F !important;
}

div.st-key-wastedash_nav [class*="st-key-nav_home"] button[kind="primary"]:is(:hover, :active, :focus, :focus-visible),
div.st-key-wastedash_nav [class*="st-key-nav_bookings"] button[kind="primary"]:is(:hover, :active, :focus, :focus-visible),
div.st-key-wastedash_nav [class*="st-key-nav_customer_book"] button[kind="primary"]:is(:hover, :active, :focus, :focus-visible),
div.st-key-wastedash_nav [class*="st-key-nav_rewards"] button[kind="primary"]:is(:hover, :active, :focus, :focus-visible),
div.st-key-wastedash_nav [class*="st-key-nav_violations"] button[kind="primary"]:is(:hover, :active, :focus, :focus-visible),
div.st-key-wastedash_nav [class*="st-key-nav_customer_quiz"] button[kind="primary"]:is(:hover, :active, :focus, :focus-visible),
div.st-key-wastedash_nav [class*="st-key-nav_collector_quiz"] button[kind="primary"]:is(:hover, :active, :focus, :focus-visible),
div.st-key-wastedash_nav [class*="st-key-nav_collector_open"] button[kind="primary"]:is(:hover, :active, :focus, :focus-visible),
div.st-key-wastedash_nav [class*="st-key-nav_collector_active"] button[kind="primary"]:is(:hover, :active, :focus, :focus-visible),
div.st-key-wastedash_nav [class*="st-key-nav_collector_completed"] button[kind="primary"]:is(:hover, :active, :focus, :focus-visible),
div.st-key-wastedash_nav [class*="st-key-nav_collector_inspections"] button[kind="primary"]:is(:hover, :active, :focus, :focus-visible) {
    background: #A9D6AE !important;
    border-color: #A9D6AE !important;
    color: #14210F !important;
}

.st-key-wastedash_nav button {
    min-height: 2.4rem !important;
    white-space: nowrap !important;
    padding-left: 12px !important;
    padding-right: 12px !important;
    box-shadow: none !important;
}

.st-key-wastedash_nav button,
.st-key-wastedash_nav button p,
.st-key-wastedash_nav button div {
    overflow: visible !important;
    text-overflow: clip !important;
    white-space: nowrap !important;
}

.st-key-wastedash_nav button p,
.st-key-wastedash_nav button [data-testid="stMarkdownContainer"] {
    width: max-content !important;
    max-width: none !important;
}

div.st-key-wastedash_nav [data-testid="stHorizontalBlock"] {
    align-items: center !important;
}

.partner-portal-hero h1 {
    color: #fff !important;
}

div[style*="background: #0F291E"] h1,
div[style*="background: #0F291E"] h2,
div[style*="background: #0F291E"] h3,
div[style*="background: #0F291E"] h4,
div[style*="background: #0F291E"] p {
    color: #fff !important;
}

div[style*="background: #0F291E"] button,
div[style*="background: #0F291E"] button:hover,
div[style*="background: #0F291E"] button:active,
div[style*="background: #0F291E"] button:focus,
div[style*="background: #0F291E"] button:focus-visible {
    background: #0F3321 !important;
    border-color: #0F3321 !important;
    color: #fff !important;
    outline-color: #A9D6AE !important;
}

div.stButton > button[kind="primary"]:hover,
div.stButton > button[kind="primary"]:active,
div.stButton > button[kind="primary"]:focus,
div.stButton > button[kind="primary"]:focus-visible,
div[data-testid="stFormSubmitButton"] > button:hover,
div[data-testid="stFormSubmitButton"] > button:active,
div[data-testid="stFormSubmitButton"] > button:focus,
div[data-testid="stFormSubmitButton"] > button:focus-visible {
    background: #0F3321 !important;
    border-color: #0F3321 !important;
    color: #fff !important;
}

.partner-portal-hero button,
.customer-dashboard-hero button,
.customer-booking-hero button,
.hero-box button,
.partner-portal-hero button:hover,
.partner-portal-hero button:active,
.partner-portal-hero button:focus,
.partner-portal-hero button:focus-visible,
.customer-dashboard-hero button:hover,
.customer-dashboard-hero button:active,
.customer-dashboard-hero button:focus,
.customer-dashboard-hero button:focus-visible,
.customer-booking-hero button:hover,
.customer-booking-hero button:active,
.customer-booking-hero button:focus,
.customer-booking-hero button:focus-visible,
.hero-box button:hover,
.hero-box button:active,
.hero-box button:focus,
.hero-box button:focus-visible {
    background: #0F3321 !important;
    border-color: #0F3321 !important;
    color: #fff !important;
    outline-color: #A9D6AE !important;
}

.customer-booking-hero {
    min-height: 640px;
}

@media (max-width: 760px) {
    .customer-booking-hero {
        min-height: 460px;
    }

    .st-key-wastedash_nav [data-testid="stHorizontalBlock"] {
        flex-wrap: wrap !important;
    }

    .st-key-wastedash_nav [data-testid="stHorizontalBlock"] > [data-testid="column"] {
        flex: 1 1 100% !important;
        min-width: 100% !important;
    }

    .customer-stat-grid {
        grid-template-columns: repeat(2, minmax(0, 1fr));
    }
}

@media (max-width: 1100px) {
    .st-key-wastedash_nav [data-testid="stHorizontalBlock"]:not(:has(.wastedash-brand)) {
        flex-wrap: wrap !important;
    }

    .st-key-wastedash_nav [data-testid="stHorizontalBlock"]:not(:has(.wastedash-brand)) > [data-testid="column"],
    .st-key-wastedash_nav [data-testid="stHorizontalBlock"]:not(:has(.wastedash-brand)) > [data-testid="stColumn"] {
        flex: 0 0 auto !important;
        width: max-content !important;
        min-width: max-content !important;
    }

    .st-key-wastedash_nav [data-testid="stHorizontalBlock"]:not(:has(.wastedash-brand)) button {
        width: auto !important;
        min-width: max-content !important;
    }
}

@media (min-width: 641px) and (max-width: 760px) {
    .st-key-customer_dashboard_layout [data-testid="stHorizontalBlock"]:has(.hero-panel) {
        flex-wrap: nowrap !important;
    }

    .st-key-customer_dashboard_layout [data-testid="stHorizontalBlock"]:has(.hero-panel) > [data-testid="column"]:first-child {
        flex: 35 1 0% !important;
        min-width: 0 !important;
    }

    .st-key-customer_dashboard_layout [data-testid="stHorizontalBlock"]:has(.hero-panel) > [data-testid="column"]:last-child {
        flex: 65 1 0% !important;
        min-width: 0 !important;
    }
}

@media (max-width: 640px) {
    #stMain:has(.st-key-customer_dashboard_layout) {
        height: auto !important;
        max-height: none !important;
        overflow-x: hidden !important;
        overflow-y: auto !important;
    }

    #stMain:has(.st-key-customer_dashboard_layout) .block-container {
        height: auto !important;
        max-height: none !important;
        overflow: visible !important;
    }

    .st-key-customer_dashboard_layout {
        height: auto !important;
        max-height: none !important;
        overflow: visible !important;
    }

    .st-key-customer_dashboard_layout > [data-testid="stVerticalBlock"],
    .st-key-customer_dashboard_layout [data-testid="stHorizontalBlock"]:has(.hero-panel),
    .st-key-customer_dashboard_layout [data-testid="stHorizontalBlock"]:has(.hero-panel) > [data-testid="column"] {
        height: auto !important;
        max-height: none !important;
    }

    .st-key-customer_dashboard_scroll {
        height: auto !important;
        max-height: none !important;
        min-height: 0 !important;
        overflow: visible !important;
    }

    .customer-side-panel {
        height: auto !important;
        max-height: none !important;
    }
}

div.stButton > button,
div.stButton > button *,
div[data-testid="stFormSubmitButton"] > button,
div[data-testid="stFormSubmitButton"] > button * {
    overflow: visible !important;
    text-overflow: clip !important;
    white-space: nowrap !important;
}

div[class*="st-key-bk_remove_waste_row_"] button,
div[class*="st-key-insp_remove_photo_"] button {
    padding-left: 12px !important;
    padding-right: 12px !important;
}

div[class*="st-key-bk_remove_waste_row_"] div.stButton {
    margin: 0 !important;
}

div[class*="st-key-insp_camera_"] {
    max-width: 480px !important;
}

div[class*="st-key-insp_camera_"] video,
div[class*="st-key-insp_camera_"] img {
    width: 100% !important;
    max-width: 480px !important;
    height: auto !important;
    object-fit: contain !important;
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
