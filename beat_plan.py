import streamlit as st
import pandas as pd
from datetime import date, timedelta, datetime
import calendar
import re
import io
import smtplib
from email.message import EmailMessage
from supabase import create_client, Client

# ====================== PAGE CONFIG ======================
st.set_page_config(
    page_title="Beat Plan Pro",
    page_icon="🚀",
    layout="wide",
    initial_sidebar_state="expanded"
)

# ====================== SUPABASE CONFIG ======================
# Prefers Streamlit secrets (.streamlit/secrets.toml with SUPABASE_URL / SUPABASE_KEY).
# Falls back to the values below so the app keeps working unchanged.
_FALLBACK_URL = "https://kueicdruccvbempjvxzn.supabase.co"
_FALLBACK_KEY = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6Imt1ZWljZHJ1Y2N2YmVtcGp2eHpuIiwicm9sZSI6ImFub24iLCJpYXQiOjE3ODExMjE0MTcsImV4cCI6MjA5NjY5NzQxN30.aWkQ85Wq-iP2Gp1W1dfoATdRhR0rFcc1H6CGtK_zDE0"
try:
    SUPABASE_URL = st.secrets.get("SUPABASE_URL", _FALLBACK_URL)
    SUPABASE_KEY = st.secrets.get("SUPABASE_KEY", _FALLBACK_KEY)
except Exception:
    SUPABASE_URL, SUPABASE_KEY = _FALLBACK_URL, _FALLBACK_KEY

try:
    supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)
except Exception as e:
    st.error(f"❌ Failed to connect to Supabase: {e}")
    st.stop()

# ====================== BUSINESS RULES ======================
MIN_VISITS_PER_DAY = 3      # a day with fewer visits is NOT considered submitted
MAX_VISITS_PER_DAY = 10
AUTO_MIN_PER_DAY = 5        # auto planner: every planned day has at least this many stores
SKIP_SUNDAYS = True         # Sunday is the weekly off: no plan allowed, not counted in compliance
PLAN_ONLY_NEXT_MONTH = True # True = employees can only plan dates in NEXT calendar month


def get_plan_window():
    """(first_day, last_day) of the month that is open for planning."""
    today = date.today()
    if not PLAN_ONLY_NEXT_MONTH:
        return today, None
    y, m = (today.year + 1, 1) if today.month == 12 else (today.year, today.month + 1)
    return date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])


def plan_date_kwargs():
    """kwargs for st.date_input on every planning screen."""
    first, last = get_plan_window()
    if not PLAN_ONLY_NEXT_MONTH:
        return {"value": date.today()}
    return {"value": first, "min_value": first, "max_value": last}


def plan_window_text():
    first, last = get_plan_window()
    return f"{first.strftime('%d %b')} – {last.strftime('%d %b %Y')}" if last else "any date"

# ====================== STYLING ======================
st.markdown("""
<style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800;900&display=swap');

    html, body, [class*="css"] { font-family: 'Inter', sans-serif; }
    .stApp { background: #f0f4f8; }

    .main-header {
        font-size: 42px; font-weight: 900; letter-spacing: -1.5px;
        background: linear-gradient(135deg, #1a56db 0%, #06b6d4 100%);
        -webkit-background-clip: text; -webkit-text-fill-color: transparent;
        text-align: center; margin: 10px 0 4px;
    }
    .sub-header {
        text-align: center; color: #64748b; font-size: 14px;
        font-weight: 600; margin-bottom: 28px; letter-spacing: 0.5px;
    }

    .metric-card {
        background: #ffffff; padding: 22px 20px; border-radius: 18px;
        border: 1.5px solid #e8edf5;
        box-shadow: 0 2px 12px rgba(0,0,0,0.06);
        margin-bottom: 16px; position: relative; overflow: hidden;
    }
    .metric-card::before {
        content: ''; position: absolute; top: 0; left: 0;
        width: 4px; height: 100%; border-radius: 18px 0 0 18px;
    }
    .metric-card.blue::before  { background: linear-gradient(180deg, #1a56db, #06b6d4); }
    .metric-card.green::before { background: linear-gradient(180deg, #10b981, #34d399); }
    .metric-card.amber::before { background: linear-gradient(180deg, #f59e0b, #fbbf24); }
    .metric-card.red::before   { background: linear-gradient(180deg, #ef4444, #f87171); }
    .metric-card.purple::before{ background: linear-gradient(180deg, #8b5cf6, #a78bfa); }

    .metric-icon  { font-size: 28px; margin-bottom: 10px; }
    .metric-label { color: #94a3b8; font-size: 12px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.8px; margin-bottom: 6px; }
    .metric-value { font-size: 34px; font-weight: 900; color: #0f172a; line-height: 1; }
    .metric-sub   { font-size: 12px; color: #94a3b8; margin-top: 6px; font-weight: 500; }

    .emp-card {
        background: #ffffff; border-radius: 14px; padding: 16px 18px;
        margin-bottom: 10px; border: 1.5px solid #e8edf5;
        box-shadow: 0 1px 6px rgba(0,0,0,0.05);
        display: flex; align-items: center; gap: 14px;
    }
    .emp-avatar {
        width: 44px; height: 44px; border-radius: 50%;
        display: flex; align-items: center; justify-content: center;
        font-weight: 800; font-size: 16px; flex-shrink: 0;
    }
    .emp-avatar.done    { background: #d1fae5; color: #065f46; }
    .emp-avatar.pending { background: #fee2e2; color: #991b1b; }
    .emp-info           { flex: 1; }
    .emp-name           { font-weight: 700; color: #1e293b; font-size: 15px; }
    .emp-code           { font-size: 12px; color: #94a3b8; font-weight: 500; margin-top: 2px; }
    .emp-badge {
        padding: 4px 12px; border-radius: 20px; font-size: 12px;
        font-weight: 700; flex-shrink: 0;
    }
    .badge-done    { background: #d1fae5; color: #065f46; }
    .badge-pending { background: #fee2e2; color: #991b1b; }
    .emp-count { font-size: 13px; color: #64748b; font-weight: 600; margin-top: 3px; }

    .section-head {
        font-size: 15px; font-weight: 800; color: #1e293b; margin: 20px 0 12px;
        display: flex; align-items: center; gap: 8px;
    }
    .section-line { flex: 1; height: 1px; background: #e2e8f0; }

    .store-card {
        background: #ffffff; padding: 16px 20px; border-radius: 14px;
        border: 1.5px solid #e8edf5; box-shadow: 0 1px 6px rgba(0,0,0,0.05);
        margin-bottom: 10px;
    }
    .store-name  { font-weight: 700; font-size: 16px; color: #1e293b; margin-bottom: 6px; }
    .store-meta  { font-size: 13px; color: #64748b; line-height: 1.8; }
    .store-chip  {
        display: inline-block; padding: 2px 10px; border-radius: 20px;
        background: #eff6ff; color: #1a56db; font-size: 12px; font-weight: 600;
        margin-right: 8px;
    }

    .progress-wrap {
        background: #ffffff; border-radius: 16px; padding: 20px 22px;
        border: 1.5px solid #e8edf5; box-shadow: 0 1px 6px rgba(0,0,0,0.05);
        margin-bottom: 20px;
    }
    .progress-label { font-weight: 700; color: #1e293b; font-size: 15px; }
    .progress-track { height: 10px; background: #f1f5f9; border-radius: 10px; margin: 10px 0 6px; overflow: hidden; }
    .progress-fill  { height: 100%; border-radius: 10px; transition: width .4s ease; }

    .stButton > button {
        border-radius: 10px !important; height: 44px !important;
        font-weight: 700 !important; font-size: 14px !important;
        background: linear-gradient(135deg, #1a56db, #06b6d4) !important;
        color: white !important; border: none !important;
        box-shadow: 0 2px 8px rgba(26,86,219,0.3) !important;
        transition: transform .1s ease !important;
    }
    .stButton > button:hover { transform: translateY(-1px) !important; }
    .stButton > button[kind="secondary"] {
        background: #fff !important; color: #ef4444 !important;
        border: 1.5px solid #fecaca !important; box-shadow: none !important;
    }

    [data-testid="stSidebar"] {
        background: linear-gradient(180deg, #0f172a 0%, #1e293b 100%) !important;
    }
    [data-testid="stSidebar"] * { color: #e2e8f0 !important; }
    [data-testid="stSidebar"] .stRadio label { font-weight: 600 !important; }

    .stTextInput > div > div > input {
        border-radius: 10px !important; border: 1.5px solid #e2e8f0 !important;
        font-size: 14px !important;
    }

    [data-testid="stDataFrame"] { border-radius: 12px; overflow: hidden; }

    .stTabs [data-baseweb="tab"] { font-weight: 600; }
    .stTabs [data-baseweb="tab-highlight"] { background: #1a56db; }

    .del-row {
        background: #fff5f5; border: 1.5px solid #fecaca;
        border-radius: 12px; padding: 14px 18px; margin-bottom: 8px;
        display: flex; align-items: center; gap: 12px;
    }
    .del-info { flex: 1; font-size: 14px; color: #1e293b; }
    .del-date { font-size: 12px; color: #94a3b8; margin-top: 3px; }

    .marquee-wrap {
        background: linear-gradient(135deg, #fff7ed, #fef2f2);
        border: 1.5px solid #fed7aa; border-radius: 12px;
        padding: 10px 0; margin-bottom: 18px; overflow: hidden;
        display: flex; align-items: center; white-space: nowrap;
    }
    .marquee-tag {
        flex-shrink: 0; background: #f59e0b; color: #fff; font-weight: 800;
        font-size: 12px; padding: 6px 14px; border-radius: 8px;
        margin: 0 12px; letter-spacing: 0.5px;
    }
    .marquee-track { flex: 1; overflow: hidden; position: relative; }
    .marquee-content {
        display: inline-block; white-space: nowrap;
        animation: marquee-scroll 140s linear infinite;
        font-size: 14px; font-weight: 600; color: #9a3412;
    }
    .marquee-content span { margin-right: 50px; }
    .marquee-wrap:hover .marquee-content { animation-play-state: paused; }
    @keyframes marquee-scroll {
        0%   { transform: translateX(0%); }
        100% { transform: translateX(-50%); }
    }
</style>
""", unsafe_allow_html=True)

# ====================== COLUMN NAME NORMALIZER ======================
COLUMN_MAP = {
    "EmployeeCode": ["employeecode", "employee_code"],
    "EmployeeName": ["employeename", "employee_name"],
    "Password":     ["password"],
    "StoreID":      ["storeid", "store_id"],
    "StoreName":    ["storename", "store_name"],
    "GSTNumber":    ["gstnumber", "gst_number"],
    "City":         ["city"],
    "Store":        ["store"],
    "VisitDate":    ["visitdate", "visit_date"],
    "Username":     ["username"],
}

def normalize_columns(df):
    rename = {}
    lower_map = {c.lower().replace("_", ""): c for c in df.columns}
    for expected, variants in COLUMN_MAP.items():
        if expected in df.columns:
            continue
        for v in variants:
            key = v.lower().replace("_", "")
            if key in lower_map:
                rename[lower_map[key]] = expected
                break
    return df.rename(columns=rename) if rename else df

# ====================== DATABASE FUNCTIONS ======================
def init_db():
    try:
        supabase.table("planned_visits").select("*").limit(1).execute()
        return True
    except Exception as e:
        st.error(f"❌ Supabase connection failed: {e}")
        return False

def clean_dataframe(df, expected_columns):
    if df.empty:
        return df
    df = normalize_columns(df)
    for col in expected_columns:
        if col not in df.columns:
            df[col] = ""
    for col in df.select_dtypes(include=["object"]).columns:
        df[col] = df[col].astype(str).str.strip()
    if "VisitDate" in df.columns:
        df["VisitDate"] = pd.to_datetime(df["VisitDate"], errors="coerce").dt.date
    return df

def load_from_supabase(table_name, columns, keep_id=False):
    try:
        all_rows = []
        batch_size = 1000
        offset = 0
        while True:
            response = supabase.table(table_name).select("*").range(offset, offset + batch_size - 1).execute()
            if not response.data:
                break
            all_rows.extend(response.data)
            if len(response.data) < batch_size:
                break
            offset += batch_size
        if all_rows:
            df = pd.DataFrame(all_rows)
            df = clean_dataframe(df, columns)
            if keep_id and "id" in df.columns:
                pass
            elif not keep_id and "id" in df.columns:
                df = df.drop(columns=["id"])
            return df
        return pd.DataFrame(columns=columns)
    except Exception as e:
        st.warning(f"⚠️ Error loading `{table_name}`: {e}")
        return pd.DataFrame(columns=columns)

def save_master_to_supabase(table_name, df):
    try:
        df_copy = df.copy()
        if "id" in df_copy.columns:
            df_copy = df_copy.drop("id", axis=1)
        for col in df_copy.columns:
            if col == "VisitDate" or pd.api.types.is_datetime64_any_dtype(df_copy[col]):
                df_copy[col] = pd.to_datetime(df_copy[col]).dt.strftime("%Y-%m-%d")
        try:
            supabase.table(table_name).delete().neq("id", -1).execute()
        except Exception:
            pass
        if not df_copy.empty:
            records = df_copy.to_dict("records")
            for i in range(0, len(records), 100):
                supabase.table(table_name).insert(records[i:i+100]).execute()
        return True
    except Exception as e:
        st.error(f"❌ Save failed for `{table_name}`: {e}")
        return False

def _insert_row(table, rec, lower_first=False):
    """Insert a row. Postgres columns may be lowercase (e.g. 'city') while the app uses
    CamelCase ('City') - try the preferred casing, then fall back to the other."""
    lower = {k.lower(): v for k, v in rec.items()}
    first, second = (lower, rec) if lower_first else (rec, lower)
    try:
        return supabase.table(table).insert(first).execute()
    except Exception as e:
        if "PGRST204" in str(e) or "schema cache" in str(e):
            return supabase.table(table).insert(second).execute()
        raise


def _delete_eq(table, col, val):
    try:
        return supabase.table(table).delete().eq(col, val).execute()
    except Exception as e:
        if "42703" in str(e) or "does not exist" in str(e):
            return supabase.table(table).delete().eq(col.lower(), val).execute()
        raise


def insert_planned_visit(record: dict):
    if PLAN_ONLY_NEXT_MONTH:
        _first, _last = get_plan_window()
        _vd = pd.to_datetime(record.get("VisitDate"), errors="coerce")
        if pd.isna(_vd) or not (_first <= _vd.date() <= _last):
            st.error(f"🚫 Planning is open only for {plan_window_text()}.")
            return None
    if SKIP_SUNDAYS:
        _vd2 = pd.to_datetime(record.get("VisitDate"), errors="coerce")
        if not pd.isna(_vd2) and _vd2.weekday() == 6:
            st.error("🚫 Sunday is a weekly off - no plan can be added on a Sunday. Pick another date.")
            return None
    try:
        rec = {k: v for k, v in record.items() if k != "id"}
        if "VisitDate" in rec:
            v = rec["VisitDate"]
            if hasattr(v, "strftime"):
                rec["VisitDate"] = v.strftime("%Y-%m-%d")
            else:
                rec["VisitDate"] = str(v)
        response = _insert_row("planned_visits", rec, lower_first=True)
        if response.data:
            return response.data[0].get("id")
        return None
    except Exception as e:
        st.error(f"❌ Insert failed: {e}")
        return None

def delete_planned_visit(row_id):
    try:
        supabase.table("planned_visits").delete().eq("id", int(row_id)).execute()
        return True
    except Exception as e:
        st.error(f"❌ Delete failed: {e}")
        return False

def insert_gst_row(record: dict):
    try:
        rec = {k: v for k, v in record.items() if k != "id"}
        response = _insert_row("gst_master", rec)
        if response.data:
            return response.data[0].get("id")
        return None
    except Exception as e:
        st.error(f"❌ Store insert failed: {e}")
        return None

def delete_gst_row(store_id):
    try:
        _delete_eq("gst_master", "StoreID", str(store_id))
        return True
    except Exception as e:
        st.error(f"❌ Store delete failed: {e}")
        return False

def insert_employee_row(record: dict):
    try:
        rec = {k: v for k, v in record.items() if k != "id"}
        response = _insert_row("employee_master", rec)
        if response.data:
            return response.data[0].get("id")
        return None
    except Exception as e:
        st.error(f"❌ Employee insert failed: {e}")
        return None

def delete_employee_row(emp_code):
    try:
        _delete_eq("employee_master", "EmployeeCode", str(emp_code))
        return True
    except Exception as e:
        st.error(f"❌ Employee delete failed: {e}")
        return False

# ====================== COLUMN CONSTANTS ======================
EMP_COLS   = ["EmployeeCode", "EmployeeName", "Password"]
GST_COLS   = ["StoreID", "StoreName", "GSTNumber", "City", "EmployeeCode"]
PLAN_COLS  = ["EmployeeCode", "EmployeeName", "City", "Store", "GSTNumber", "StoreID", "VisitDate"]
ADMIN_COLS = ["Username", "Password"]

# Optional columns populated from the uploaded Employee Master. The app remains
# compatible with the old three-column employee table.
EMAIL_COLS = ["EmployeeEmail", "TLEmail", "BMEmail", "TLName", "BMName"]

def _clean_email(value):
    value = str(value or "").strip()
    return value if re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", value) else ""

def _master_column(df, names):
    lookup = {re.sub(r"[^a-z0-9]", "", str(c).lower()): c for c in df.columns}
    for name in names:
        key = re.sub(r"[^a-z0-9]", "", name.lower())
        if key in lookup:
            return lookup[key]
    return None

def prepare_employee_master(uploaded_file):
    """Read the Denave workbook where the real Master headers are on row 3."""
    raw = pd.read_excel(uploaded_file, sheet_name="Master", header=2, dtype=str)
    raw = raw.dropna(how="all").fillna("")
    code = _master_column(raw, ["Emp. ID", "EmployeeCode", "Denave ID"])
    name = _master_column(raw, ["EMP Name", "EmployeeName", "Name"])
    status = _master_column(raw, ["Status", "Final Status"])
    emp_mail = _master_column(raw, ["Denave Mail Id", "Denave Mail ID", "Official ID"])
    tl_mail = _master_column(raw, ["Team Leader Mail ID", "TL Mail ID", "Reporting Manager Mail ID"])
    bm_mail = _master_column(raw, ["BM Mail ID", "Business Manager Mail ID"])
    tl_name = _master_column(raw, ["Team Leader", "Team Leader Name", "Reporting Manager Name"])
    bm_name = _master_column(raw, ["BM Name", "Business Manager Name"])
    if not code or not name:
        raise ValueError("Master sheet must contain Emp. ID and EMP Name columns.")
    out = pd.DataFrame({
        "EmployeeCode": raw[code].str.strip(), "EmployeeName": raw[name].str.strip(),
        "Password": "", "EmployeeEmail": raw[emp_mail].map(_clean_email) if emp_mail else "",
        "TLEmail": raw[tl_mail].map(_clean_email) if tl_mail else "",
        "BMEmail": raw[bm_mail].map(_clean_email) if bm_mail else "",
        "TLName": raw[tl_name].str.strip() if tl_name else "",
        "BMName": raw[bm_name].str.strip() if bm_name else "",
    })
    if status:
        active = raw[status].str.lower().isin(["active", "working", "on roll"])
        out = out[active | raw[status].eq("")]
    out = out[out["EmployeeCode"].ne("")].drop_duplicates("EmployeeCode")
    return out.reset_index(drop=True)

def next_plan_month():
    t = date.today()
    return (t.year + 1, 1) if t.month == 12 else (t.year, t.month + 1)

def monthly_plan_alert_rows(as_of=None):
    """Employees with fewer than MIN_VISITS_PER_DAY planned visits on any
    required day in the next-month plan window."""
    as_of = as_of or date.today()
    y, m = next_plan_month()
    rows = []
    for _, e in st.session_state.employee_df.iterrows():
        ec = str(e.get("EmployeeCode", "")).strip()
        comp = get_month_compliance(ec, y, m)
        gaps = comp[comp["Visits"] < MIN_VISITS_PER_DAY]
        if not gaps.empty:
            rows.append({**e.to_dict(), "MissingDays": len(gaps),
                         "IncompleteDates": ", ".join(gaps["Date"].dt.strftime("%d %b")),
                         "PlanMonth": f"{calendar.month_name[m]} {y}"})
    return pd.DataFrame(rows)

def send_monthly_plan_alerts(alert_df, dry_run=False):
    """Send one employee-level alert. Uses Gmail SMTP secrets and an optional
    Supabase monthly_mail_log table for duplicate prevention."""
    if alert_df.empty:
        return 0, "No pending employees."
    sender = str(st.secrets.get("MAIL_SENDER", "")).strip()
    password = str(st.secrets.get("MAIL_APP_PASSWORD", "")).strip()
    if not dry_run and (not sender or not password):
        return 0, "Configure MAIL_SENDER and MAIL_APP_PASSWORD in Streamlit Secrets."
    sent = 0
    month_key = f"{date.today().year}-{date.today().month:02d}"
    server = None
    try:
        if not dry_run:
            server = smtplib.SMTP("smtp.gmail.com", 587, timeout=30); server.starttls(); server.login(sender, password)
        for _, r in alert_df.iterrows():
            to_addr = _clean_email(r.get("EmployeeEmail"))
            if not to_addr: continue
            cc = [x for x in [_clean_email(r.get("TLEmail")), _clean_email(r.get("BMEmail"))] if x and x != to_addr]
            msg = EmailMessage(); msg["From"] = sender; msg["To"] = to_addr
            if cc: msg["Cc"] = ", ".join(dict.fromkeys(cc))
            msg["Subject"] = f"Action Required: Beat Plan Pending for {r['PlanMonth']}"
            msg.set_content(f"Hi {r.get('EmployeeName', r.get('EmployeeCode'))},\n\nPlease upload your beat plan for {r['PlanMonth']} immediately. The following {r['MissingDays']} required day(s) are missing or have fewer than {MIN_VISITS_PER_DAY} planned stores: {r['IncompleteDates']}.\n\nRegards,\nBeat Plan Team")
            if not dry_run: server.send_message(msg)
            sent += 1
        return sent, "Preview generated." if dry_run else "Alerts sent successfully."
    finally:
        if server: server.quit()

# ====================== INITIALIZE ======================
if not init_db():
    st.stop()

if "employee_df" not in st.session_state:
    st.session_state.employee_df = load_from_supabase("employee_master", EMP_COLS)
if "gst_df" not in st.session_state:
    st.session_state.gst_df = load_from_supabase("gst_master", GST_COLS)
if "planned_df" not in st.session_state:
    st.session_state.planned_df = load_from_supabase("planned_visits", PLAN_COLS, keep_id=True)
if "admin_df" not in st.session_state:
    st.session_state.admin_df = load_from_supabase("admin_master", ADMIN_COLS)

for k, v in {"logged_in": False, "role": "", "emp_code": "", "emp_name": "", "selected_cities": []}.items():
    if k not in st.session_state:
        st.session_state[k] = v

# ====================== HELPERS ======================
def is_valid_gstin(gstin):
    return bool(re.match(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$", str(gstin).strip().upper()))

def get_progress_color(current, max_val):
    pct = (current / max_val) * 100
    return "#ef4444" if pct >= 100 else "#f59e0b" if pct >= 80 else "#10b981"

def safe_col(df, col):
    return df[col] if col in df.columns else pd.Series([""] * len(df))

# ---------- Month / minimum-visit rules ----------
def get_required_days(year, month):
    last = calendar.monthrange(year, month)[1]
    days = [date(year, month, d) for d in range(1, last + 1)]
    if SKIP_SUNDAYS:
        days = [d for d in days if d.weekday() != 6]
    return days

def get_month_compliance(emp_code, year, month):
    plan_df = st.session_state.planned_df
    counts = {}
    if not plan_df.empty and "VisitDate" in plan_df.columns:
        mine = plan_df[safe_col(plan_df, "EmployeeCode").astype(str) == str(emp_code)]
        counts = mine["VisitDate"].value_counts().to_dict()
    rows = []
    for d in get_required_days(year, month):
        c = int(counts.get(d, 0))
        if c >= MIN_VISITS_PER_DAY:
            status = "✅ Complete"
        elif c > 0:
            status = "⚠️ Incomplete"
        else:
            status = "❌ Missing"
        rows.append({"Date": d, "Day": d.strftime("%a"), "Visits": c, "Status": status})
    return pd.DataFrame(rows, columns=["Date", "Day", "Visits", "Status"])

def month_summary(comp_df):
    total = len(comp_df)
    ok = int((comp_df["Visits"] >= MIN_VISITS_PER_DAY).sum()) if total else 0
    return ok, total

def status_message(partial):
    if partial:
        return f"Only {partial} store(s) — minimum {MIN_VISITS_PER_DAY} required"
    return "No record found in database"

# ---------- Pending stores ----------
def get_pending_stores_for_employee(emp_code):
    gst_df = st.session_state.gst_df
    plan_df = st.session_state.planned_df

    emp_stores = gst_df[safe_col(gst_df, "EmployeeCode").astype(str) == str(emp_code)] \
        if not gst_df.empty else pd.DataFrame(columns=GST_COLS)

    if emp_stores.empty:
        return emp_stores

    ever_planned_ids = set(
        safe_col(
            plan_df[safe_col(plan_df, "EmployeeCode").astype(str) == str(emp_code)],
            "StoreID"
        ).astype(str).str.strip()
    ) if not plan_df.empty else set()

    pending = emp_stores[~safe_col(emp_stores, "StoreID").astype(str).str.strip().isin(ever_planned_ids)]
    return pending

def download_beat_plan_button(df, key, filename_prefix="Beat_Plan"):
    if not df.empty:
        dl_df = df.drop(columns=["id"], errors="ignore")
        output = io.BytesIO()
        with pd.ExcelWriter(output, engine="openpyxl") as writer:
            dl_df.to_excel(writer, index=False, sheet_name="Beat Plan")
        output.seek(0)
        st.download_button(
            label="📥 Download Beat Plan (Excel)",
            data=output.getvalue(),
            file_name=f"{filename_prefix}_{date.today().strftime('%Y-%m-%d')}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True,
            key=key,
        )

def download_pending_button(pend_df, key, sel_date):
    if pend_df is None or pend_df.empty:
        return
    cols = [c for c in ["EmployeeCode", "EmployeeName"] if c in pend_df.columns]
    dl_df = pend_df[cols].copy() if cols else pend_df.copy()
    dl_df.insert(0, "Date", sel_date.strftime("%Y-%m-%d"))
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        dl_df.to_excel(writer, index=False, sheet_name="Pending")
    output.seek(0)
    st.download_button(
        label="📥 Download Pending List (Excel)",
        data=output.getvalue(),
        file_name=f"Pending_Beat_Plan_{sel_date.strftime('%Y-%m-%d')}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        use_container_width=True,
        key=key,
    )

def download_pending_stores_button(pend_df, key, filename_prefix="Pending_Stores"):
    if pend_df is None or pend_df.empty:
        return
    cols = [c for c in ["EmployeeCode", "EmployeeName", "StoreID", "StoreName", "City", "GSTNumber"] if c in pend_df.columns]
    dl_df = pend_df[cols].copy() if cols else pend_df.copy()
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        dl_df.to_excel(writer, index=False, sheet_name="Pending Stores")
    output.seek(0)
    st.download_button(
        label="📥 Download Pending Stores (Excel)",
        data=output.getvalue(),
        file_name=f"{filename_prefix}_{date.today().strftime('%Y-%m-%d')}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        use_container_width=True,
        key=key,
    )

def render_pending_marquee(pend_stores):
    if pend_stores is None or pend_stores.empty:
        return
    names = []
    for _, r in pend_stores.iterrows():
        nm = r.get("StoreName", "—")
        ct = r.get("City", "")
        names.append(f"🏪 {nm} ({ct})" if ct else f"🏪 {nm}")
    content = "".join([f"<span>{n}</span>" for n in names * 2])
    st.markdown(f"""
        <div class='marquee-wrap'>
            <div class='marquee-tag'>📦 {len(pend_stores)} NEVER PLANNED</div>
            <div class='marquee-track'>
                <div class='marquee-content'>{content}</div>
            </div>
        </div>""", unsafe_allow_html=True)

def section_header(icon, title):
    st.markdown(f"""
        <div class='section-head'>
            {icon} {title}
            <div class='section-line'></div>
        </div>""", unsafe_allow_html=True)

def fetch_beat_status_live(sel_date):
    try:
        date_str = sel_date.strftime("%Y-%m-%d")
        all_rows = []
        batch_size = 1000
        offset = 0
        while True:
            resp = (
                supabase
                .table("planned_visits")
                .select("*")
                .range(offset, offset + batch_size - 1)
                .execute()
            )
            if not resp.data:
                break
            all_rows.extend(resp.data)
            if len(resp.data) < batch_size:
                break
            offset += batch_size

        if not all_rows:
            return {}

        df = pd.DataFrame(all_rows)
        df = normalize_columns(df)

        if "VisitDate" not in df.columns:
            st.warning("⚠️ VisitDate column not found in planned_visits table.")
            return {}

        df["VisitDate"] = pd.to_datetime(df["VisitDate"], errors="coerce").dt.strftime("%Y-%m-%d")
        df_date = df[df["VisitDate"] == date_str]

        result = {}
        if "EmployeeCode" in df_date.columns:
            for ec in df_date["EmployeeCode"].astype(str):
                ec = ec.strip()
                if ec and ec.lower() != "nan":
                    result[ec] = result.get(ec, 0) + 1
        return result

    except Exception as e:
        st.warning(f"⚠️ Live DB check failed: {e}")
        return {}


def fetch_emp_plans_live(emp_code, sel_date):
    try:
        date_str = sel_date.strftime("%Y-%m-%d")
        all_rows = []
        batch_size = 1000
        offset = 0
        while True:
            resp = (
                supabase
                .table("planned_visits")
                .select("*")
                .range(offset, offset + batch_size - 1)
                .execute()
            )
            if not resp.data:
                break
            all_rows.extend(resp.data)
            if len(resp.data) < batch_size:
                break
            offset += batch_size

        if not all_rows:
            return pd.DataFrame()

        df = pd.DataFrame(all_rows)
        df = normalize_columns(df)

        if "VisitDate" in df.columns:
            df["VisitDate"] = pd.to_datetime(df["VisitDate"], errors="coerce").dt.strftime("%Y-%m-%d")
            df = df[df["VisitDate"] == date_str]
        if "EmployeeCode" in df.columns:
            df = df[df["EmployeeCode"].astype(str).str.strip() == str(emp_code).strip()]

        return df.reset_index(drop=True)

    except Exception as e:
        st.warning(f"⚠️ Could not load details: {e}")
        return pd.DataFrame()

# ====================== AUTO PLAN GENERATOR ======================
def _bulk_insert_planned(records):
    """Insert many planned_visits rows. Tries lowercase column names first, then CamelCase."""
    payload = []
    for r in records:
        if SKIP_SUNDAYS and r["VisitDate"].weekday() == 6:
            continue  # never save a Sunday plan
        p = {k: v for k, v in r.items() if k not in ("id", "Type")}
        p["VisitDate"] = p["VisitDate"].strftime("%Y-%m-%d")
        payload.append(p)
    lower = [{k.lower(): v for k, v in p.items()} for p in payload]
    out = []
    for i in range(0, len(payload), 100):
        try:
            resp = supabase.table("planned_visits").insert(lower[i:i + 100]).execute()
        except Exception as e:
            if "PGRST204" in str(e) or "schema cache" in str(e):
                resp = supabase.table("planned_visits").insert(payload[i:i + 100]).execute()
            else:
                raise
        out.extend(resp.data or [])
    return out


def _bulk_delete_planned(ids):
    ids = [int(i) for i in ids]
    for i in range(0, len(ids), 100):
        supabase.table("planned_visits").delete().in_("id", ids[i:i + 100]).execute()


def build_auto_plan(emp_code, emp_name, employee_stores, pending_stores,
                    dates, per_day, replace, topup):
    """Classic mode. Returns (rows, unplaced_count). Pending stores first, then optional top-up to the daily minimum."""
    if SKIP_SUNDAYS:
        dates = [d for d in dates if d.weekday() != 6]
    plan_df = st.session_state.planned_df
    mine = plan_df[safe_col(plan_df, "EmployeeCode").astype(str) == str(emp_code)] \
        if not plan_df.empty else plan_df

    existing = {}  # date -> set of StoreIDs already planned
    if not replace and not mine.empty and "VisitDate" in mine.columns:
        for d, g in mine.groupby("VisitDate"):
            existing[d] = set(g["StoreID"].astype(str))

    per_day = min(int(per_day), MAX_VISITS_PER_DAY)
    pend = pending_stores.sort_values([c for c in ["City", "StoreName"] if c in pending_stores.columns]) \
        if not pending_stores.empty else pending_stores
    pend_list = pend.to_dict("records") if not pend.empty else []

    rows, day_ids, ptr = [], {}, 0

    def _row(s, d, typ):
        return {
            "EmployeeCode": emp_code, "EmployeeName": emp_name,
            "City": s.get("City", ""), "Store": s.get("StoreName", ""),
            "StoreID": s.get("StoreID", ""), "GSTNumber": s.get("GSTNumber", ""),
            "VisitDate": d, "Type": typ,
        }

    # 1) never-planned stores, filled day by day (grouped by city)
    for d in dates:
        ids = set(existing.get(d, set()))
        cap = per_day - len(ids)
        while cap > 0 and ptr < len(pend_list):
            s = pend_list[ptr]
            ptr += 1
            sid = str(s.get("StoreID", ""))
            if sid in ids:
                continue
            rows.append(_row(s, d, "New"))
            ids.add(sid)
            cap -= 1
        day_ids[d] = ids
    unplaced = len(pend_list) - ptr

    # 2) top-up days still under the minimum with repeat visits
    if topup and not employee_stores.empty:
        pool = employee_stores.sort_values(
            [c for c in ["City", "StoreName"] if c in employee_stores.columns]).to_dict("records")
        p = 0
        for d in dates:
            ids = day_ids[d]
            tries = 0
            while len(ids) < AUTO_MIN_PER_DAY and tries < len(pool) * 2:
                s = pool[p % len(pool)]
                p += 1
                tries += 1
                sid = str(s.get("StoreID", ""))
                if sid in ids:
                    continue
                rows.append(_row(s, d, "Top-up"))
                ids.add(sid)

    return rows, unplaced


def _even_chunks(items, target):
    """Split one city's stores into days. Every day gets at least `target` stores
    (e.g. 7 stores @ target 5 -> ONE day of 7; 12 -> 2 days of 6), never above MAX_VISITS_PER_DAY.
    A city with fewer than `target` stores stays as one (short) day and is topped up / merged later."""
    n = len(items)
    if n == 0:
        return []
    days = max(n // target, -(-n // MAX_VISITS_PER_DAY), 1)
    base, extra = divmod(n, days)
    out, i = [], 0
    for k in range(days):
        size = base + (1 if k < extra else 0)
        out.append(items[i:i + size])
        i += size
    return out


def build_auto_plan_citywise(emp_code, emp_name, employee_stores, pending_stores,
                             dates, per_day, replace, topup, city_order="Most stores first"):
    """City-wise mode: one city per day, next city on the next day (like a field rep's route).
    Returns (rows, unplaced_count)."""
    plan_df = st.session_state.planned_df
    mine = plan_df[safe_col(plan_df, "EmployeeCode").astype(str) == str(emp_code)] \
        if not plan_df.empty else plan_df

    if SKIP_SUNDAYS:
        dates = [d for d in dates if d.weekday() != 6]
    # days that already have plans are left untouched unless "replace" is on
    busy = set()
    if not replace and not mine.empty and "VisitDate" in mine.columns:
        busy = set(mine["VisitDate"].dropna())
    free_days = [d for d in dates if d not in busy]

    per_day = max(min(int(per_day), MAX_VISITS_PER_DAY), AUTO_MIN_PER_DAY)

    def sid(s):
        return str(s.get("StoreID", ""))

    def city_of(s):
        return str(s.get("City", "")).strip() or "—"

    def _row(s, d, typ):
        return {
            "EmployeeCode": emp_code, "EmployeeName": emp_name,
            "City": s.get("City", ""), "Store": s.get("StoreName", ""),
            "StoreID": s.get("StoreID", ""), "GSTNumber": s.get("GSTNumber", ""),
            "VisitDate": d, "Type": typ,
        }

    all_by_city, pend_by_city = {}, {}
    for s in (employee_stores.to_dict("records") if not employee_stores.empty else []):
        all_by_city.setdefault(city_of(s), []).append(s)
    for s in (pending_stores.to_dict("records") if not pending_stores.empty else []):
        pend_by_city.setdefault(city_of(s), []).append(s)
    for dct in (all_by_city, pend_by_city):
        for c in dct:
            dct[c].sort(key=lambda x: str(x.get("StoreName", "")))

    if city_order == "Most stores first":
        cities = sorted(pend_by_city, key=lambda c: (-len(pend_by_city[c]), c))
    else:
        cities = sorted(pend_by_city)

    # ---- build day-blocks (each block = one day) ----
    blocks, small = [], []
    for city in cities:
        for chunk in _even_chunks(pend_by_city[city], per_day):
            items = [(s, "New") for s in chunk]
            if len(items) < AUTO_MIN_PER_DAY and topup:
                ids = {sid(s) for s in chunk}
                for s in all_by_city.get(city, []):
                    if len(items) >= AUTO_MIN_PER_DAY:
                        break
                    if sid(s) in ids:
                        continue
                    items.append((s, "Top-up"))
                    ids.add(sid(s))
            if len(items) >= AUTO_MIN_PER_DAY:
                blocks.append(items)
            else:
                # city too small even after top-up -> merge with other small cities
                small.extend(i for i in items if i[1] == "New")

    if small:
        small.sort(key=lambda x: (city_of(x[0]), str(x[0].get("StoreName", ""))))
        every = [s for c in sorted(all_by_city) for s in all_by_city[c]]
        for chunk in _even_chunks(small, per_day):
            items = list(chunk)
            if len(items) < AUTO_MIN_PER_DAY and topup:
                ids = {sid(s) for s, _ in items}
                for s in every:
                    if len(items) >= AUTO_MIN_PER_DAY:
                        break
                    if sid(s) in ids:
                        continue
                    items.append((s, "Top-up"))
                    ids.add(sid(s))
            blocks.append(items)

    # ---- place blocks on consecutive free days ----
    rows, unplaced, used = [], 0, 0
    for items in blocks:
        if used < len(free_days):
            d = free_days[used]
            used += 1
            rows.extend(_row(s, d, t) for s, t in items)
        else:
            unplaced += sum(1 for _, t in items if t == "New")

    # ---- leftover empty days: rotate cities (repeat visits), one city per day ----
    if topup:
        leftover_days = free_days[used:]
        rot = [c for c in (cities + sorted(set(all_by_city) - set(cities)))
               if len(all_by_city.get(c, [])) >= AUTO_MIN_PER_DAY]
        ptr = {c: 0 for c in rot}
        fallback = [s for c in sorted(all_by_city) for s in all_by_city[c]]
        fb_ptr = 0
        for k, d in enumerate(leftover_days):
            if rot:
                c = rot[k % len(rot)]
                pool = all_by_city[c]
                picks = [pool[(ptr[c] + i) % len(pool)] for i in range(AUTO_MIN_PER_DAY)]
                ptr[c] += AUTO_MIN_PER_DAY
            elif len(fallback) >= AUTO_MIN_PER_DAY:
                picks = [fallback[(fb_ptr + i) % len(fallback)] for i in range(AUTO_MIN_PER_DAY)]
                fb_ptr += AUTO_MIN_PER_DAY
            else:
                break
            rows.extend(_row(s, d, "Top-up") for s in picks)

    return rows, unplaced


def _pending_excluding_dates(emp_code, stores, dates):
    """Never-planned stores for an employee, ignoring plans that fall on `dates`
    (used when those dates are about to be replaced)."""
    plan_df = st.session_state.planned_df
    mine = plan_df[safe_col(plan_df, "EmployeeCode").astype(str) == str(emp_code)] \
        if not plan_df.empty else plan_df
    if not mine.empty and "VisitDate" in mine.columns:
        mine = mine[~mine["VisitDate"].isin(set(dates))]
    ids = set(safe_col(mine, "StoreID").astype(str).str.strip()) if not mine.empty else set()
    return stores[~safe_col(stores, "StoreID").astype(str).str.strip().isin(ids)]


def render_auto_planner_all():
    """Admin: generate the auto plan for ALL employees in one go."""
    emp_df = st.session_state.employee_df
    gst = st.session_state.gst_df
    first, last = get_plan_window()

    if emp_df.empty or "EmployeeCode" not in emp_df.columns:
        st.info("No employees found.")
        return

    c1, c2 = st.columns([3, 2])
    with c1:
        if last:
            rng = st.date_input("📅 Date range", value=(first, last),
                                min_value=first, max_value=last, key="apa_range")
        else:
            rng = st.date_input("📅 Date range",
                                value=(date.today(), date.today() + timedelta(days=29)), key="apa_range")
    with c2:
        per_day = st.number_input(f"Stores per day (min {AUTO_MIN_PER_DAY})", AUTO_MIN_PER_DAY,
                                  MAX_VISITS_PER_DAY, AUTO_MIN_PER_DAY, key="apa_per_day_v2")

    c3, c4, c5 = st.columns(3)
    with c3:
        inc_sun = not SKIP_SUNDAYS
        st.checkbox("Include Sundays", value=False, disabled=True, key="apa_sun_locked",
                    help="Sunday is the weekly off - plans are never created on Sundays.")
    with c4:
        replace = st.checkbox("Replace existing plans on these dates", value=False, key="apa_replace")
    with c5:
        topup = st.checkbox(f"Top up days to {AUTO_MIN_PER_DAY} with repeat visits",
                            value=True, key="apa_topup")

    c6, c7 = st.columns(2)
    with c6:
        city_wise = st.checkbox("🏙️ City-wise plan (one city per day)", value=True, key="apa_citywise")
    with c7:
        city_order = st.selectbox("City order", ["Most stores first", "A–Z"],
                                  key="apa_city_order", disabled=not city_wise)

    if city_wise:
        st.caption(f"🏙️ Plans are built per employee from THEIR OWN stores: all stores of one city go on the "
                   f"same day (at least {AUTO_MIN_PER_DAY}, max {MAX_VISITS_PER_DAY}), then the next city on the next day. "
                   f"Two employees in the same city each get their own independent schedule.")

    if st.button("🔍 Generate Preview for ALL Employees", key="apa_preview_btn", use_container_width=True):
        if not (isinstance(rng, (list, tuple)) and len(rng) == 2):
            st.error("Select both a start and an end date.")
        else:
            s_d, e_d = rng
            dates = [s_d + timedelta(days=i) for i in range((e_d - s_d).days + 1)]
            if not inc_sun:
                dates = [d for d in dates if d.weekday() != 6]
            if not dates:
                st.error("No valid dates in this range.")
            else:
                all_rows, summary, skipped, codes = [], [], [], []
                with st.spinner("Building plans for all employees…"):
                    for _, e in emp_df.iterrows():
                        ec = str(e.get("EmployeeCode", "")).strip()
                        en = e.get("EmployeeName", ec)
                        stores = gst[safe_col(gst, "EmployeeCode").astype(str) == ec] \
                            if not gst.empty else pd.DataFrame(columns=GST_COLS)
                        if stores.empty:
                            skipped.append(f"{en} ({ec})")
                            continue
                        pend = _pending_excluding_dates(ec, stores, dates) if replace \
                            else get_pending_stores_for_employee(ec)
                        if city_wise:
                            rows, unplaced = build_auto_plan_citywise(
                                ec, en, stores, pend, dates, per_day, replace, topup, city_order)
                        else:
                            rows, unplaced = build_auto_plan(
                                ec, en, stores, pend, dates, per_day, replace, topup)
                        all_rows.extend(rows)
                        codes.append(ec)
                        summary.append({
                            "EmployeeCode": ec, "EmployeeName": en,
                            "Stores Assigned": len(stores), "Never Planned": len(pend),
                            "New Visits": sum(1 for r in rows if r["Type"] == "New"),
                            "Top-up Visits": sum(1 for r in rows if r["Type"] == "Top-up"),
                            "Could Not Fit": unplaced,
                        })
                st.session_state.apa_state = {
                    "rows": all_rows, "summary": summary, "skipped": skipped,
                    "codes": codes, "dates": dates, "replace": replace,
                }

    state = st.session_state.get("apa_state")
    if not state:
        return

    rows = state["rows"]
    if not rows:
        st.info("Nothing to add for the selected dates.")
        return

    n_new = sum(1 for r in rows if r["Type"] == "New")
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Employees", len(state["codes"]))
    m2.metric("New (never-planned) visits", n_new)
    m3.metric("Top-up repeat visits", len(rows) - n_new)
    m4.metric("Total rows to save", len(rows))

    if state["skipped"]:
        st.warning(f"⚠️ Skipped (no stores assigned): {', '.join(state['skipped'])}")
    unfit = sum(s["Could Not Fit"] for s in state["summary"])
    if unfit:
        st.warning(f"⚠️ {unfit} pending store(s) could not fit. Increase stores per day, "
                   f"or widen the date range (Sundays are always off).")
    if state["replace"]:
        st.error(f"🗑️ Existing plans of ALL listed employees between "
                 f"{state['dates'][0].strftime('%d %b')} and {state['dates'][-1].strftime('%d %b %Y')} "
                 f"will be DELETED and replaced.")

    st.markdown("#### 📊 Employee-wise summary")
    st.dataframe(pd.DataFrame(state["summary"]), use_container_width=True, hide_index=True)

    # Day-wise city schedule (what each employee does on each date)
    sched = (pd.DataFrame(rows)
             .groupby(["EmployeeCode", "EmployeeName", "VisitDate"])
             .agg(City=("City", lambda s: " + ".join(sorted(set(map(str, s))))),
                  Visits=("StoreID", "count"))
             .reset_index())
    sched["Day"] = pd.to_datetime(sched["VisitDate"]).dt.strftime("%a")
    with st.expander("🗓️ Day-wise city schedule"):
        st.dataframe(sched[["EmployeeCode", "EmployeeName", "VisitDate", "Day", "City", "Visits"]],
                     use_container_width=True, hide_index=True)

    prev = pd.DataFrame(rows)[["EmployeeCode", "EmployeeName", "VisitDate", "Store",
                               "City", "StoreID", "GSTNumber", "Type"]] \
        .sort_values(["EmployeeCode", "VisitDate", "City", "Store"])
    with st.expander(f"👁️ Full preview ({len(prev)} rows)"):
        st.dataframe(prev, use_container_width=True, hide_index=True)

    out = io.BytesIO()
    with pd.ExcelWriter(out, engine="openpyxl") as w:
        prev.to_excel(w, index=False, sheet_name="Auto Plan Preview")
        sched.to_excel(w, index=False, sheet_name="Day-wise City Schedule")
    out.seek(0)
    st.download_button("📥 Download Preview (Excel)", data=out.getvalue(),
                       file_name=f"Auto_Plan_Preview_{date.today().strftime('%Y-%m-%d')}.xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                       use_container_width=True, key="apa_dl")

    b1, b2 = st.columns(2)
    with b1:
        if st.button("✅ Confirm & Save for ALL Employees", key="apa_confirm", use_container_width=True):
            try:
                plan_df = st.session_state.planned_df
                if state["replace"] and not plan_df.empty and "VisitDate" in plan_df.columns:
                    m = safe_col(plan_df, "EmployeeCode").astype(str).isin(set(state["codes"])) & \
                        plan_df["VisitDate"].isin(set(state["dates"]))
                    ids = [i for i in plan_df.loc[m, "id"].tolist()
                           if str(i).lower() not in ("", "nan", "none")] if "id" in plan_df.columns else []
                    if ids:
                        _bulk_delete_planned(ids)
                    st.session_state.planned_df = plan_df[~m].reset_index(drop=True)

                saved, bar = [], st.progress(0.0, text="Saving…")
                for i in range(0, len(rows), 200):
                    saved.extend(_bulk_insert_planned(rows[i:i + 200]))
                    bar.progress(min((i + 200) / len(rows), 1.0), text=f"Saving… {min(i + 200, len(rows))}/{len(rows)}")
                if saved:
                    new_df = clean_dataframe(pd.DataFrame(saved), PLAN_COLS)
                    st.session_state.planned_df = pd.concat(
                        [st.session_state.planned_df, new_df], ignore_index=True)
                st.session_state.apa_state = None
                st.success(f"✅ {len(saved)} visit(s) saved for {len(state['codes'])} employee(s)!")
                st.rerun()
            except Exception as e:
                st.error(f"❌ Auto plan failed: {e}")
    with b2:
        if st.button("✖ Discard", key="apa_discard", use_container_width=True):
            st.session_state.apa_state = None
            st.rerun()


# ====================== LIVE TRACKER ======================
def fetch_plans_range_live(start, end):
    """Fetch planned_visits for [start, end] straight from Supabase (paginated)."""
    rows, batch = [], 1000
    s, e_ = start.strftime("%Y-%m-%d"), end.strftime("%Y-%m-%d")

    def _pull(date_col):
        out, offset = [], 0
        while True:
            resp = (
                supabase.table("planned_visits").select("*")
                .gte(date_col, s).lte(date_col, e_)
                .order("id")
                .range(offset, offset + batch - 1)
                .execute()
            )
            if not resp.data:
                break
            out.extend(resp.data)
            if len(resp.data) < batch:
                break
            offset += batch
        return out

    # Postgres columns are lowercase in this table ("visitdate"); fall back to "VisitDate" just in case.
    try:
        try:
            rows = _pull("visitdate")
        except Exception:
            rows = _pull("VisitDate")
    except Exception as err:
        st.warning(f"⚠️ Live fetch failed: {err}")

    if not rows:
        return pd.DataFrame(columns=PLAN_COLS)

    df = normalize_columns(pd.DataFrame(rows))
    for col in PLAN_COLS:
        if col not in df.columns:
            df[col] = ""
    df["VisitDate"] = pd.to_datetime(df["VisitDate"], errors="coerce").dt.date
    df["EmployeeCode"] = df["EmployeeCode"].astype(str).str.strip()
    return df.dropna(subset=["VisitDate"])


def build_live_tracker(plan_df, emp_df, gst_df, start, end):
    expected = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    if SKIP_SUNDAYS:
        expected = [d for d in expected if d.weekday() != 6]
    exp_set, n_exp = set(expected), len(expected)

    rows = []
    for _, e in emp_df.iterrows():
        ec = str(e.get("EmployeeCode", "")).strip()
        mine = plan_df[plan_df["EmployeeCode"] == ec] if not plan_df.empty else plan_df
        mine = mine[mine["VisitDate"].isin(exp_set)] if not mine.empty else mine

        per_day = mine["VisitDate"].value_counts() if not mine.empty else pd.Series(dtype=int)
        full    = int((per_day >= MIN_VISITS_PER_DAY).sum())
        partial = int(((per_day > 0) & (per_day < MIN_VISITS_PER_DAY)).sum())
        covered = int(mine["StoreID"].astype(str).nunique()) if not mine.empty else 0
        assigned = int((safe_col(gst_df, "EmployeeCode").astype(str) == ec).sum()) if not gst_df.empty else 0

        rows.append({
            "EmployeeCode":     ec,
            "EmployeeName":     e.get("EmployeeName", ec),
            "Days Complete":    full,
            "Days Partial":     partial,
            "Days Missing":     max(n_exp - full - partial, 0),
            "Total Visits":     int(per_day.sum()),
            "Stores Covered":   covered,
            "Stores Assigned":  assigned,
            "Store Coverage %": round(covered * 100 / assigned, 1) if assigned else 0.0,
            "Compliance %":     round(full * 100 / n_exp, 1) if n_exp else 0.0,
            "Last Plan Date":   mine["VisitDate"].max() if not mine.empty else None,
        })
    return pd.DataFrame(rows), n_exp


def render_live_tracker(start, end):
    emp_df, gst_df = st.session_state.employee_df, st.session_state.gst_df
    plan_df = fetch_plans_range_live(start, end)
    res, n_exp = build_live_tracker(plan_df, emp_df, gst_df, start, end)

    st.caption(f"🕒 Last updated: {datetime.now().strftime('%d %b %Y, %I:%M:%S %p')} "
               f"• {n_exp} required day(s) in range • {MIN_VISITS_PER_DAY}+ visits = day complete")

    if res.empty:
        st.info("No employees found.")
        return

    k = st.columns(5)
    kpis = [
        ("blue",   "👥", "Employees",          len(res)),
        ("green",  "✅", "Fully Compliant",    int((res["Days Complete"] == n_exp).sum())),
        ("amber",  "⚠️", "Partial Days (all)", int(res["Days Partial"].sum())),
        ("purple", "🏪", "Stores Covered",     int(res["Stores Covered"].sum())),
        ("red",    "📋", "Total Visits",       int(res["Total Visits"].sum())),
    ]
    for col, (color, icon, label, val) in zip(k, kpis):
        with col:
            st.markdown(f"""
                <div class='metric-card {color}'>
                    <div class='metric-icon'>{icon}</div>
                    <div class='metric-label'>{label}</div>
                    <div class='metric-value'>{val}</div>
                </div>""", unsafe_allow_html=True)

    f1, f2 = st.columns([3, 2])
    with f1:
        q = st.text_input("🔍 Search employee", key="lt_search", placeholder="Name or code…")
    with f2:
        only_gaps = st.checkbox("Show only employees with gaps", key="lt_gaps")

    view = res.copy()
    if q.strip():
        ql = q.strip().lower()
        view = view[
            view["EmployeeName"].astype(str).str.lower().str.contains(ql, na=False) |
            view["EmployeeCode"].astype(str).str.lower().str.contains(ql, na=False)
        ]
    if only_gaps:
        view = view[view["Days Complete"] < n_exp]
    view = view.sort_values(["Compliance %", "Total Visits"], ascending=[True, True])

    st.dataframe(
        view, use_container_width=True, hide_index=True,
        column_config={
            "Compliance %":     st.column_config.ProgressColumn("Compliance %", min_value=0, max_value=100, format="%.1f%%"),
            "Store Coverage %": st.column_config.ProgressColumn("Store Coverage %", min_value=0, max_value=100, format="%.1f%%"),
        },
    )

    out = io.BytesIO()
    with pd.ExcelWriter(out, engine="openpyxl") as w:
        view.to_excel(w, index=False, sheet_name="Live Tracker")
    out.seek(0)
    st.download_button(
        "📥 Download Tracker (Excel)", data=out.getvalue(),
        file_name=f"Live_Tracker_{start}_{end}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        use_container_width=True, key="lt_dl",
    )

    # Day-wise drill-down
    st.markdown("#### 🔎 Day-wise detail")
    labels = [f"{r.EmployeeName} ({r.EmployeeCode})" for r in res.itertuples()]
    pick = st.selectbox("Employee", labels, key="lt_pick")
    pick_code = res.iloc[labels.index(pick)]["EmployeeCode"]
    mine = plan_df[plan_df["EmployeeCode"] == pick_code] if not plan_df.empty else plan_df
    if mine.empty:
        st.info("No plans in this range.")
    else:
        day = (
            mine.groupby("VisitDate")
            .agg(Visits=("StoreID", "count"),
                 Stores=("Store", lambda s: ", ".join(s.astype(str))))
            .reset_index().sort_values("VisitDate")
        )
        day["Status"] = day["Visits"].apply(
            lambda c: "✅ Complete" if c >= MIN_VISITS_PER_DAY else "⚠️ Incomplete")
        st.dataframe(day, use_container_width=True, hide_index=True)

# ====================== BEAT PLAN PIVOT BUILDER ======================
def build_beat_plan_pivot(fp_df):
    """
    rows = EmployeeCode, EmployeeName, GSTNumber, Store, City, StoreID
    columns = one column per VisitDate (1 if planned that day, else 0)
    plus a 'Grand Total' column.
    """
    pivot_index = [c for c in ["EmployeeCode", "EmployeeName", "GSTNumber", "Store", "City", "StoreID"] if c in fp_df.columns]
    if not pivot_index or "VisitDate" not in fp_df.columns:
        return pd.DataFrame()

    pv = fp_df.copy()
    pv["VisitDate"] = pd.to_datetime(pv["VisitDate"], errors="coerce")
    pv = pv.dropna(subset=["VisitDate"])
    if pv.empty:
        return pd.DataFrame()

    pivot = pv.pivot_table(
        index=pivot_index,
        columns="VisitDate",
        values="VisitDate",
        aggfunc="count",
        fill_value=0,
    )
    pivot = pivot.reindex(sorted(pivot.columns), axis=1)
    pivot.columns = [c.strftime("%Y-%m-%d") for c in pivot.columns]
    pivot["Grand Total"] = pivot.sum(axis=1)
    pivot = pivot.reset_index()
    ordered_front = [c for c in ["EmployeeCode", "EmployeeName", "GSTNumber", "Store", "City", "StoreID"] if c in pivot.columns]
    other_cols = [c for c in pivot.columns if c not in ordered_front]
    pivot = pivot[ordered_front + other_cols]
    return pivot

# ====================== LOGIN PAGE ======================
if not st.session_state.logged_in:
    st.markdown("<h1 class='main-header'>🚀 Beat Plan Pro</h1>", unsafe_allow_html=True)
    st.markdown("<p class='sub-header'>Smart Store Visit Planning System</p>", unsafe_allow_html=True)

    col1, col2, col3 = st.columns([1, 2, 1])
    with col2:
        login_type = st.radio("Login Type", ["👨‍💼 Admin", "👷 Employee"], horizontal=True)

        if login_type == "👨‍💼 Admin":
            st.markdown("### Admin Login")
            user = st.text_input("Username", key="admin_user")
            pwd  = st.text_input("Password", type="password", key="admin_pwd")
            if st.button("🔓 Login as Admin", type="primary", use_container_width=True):
                if not user or not pwd:
                    st.error("❌ Enter both fields.")
                else:
                    df = st.session_state.admin_df.copy()
                    if "Username" not in df.columns or "Password" not in df.columns:
                        st.error("❌ admin_master columns missing.")
                    else:
                        match = (
                            (df["Username"].astype(str).str.strip() == user.strip()) &
                            (df["Password"].astype(str).str.strip() == pwd.strip())
                        )
                        if match.any():
                            st.session_state.logged_in = True
                            st.session_state.role = "admin"
                            st.rerun()
                        else:
                            st.error("❌ Invalid credentials.")
        else:
            st.markdown("### Employee Login")
            emp_in = st.text_input("Employee Code", key="emp_code_login")
            pwd_in = st.text_input("Password", type="password", key="emp_pwd_login")
            if st.button("🔓 Login as Employee", type="primary", use_container_width=True):
                if not emp_in or not pwd_in:
                    st.error("❌ Enter both fields.")
                else:
                    df = st.session_state.employee_df.copy()
                    if "EmployeeCode" not in df.columns or "Password" not in df.columns:
                        st.error("❌ employee_master columns missing.")
                    else:
                        match = df[
                            (df["EmployeeCode"].astype(str).str.strip() == emp_in.strip()) &
                            (df["Password"].astype(str).str.strip()     == pwd_in.strip())
                        ]
                        if not match.empty:
                            st.session_state.logged_in = True
                            st.session_state.role      = "employee"
                            st.session_state.emp_code  = str(match.iloc[0]["EmployeeCode"])
                            st.session_state.emp_name  = match.iloc[0]["EmployeeName"]
                            st.rerun()
                        else:
                            st.error("❌ Invalid credentials.")
    st.stop()

# ====================== LOGOUT ======================
c1, c2, c3 = st.columns([10, 1, 1])
with c3:
    if st.button("🚪 Logout", use_container_width=True):
        for k, v in {"logged_in": False, "role": "", "emp_code": "", "emp_name": "", "selected_cities": []}.items():
            st.session_state[k] = v
        st.session_state.apa_state = None
        st.rerun()

# ====================== ADMIN PANEL ======================
if st.session_state.role == "admin":
    st.markdown("<h1 class='main-header'>🛠️ Admin Dashboard</h1>", unsafe_allow_html=True)
    st.markdown("<p class='sub-header'>Beat Plan Pro — Control Center</p>", unsafe_allow_html=True)

    admin_menu = st.sidebar.radio(
        "Navigation",
        ["📊 Dashboard", "📡 Live Tracker", "📋 Beat Plan Status", "🗓️ Month Compliance", "📧 Monthly Mail Alerts",
         "👥 Manage Employees", "🏪 Manage Stores", "🤖 Auto Plan Generator",
         "📋 View Plans", "🔄 Refresh Data"],
    )

    # ── DASHBOARD ──
    if admin_menu == "📊 Dashboard":
        emp_df  = st.session_state.employee_df
        plan_df = st.session_state.planned_df

        with st.spinner("🔄 Checking today's beat plan status from database…"):
            live_status = fetch_beat_status_live(date.today())

        # Done = at least MIN_VISITS_PER_DAY visits today
        today_emp_codes    = {k for k, v in live_status.items() if v >= MIN_VISITS_PER_DAY}
        total_emp          = len(emp_df)
        done_count         = len(today_emp_codes)
        pending_count      = total_emp - done_count
        today_total_visits = sum(live_status.values())

        cols = st.columns(5)
        cards = [
            ("blue",   "👥", "Total Employees", total_emp,          "Active accounts"),
            ("green",  "🏪", "Total Stores",    len(st.session_state.gst_df), "In database"),
            ("purple", "📋", "Total Plans",     len(plan_df),       "All time"),
            ("green",  "✅", "Done Today",      done_count,         f"{MIN_VISITS_PER_DAY}+ visits submitted"),
            ("red",    "⏳", "Pending Today",   pending_count,      f"Under {MIN_VISITS_PER_DAY} visits"),
        ]
        for col, (color, icon, label, val, sub) in zip(cols, cards):
            with col:
                st.markdown(f"""
                    <div class='metric-card {color}'>
                        <div class='metric-icon'>{icon}</div>
                        <div class='metric-label'>{label}</div>
                        <div class='metric-value'>{val}</div>
                        <div class='metric-sub'>{sub}</div>
                    </div>""", unsafe_allow_html=True)

        st.markdown("---")
        col_done, col_pend = st.columns(2)

        with col_done:
            section_header("✅", f"Done — {date.today().strftime('%d %b %Y')} ({done_count})")
            if not today_emp_codes:
                st.info("No complete submissions yet today.")
            else:
                done_emps = emp_df[emp_df["EmployeeCode"].astype(str).isin(today_emp_codes)] \
                    if "EmployeeCode" in emp_df.columns else pd.DataFrame()
                for _, row in done_emps.iterrows():
                    ec  = str(row.get("EmployeeCode", ""))
                    en  = row.get("EmployeeName", ec)
                    cnt = live_status.get(ec, 0)
                    initials = "".join([w[0] for w in en.split()[:2]]).upper()
                    st.markdown(f"""
                        <div class='emp-card'>
                            <div class='emp-avatar done'>{initials}</div>
                            <div class='emp-info'>
                                <div class='emp-name'>{en}</div>
                                <div class='emp-code'>{ec}</div>
                                <div class='emp-count'>🏪 {cnt} store(s) in database</div>
                            </div>
                            <div class='emp-badge badge-done'>✅ Done</div>
                        </div>""", unsafe_allow_html=True)

        with col_pend:
            section_header("⏳", f"Pending — {date.today().strftime('%d %b %Y')} ({pending_count})")
            if "EmployeeCode" in emp_df.columns:
                pend_emps = emp_df[~emp_df["EmployeeCode"].astype(str).isin(today_emp_codes)]
                if pend_emps.empty:
                    st.success("🎉 All employees have submitted today!")
                else:
                    download_pending_button(pend_emps, "pend_dl_dash", date.today())
                    for _, row in pend_emps.iterrows():
                        ec = str(row.get("EmployeeCode", ""))
                        en = row.get("EmployeeName", ec)
                        initials = "".join([w[0] for w in en.split()[:2]]).upper()
                        msg = status_message(live_status.get(ec, 0))
                        st.markdown(f"""
                            <div class='emp-card'>
                                <div class='emp-avatar pending'>{initials}</div>
                                <div class='emp-info'>
                                    <div class='emp-name'>{en}</div>
                                    <div class='emp-code'>{ec}</div>
                                    <div class='emp-count'>{msg}</div>
                                </div>
                                <div class='emp-badge badge-pending'>⏳ Pending</div>
                            </div>""", unsafe_allow_html=True)

        st.markdown("---")
        section_header("📦", "Pending Stores — Never Planned (Per Employee)")
        st.caption("ℹ️ Stores assigned to an employee that have not been included in ANY beat plan yet (all-time).")
        emp_list = emp_df.copy() if "EmployeeCode" in emp_df.columns else pd.DataFrame()
        if emp_list.empty:
            st.info("No employees found.")
        else:
            summary_rows = []
            all_pending_frames = []
            for _, erow in emp_list.iterrows():
                ec = str(erow.get("EmployeeCode", ""))
                en = erow.get("EmployeeName", ec)
                pend_stores = get_pending_stores_for_employee(ec)
                summary_rows.append({"EmployeeCode": ec, "EmployeeName": en, "PendingStores": len(pend_stores)})
                if not pend_stores.empty:
                    tagged = pend_stores.copy()
                    if "EmployeeCode" not in tagged.columns:
                        tagged.insert(0, "EmployeeCode", ec)
                    else:
                        tagged["EmployeeCode"] = ec
                    if "EmployeeName" not in tagged.columns:
                        tagged.insert(0, "EmployeeName", en)
                    else:
                        tagged["EmployeeName"] = en
                    all_pending_frames.append(tagged)

            summary_df = pd.DataFrame(summary_rows).sort_values("PendingStores", ascending=False)
            total_pending_stores = int(summary_df["PendingStores"].sum())

            c1, c2 = st.columns(2)
            with c1:
                st.markdown(f"""
                    <div class='metric-card amber'>
                        <div class='metric-icon'>📦</div>
                        <div class='metric-label'>Total Never-Planned Stores</div>
                        <div class='metric-value'>{total_pending_stores}</div>
                        <div class='metric-sub'>Across all employees</div>
                    </div>""", unsafe_allow_html=True)
            with c2:
                emps_with_pending = int((summary_df["PendingStores"] > 0).sum())
                st.markdown(f"""
                    <div class='metric-card red'>
                        <div class='metric-icon'>👥</div>
                        <div class='metric-label'>Employees With Pending Stores</div>
                        <div class='metric-value'>{emps_with_pending}</div>
                        <div class='metric-sub'>Out of {len(emp_list)} total</div>
                    </div>""", unsafe_allow_html=True)

            st.markdown("#### 📊 Employee-wise Pending Store Count")
            st.dataframe(summary_df, use_container_width=True, hide_index=True)

            if all_pending_frames:
                combined_pending = pd.concat(all_pending_frames, ignore_index=True)
                download_pending_stores_button(combined_pending, "all_emp_pend_store_dl", "All_Employees_Pending_Stores")
            else:
                st.success("🎉 Every assigned store has been planned at least once by its employee!")

            st.markdown("#### 📋 Store-level Detail (Per Employee)")
            for _, erow in emp_list.iterrows():
                ec = str(erow.get("EmployeeCode", ""))
                en = erow.get("EmployeeName", ec)
                pend_stores = get_pending_stores_for_employee(ec)
                if pend_stores.empty:
                    continue
                with st.expander(f"⏳ {en} ({ec}) — {len(pend_stores)} store(s) never planned"):
                    show_cols = [c for c in ["StoreID", "StoreName", "City", "GSTNumber"] if c in pend_stores.columns]
                    st.dataframe(pend_stores[show_cols] if show_cols else pend_stores,
                                 use_container_width=True, hide_index=True)
                    download_pending_stores_button(pend_stores, f"pend_store_dl_{ec}", f"Pending_Stores_{ec}")

        st.markdown("---")
        section_header("📋", "Recent Plans")
        if not plan_df.empty:
            disp = plan_df.drop(columns=["id"], errors="ignore")
            disp = disp.sort_values("VisitDate", ascending=False).head(10) \
                if "VisitDate" in disp.columns else disp.head(10)
            st.dataframe(disp, use_container_width=True, hide_index=True)
        else:
            st.info("No plans yet.")

    # ── LIVE TRACKER ──
    elif admin_menu == "📡 Live Tracker":
        st.markdown("### 📡 Live Beat Plan Tracker")
        st.caption("ℹ️ Fetched live from the database: days submitted, visits and stores covered per employee.")
        today = date.today()
        c1, c2, c3 = st.columns([3, 2, 2])
        with c1:
            drange = st.date_input("📅 Date range",
                                   value=(today.replace(day=1), today), key="lt_range")
        with c2:
            auto = st.checkbox("🔁 Auto-refresh", value=False, key="lt_auto")
        with c3:
            every = st.selectbox("Every", [30, 60, 120, 300], index=1,
                                 format_func=lambda s: f"{s}s", key="lt_every", disabled=not auto)

        if isinstance(drange, (list, tuple)) and len(drange) == 2:
            s_date, e_date = drange
            if auto and hasattr(st, "fragment"):
                st.fragment(run_every=every)(render_live_tracker)(s_date, e_date)
            else:
                if st.button("🔄 Refresh now", key="lt_refresh"):
                    st.rerun()
                render_live_tracker(s_date, e_date)
        else:
            st.info("Select both a start and an end date.")

    # ── BEAT PLAN STATUS ──
    elif admin_menu == "📋 Beat Plan Status":
        st.markdown("### 📋 Beat Plan Status")
        st.caption(f"ℹ️ Status is fetched live from the database. An employee is 'Done' only with {MIN_VISITS_PER_DAY}+ visits on the date.")

        emp_df   = st.session_state.employee_df
        sel_date = st.date_input("📅 Select Date", value=date.today())

        with st.spinner(f"🔄 Querying database for {sel_date.strftime('%d %b %Y')}…"):
            live_status = fetch_beat_status_live(sel_date)

        date_emp_codes = {k for k, v in live_status.items() if v >= MIN_VISITS_PER_DAY}
        done_n    = len(date_emp_codes)
        pending_n = len(emp_df) - done_n

        c1, c2, c3 = st.columns(3)
        with c1:
            st.markdown(f"""
                <div class='metric-card blue'>
                    <div class='metric-icon'>👥</div>
                    <div class='metric-label'>Total Employees</div>
                    <div class='metric-value'>{len(emp_df)}</div>
                </div>""", unsafe_allow_html=True)
        with c2:
            st.markdown(f"""
                <div class='metric-card green'>
                    <div class='metric-icon'>✅</div>
                    <div class='metric-label'>Submitted</div>
                    <div class='metric-value'>{done_n}</div>
                    <div class='metric-sub'>{MIN_VISITS_PER_DAY}+ visits in DB</div>
                </div>""", unsafe_allow_html=True)
        with c3:
            st.markdown(f"""
                <div class='metric-card red'>
                    <div class='metric-icon'>⏳</div>
                    <div class='metric-label'>Pending</div>
                    <div class='metric-value'>{pending_n}</div>
                    <div class='metric-sub'>Missing or under {MIN_VISITS_PER_DAY}</div>
                </div>""", unsafe_allow_html=True)

        st.markdown("---")

        tab_done, tab_pend = st.tabs([
            f"✅ Done ({done_n})",
            f"⏳ Pending ({pending_n})"
        ])

        with tab_done:
            if not date_emp_codes:
                st.info(f"No complete beat plans found for {sel_date.strftime('%d %b %Y')}.")
            else:
                done_emps = emp_df[emp_df["EmployeeCode"].astype(str).isin(date_emp_codes)] \
                    if "EmployeeCode" in emp_df.columns else pd.DataFrame()
                for _, row in done_emps.iterrows():
                    ec  = str(row.get("EmployeeCode", ""))
                    en  = row.get("EmployeeName", ec)
                    cnt = live_status.get(ec, 0)
                    with st.expander(f"✅  {en}  ({ec})  —  {cnt} store(s) in database"):
                        det_df = fetch_emp_plans_live(ec, sel_date)
                        if not det_df.empty:
                            show_cols = [c for c in ["Store","City","GSTNumber","StoreID","VisitDate"] if c in det_df.columns]
                            st.dataframe(det_df[show_cols] if show_cols else det_df,
                                         use_container_width=True, hide_index=True)
                        else:
                            st.info("No store details found.")

        with tab_pend:
            if "EmployeeCode" not in emp_df.columns:
                st.warning("Employee data not loaded.")
            else:
                pend_emps = emp_df[~emp_df["EmployeeCode"].astype(str).isin(date_emp_codes)]
                if pend_emps.empty:
                    st.success(f"🎉 All employees have submitted for {sel_date.strftime('%d %b %Y')}!")
                else:
                    download_pending_button(pend_emps, "pend_dl_status", sel_date)
                    for _, row in pend_emps.iterrows():
                        ec = str(row.get("EmployeeCode", ""))
                        en = row.get("EmployeeName", ec)
                        initials = "".join([w[0] for w in en.split()[:2]]).upper()
                        msg = status_message(live_status.get(ec, 0))
                        st.markdown(f"""
                            <div class='emp-card'>
                                <div class='emp-avatar pending'>{initials}</div>
                                <div class='emp-info'>
                                    <div class='emp-name'>{en}</div>
                                    <div class='emp-code'>{ec}</div>
                                    <div class='emp-count'>{msg}</div>
                                </div>
                                <div class='emp-badge badge-pending'>⏳ Pending</div>
                            </div>""", unsafe_allow_html=True)

    # ── MONTH COMPLIANCE ──
    elif admin_menu == "🗓️ Month Compliance":
        st.markdown("### 🗓️ Month Compliance")
        st.caption(f"ℹ️ Every day of the month needs at least {MIN_VISITS_PER_DAY} visits"
                   f"{' (Sundays excluded)' if SKIP_SUNDAYS else ''}. Uses data loaded in session — use 🔄 Refresh Data for the latest.")
        c1, c2 = st.columns(2)
        with c1:
            yr = st.number_input("Year", 2024, 2100, date.today().year, key="mc_year")
        with c2:
            mn = st.selectbox("Month", list(range(1, 13)), index=date.today().month - 1,
                              format_func=lambda m: calendar.month_name[m], key="mc_month")

        rows = []
        for _, e in st.session_state.employee_df.iterrows():
            ec = str(e.get("EmployeeCode", ""))
            comp = get_month_compliance(ec, int(yr), int(mn))
            ok, total = month_summary(comp)
            rows.append({
                "EmployeeCode": ec,
                "EmployeeName": e.get("EmployeeName", ec),
                "Required Days": total,
                "Complete Days": ok,
                f"Incomplete (<{MIN_VISITS_PER_DAY})": int(((comp["Visits"] > 0) & (comp["Visits"] < MIN_VISITS_PER_DAY)).sum()),
                "Missing Days": int((comp["Visits"] == 0).sum()),
                "Compliant": "✅" if total and ok == total else "❌",
            })
        if not rows:
            st.info("No employees found.")
        else:
            res_df = pd.DataFrame(rows)
            st.dataframe(res_df, use_container_width=True, hide_index=True)

            output = io.BytesIO()
            with pd.ExcelWriter(output, engine="openpyxl") as writer:
                res_df.to_excel(writer, index=False, sheet_name="Month Compliance")
            output.seek(0)
            st.download_button(
                label="📥 Download Compliance Report (Excel)",
                data=output.getvalue(),
                file_name=f"Month_Compliance_{int(yr)}_{int(mn):02d}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                use_container_width=True,
                key="mc_dl",
            )

            st.markdown("#### 🔎 Day-wise detail")
            emp_choices = [f"{r['EmployeeName']} ({r['EmployeeCode']})" for r in rows]
            pick = st.selectbox("Employee", emp_choices, key="mc_emp_pick")
            pick_code = rows[emp_choices.index(pick)]["EmployeeCode"]
            detail = get_month_compliance(pick_code, int(yr), int(mn))
            only_gaps = st.checkbox("Show only days that need attention", value=True, key="mc_gaps")
            view = detail[detail["Visits"] < MIN_VISITS_PER_DAY] if only_gaps else detail
            if view.empty:
                st.success("✅ All days are complete.")
            else:
                st.dataframe(view, use_container_width=True, hide_index=True)

    # ── MONTHLY MAIL ALERTS ──
    elif admin_menu == "📧 Monthly Mail Alerts":
        st.markdown("### 📧 Next-Month Beat Plan Mail Alerts")
        y, m = next_plan_month()
        st.info(f"On/after the 23rd, employees missing the {calendar.month_name[m]} {y} plan are emailed individually; their mapped TL and BM are copied.")
        alert_df = monthly_plan_alert_rows()
        c1, c2, c3 = st.columns(3)
        c1.metric("Employees needing action", len(alert_df))
        c2.metric("Employee emails available", int(alert_df["EmployeeEmail"].astype(str).str.len().gt(0).sum()) if not alert_df.empty and "EmployeeEmail" in alert_df else 0)
        c3.metric("Send threshold", "23rd")
        if not alert_df.empty:
            show = [c for c in ["EmployeeCode", "EmployeeName", "EmployeeEmail", "TLEmail", "BMEmail", "MissingDays", "IncompleteDates"] if c in alert_df.columns]
            st.dataframe(alert_df[show], use_container_width=True, hide_index=True)
            if date.today().day < 23:
                st.caption("Sending is disabled before the 23rd; the list can still be reviewed.")
            if st.button("📨 Send alerts now", type="primary", disabled=date.today().day < 23, use_container_width=True):
                sent, message = send_monthly_plan_alerts(alert_df)
                (st.success if sent else st.error)(f"{message} {sent} email(s) processed.")
        else:
            st.success("✅ No next-month plan gaps found.")

    # ── MANAGE EMPLOYEES ──
    elif admin_menu == "👥 Manage Employees":
        st.markdown("### 👥 Manage Employees")
        tab1, tab2, tab3, tab4 = st.tabs(["👁️ View", "📤 Upload Master", "➕ Add", "🗑️ Delete"])
        with tab1:
            disp = st.session_state.employee_df.drop(columns=["Password"], errors="ignore")
            if not disp.empty:
                st.dataframe(disp, use_container_width=True, hide_index=True)
            else:
                st.info("No employees found.")
        with tab2:
            st.caption("Upload the latest Denave workbook. The Master sheet headers are read automatically.")
            master_file = st.file_uploader("Employee Master (.xlsx)", type=["xlsx"], key="employee_master_upload")
            if master_file and st.button("🔄 Load latest master", type="primary", key="load_master"):
                try:
                    fresh = prepare_employee_master(master_file)
                    st.session_state.employee_df = fresh
                    st.success(f"Loaded {len(fresh)} employees and refreshed email/TL/BM mappings.")
                    st.rerun()
                except Exception as ex:
                    st.error(f"Master upload failed: {ex}")
        with tab3:
            with st.form("add_emp"):
                c1, c2 = st.columns(2)
                with c1:
                    ecode = st.text_input("Employee Code*")
                    ename = st.text_input("Employee Name*")
                with c2:
                    epwd = st.text_input("Password*", type="password")
                if st.form_submit_button("➕ Add Employee", type="primary"):
                    if not ecode or not ename or not epwd:
                        st.error("All fields required!")
                    elif safe_col(st.session_state.employee_df, "EmployeeCode").astype(str).str.upper().eq(ecode.strip().upper()).any():
                        st.error("❌ Code already exists!")
                    else:
                        new_record = {
                            "EmployeeCode": ecode.strip().upper(),
                            "EmployeeName": ename.strip().title(),
                            "Password": epwd.strip(),
                        }
                        new_id = insert_employee_row(new_record)
                        if new_id is not None:
                            new_record["id"] = new_id
                            st.session_state.employee_df = pd.concat(
                                [st.session_state.employee_df, pd.DataFrame([new_record])],
                                ignore_index=True
                            )
                            st.success("✅ Added!")
                            st.rerun()
        with tab4:
            if st.session_state.employee_df.empty:
                st.info("No employees.")
            else:
                emp_del = st.selectbox("Select", safe_col(st.session_state.employee_df, "EmployeeCode").unique())
                if st.button("🗑️ Delete", type="primary"):
                    if delete_employee_row(emp_del):
                        st.session_state.employee_df = st.session_state.employee_df[
                            safe_col(st.session_state.employee_df, "EmployeeCode") != emp_del
                        ].reset_index(drop=True)
                        st.success(f"✅ {emp_del} deleted!")
                        st.rerun()

    # ── MANAGE STORES ──
    elif admin_menu == "🏪 Manage Stores":
        st.markdown("### 🏪 Manage Stores")
        tab1, tab2, tab3 = st.tabs(["👁️ View", "➕ Add", "🗑️ Delete"])
        with tab1:
            if not st.session_state.gst_df.empty:
                st.dataframe(st.session_state.gst_df, use_container_width=True, hide_index=True)

                store_dl = st.session_state.gst_df.drop(columns=["id"], errors="ignore")
                store_out = io.BytesIO()
                with pd.ExcelWriter(store_out, engine="openpyxl") as writer:
                    store_dl.to_excel(writer, index=False, sheet_name="Store Master")
                store_out.seek(0)
                st.download_button(
                    label="📥 Download Store Master (Excel)",
                    data=store_out.getvalue(),
                    file_name=f"Store_Master_{date.today().strftime('%Y-%m-%d')}.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    use_container_width=True,
                    key="store_master_dl",
                )
            else:
                st.info("No stores found.")
        with tab2:
            with st.form("add_store"):
                c1, c2 = st.columns(2)
                with c1:
                    sname = st.text_input("Store Name*")
                    gstno = st.text_input("GST Number*", max_chars=15)
                with c2:
                    city  = st.text_input("City*")
                    emp_opts = safe_col(st.session_state.employee_df, "EmployeeCode").unique().tolist() or ["—"]
                    emp_sel  = st.selectbox("Assign to Employee*", emp_opts)
                if st.form_submit_button("➕ Add Store", type="primary"):
                    gc = gstno.strip().upper()
                    if not sname or not gc or not city:
                        st.error("All fields required!")
                    elif not is_valid_gstin(gc):
                        st.error("❌ Invalid GST! e.g. 22AAAAA0000A1Z5")
                    elif safe_col(st.session_state.gst_df, "GSTNumber").astype(str).str.upper().eq(gc).any():
                        st.error("❌ GST exists!")
                    else:
                        nid = f"S{len(st.session_state.gst_df)+1:05d}"
                        new_record = {
                            "StoreID": nid,
                            "StoreName": sname.strip().title(),
                            "GSTNumber": gc,
                            "City": city.strip().title(),
                            "EmployeeCode": emp_sel,
                        }
                        new_id = insert_gst_row(new_record)
                        if new_id is not None:
                            new_record["id"] = new_id
                            st.session_state.gst_df = pd.concat(
                                [st.session_state.gst_df, pd.DataFrame([new_record])],
                                ignore_index=True
                            )
                            st.success("✅ Store added!")
                            st.rerun()
        with tab3:
            if st.session_state.gst_df.empty:
                st.info("No stores.")
            else:
                sdel = st.selectbox("Select Store", safe_col(st.session_state.gst_df, "StoreID").unique())
                if st.button("🗑️ Delete Store", type="primary"):
                    if delete_gst_row(sdel):
                        st.session_state.gst_df = st.session_state.gst_df[
                            safe_col(st.session_state.gst_df, "StoreID") != sdel
                        ].reset_index(drop=True)
                        st.success(f"✅ {sdel} deleted!")
                        st.rerun()

    # ── VIEW PLANS ──
    elif admin_menu == "📋 View Plans":
        st.markdown("### 📋 All Visit Plans")
        c1, c2, c3 = st.columns(3)
        with c1: femp  = st.selectbox("Employee", ["All"] + list(safe_col(st.session_state.planned_df, "EmployeeName").dropna().unique()))
        with c2: fcity = st.selectbox("City",     ["All"] + list(safe_col(st.session_state.planned_df, "City").dropna().unique()))
        with c3: drange = st.date_input("Date Range", value=(date.today()-timedelta(days=30), date.today()))

        fp = st.session_state.planned_df.drop(columns=["id"], errors="ignore").copy()
        if femp  != "All" and "EmployeeName" in fp.columns: fp = fp[fp["EmployeeName"] == femp]
        if fcity != "All" and "City"         in fp.columns: fp = fp[fp["City"]          == fcity]
        if isinstance(drange, (list, tuple)) and len(drange) == 2 and "VisitDate" in fp.columns:
            fp = fp[(fp["VisitDate"] >= drange[0]) & (fp["VisitDate"] <= drange[1])]

        st.markdown(f"**{len(fp)} record(s) found**")

        view_tab1, view_tab2 = st.tabs(["📋 List View", "📊 Beat Plan (Pivot)"])

        with view_tab1:
            st.dataframe(fp.sort_values("VisitDate", ascending=False) if "VisitDate" in fp.columns else fp,
                         use_container_width=True, hide_index=True)
            download_beat_plan_button(fp, "admin_dl", "Beat_Plan_Admin")

        with view_tab2:
            st.caption("ℹ️ One row per employee/store, one column per visit date (1 = planned that day). Matches the portal's Beat Plan export format.")
            pivot = build_beat_plan_pivot(fp)
            if pivot.empty:
                st.info("No data to pivot for the current filters.")
            else:
                st.dataframe(pivot, use_container_width=True, hide_index=True)

                output = io.BytesIO()
                with pd.ExcelWriter(output, engine="openpyxl") as writer:
                    pivot.to_excel(writer, index=False, sheet_name="Beat Plan")
                output.seek(0)
                st.download_button(
                    label="📥 Download Beat Plan (Pivot Excel)",
                    data=output.getvalue(),
                    file_name=f"Beat_Plan_Pivot_{date.today().strftime('%Y-%m-%d')}.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    use_container_width=True,
                    key="pivot_dl_admin",
                )

    # ── AUTO PLAN GENERATOR (admin) ──
    elif admin_menu == "🤖 Auto Plan Generator":
        st.markdown("### 🤖 Auto Plan Generator — All Employees")
        st.caption("Generates a plan for every employee's never-planned stores in one go. "
                   "Review the preview, then save.")
        render_auto_planner_all()

    # ── REFRESH ──
    elif admin_menu == "🔄 Refresh Data":
        st.info("Syncs latest data from Supabase.")
        if st.button("🔄 Refresh Now", type="primary", use_container_width=True):
            st.session_state.employee_df = load_from_supabase("employee_master", EMP_COLS)
            st.session_state.gst_df      = load_from_supabase("gst_master",      GST_COLS)
            st.session_state.planned_df  = load_from_supabase("planned_visits",  PLAN_COLS, keep_id=True)
            st.session_state.admin_df    = load_from_supabase("admin_master",    ADMIN_COLS)
            st.success("✅ Refreshed!"); st.rerun()

# ====================== EMPLOYEE PANEL ======================
else:
    emp_code = st.session_state.emp_code
    emp_name = st.session_state.emp_name

    st.markdown(f"<h1 class='main-header'>👤 {emp_name}</h1>", unsafe_allow_html=True)
    st.markdown("<p class='sub-header'>Your Beat Planning Dashboard</p>", unsafe_allow_html=True)

    pending_all = get_pending_stores_for_employee(emp_code)
    render_pending_marquee(pending_all)

    # ---- Month compliance banner ----
    _today = get_plan_window()[0]
    _comp = get_month_compliance(emp_code, _today.year, _today.month)
    _ok, _total = month_summary(_comp)
    if _ok < _total:
        st.warning(f"📅 {calendar.month_name[_today.month]}: {_ok}/{_total} days complete. "
                   f"Each day needs at least {MIN_VISITS_PER_DAY} visits. Open **🗓️ Month Plan** to see what's missing.")
    else:
        st.success(f"🎉 {calendar.month_name[_today.month]} plan is complete for all days!")

    if not pending_all.empty:
        with st.expander(f"📦 Quick Plan a Never-Planned Store ({len(pending_all)} available)", expanded=False):
            store_options = {
                f"{r.get('StoreName','—')} — {r.get('City','—')} ({r.get('StoreID','—')})": r.get("StoreID", "")
                for _, r in pending_all.iterrows()
            }
            colA, colB, colC = st.columns([3, 2, 1])
            with colA:
                sel_label = st.selectbox("Select store", list(store_options.keys()), key="marquee_quick_store")
            with colB:
                marquee_plan_date = st.date_input("📅 Plan for date", key="marquee_plan_date", **plan_date_kwargs())
                _q_sun = SKIP_SUNDAYS and marquee_plan_date.weekday() == 6
                if _q_sun:
                    st.error("🚫 Sunday is a weekly off - choose another date.")
            with colC:
                st.markdown("<br>", unsafe_allow_html=True)
                confirm_clicked = st.button("✅ Plan It", key="marquee_confirm", use_container_width=True,
                                            disabled=_q_sun)

            if confirm_clicked:
                sel_sid = store_options.get(sel_label)
                match_row = pending_all[safe_col(pending_all, "StoreID").astype(str) == str(sel_sid)]
                if match_row.empty:
                    st.error("❌ Store not found. Refresh and try again.")
                else:
                    row = match_row.iloc[0]
                    day_count = len(st.session_state.planned_df[
                        (safe_col(st.session_state.planned_df, "EmployeeCode").astype(str) == str(emp_code)) &
                        (st.session_state.planned_df["VisitDate"] == marquee_plan_date)
                    ]) if "VisitDate" in st.session_state.planned_df.columns else 0

                    if day_count >= MAX_VISITS_PER_DAY:
                        st.error(f"🚫 {marquee_plan_date.strftime('%d %b %Y')} already has {MAX_VISITS_PER_DAY} stores planned. Pick another date.")
                    else:
                        new_record = {
                            "EmployeeCode": emp_code,
                            "EmployeeName": emp_name,
                            "City":         row.get("City", ""),
                            "Store":        row.get("StoreName", ""),
                            "StoreID":      row.get("StoreID", ""),
                            "GSTNumber":    row.get("GSTNumber", ""),
                            "VisitDate":    marquee_plan_date,
                        }
                        new_id = insert_planned_visit(new_record)
                        if new_id is not None:
                            new_record["id"] = new_id
                            new_record["VisitDate"] = marquee_plan_date
                            st.session_state.planned_df = pd.concat(
                                [st.session_state.planned_df, pd.DataFrame([new_record])],
                                ignore_index=True
                            )
                            st.success(f"✅ {row.get('StoreName','')} planned for {marquee_plan_date.strftime('%d %b %Y')}!")
                            st.rerun()

    employee_stores = st.session_state.gst_df[
        safe_col(st.session_state.gst_df, "EmployeeCode").astype(str) == str(emp_code)
    ] if not st.session_state.gst_df.empty else pd.DataFrame(columns=GST_COLS)

    emp_menu = st.sidebar.radio(
        "Navigation",
        ["🎯 New Beat Plan", "🗓️ Month Plan", "📦 Pending Stores", "📅 My Plans",
         "📆 Upcoming Plans", "📊 Analytics", "➕ Request New Store"],
    )

    # ── NEW BEAT PLAN ──
    if emp_menu == "🎯 New Beat Plan":
        if employee_stores.empty:
            st.warning("⚠️ No stores assigned. Contact Admin.")
            st.stop()

        pending_stores_all = get_pending_stores_for_employee(emp_code)

        if PLAN_ONLY_NEXT_MONTH:
            st.info(f"📆 Planning is open only for next month: **{plan_window_text()}**.")

        c1, c2, c3 = st.columns(3)
        with c1:
            visit_date = st.date_input("📅 Date", key="beat_date", **plan_date_kwargs())
        with c2:
            city_opts  = sorted(safe_col(employee_stores, "City").dropna().unique().tolist())
            sel_cities = st.multiselect("🌍 Cities (max 3)", city_opts, max_selections=3, key="city_ms")
        with c3:
            st.markdown("<br>", unsafe_allow_html=True)
            if st.button("🔍 Load Stores", use_container_width=True):
                st.session_state.selected_cities = sel_cities

        if SKIP_SUNDAYS and visit_date.weekday() == 6:
            st.error(f"🚫 {visit_date.strftime('%d %b %Y')} is a Sunday - weekly off. "
                     f"No plan can be made on Sundays. Please select another date.")
            st.stop()

        daily_plans = st.session_state.planned_df[
            (safe_col(st.session_state.planned_df, "EmployeeCode").astype(str) == str(emp_code)) &
            (st.session_state.planned_df["VisitDate"] == visit_date)
        ] if "VisitDate" in st.session_state.planned_df.columns else pd.DataFrame(columns=PLAN_COLS)

        pc   = len(daily_plans)
        pcol = get_progress_color(pc, MAX_VISITS_PER_DAY)

        st.markdown(f"""
            <div class='progress-wrap'>
                <div style='display:flex;justify-content:space-between;'>
                    <span class='progress-label'>Daily Progress — {visit_date.strftime('%d %b %Y')}</span>
                    <span style='font-weight:800;color:{pcol};font-size:18px;'>{pc}/{MAX_VISITS_PER_DAY}</span>
                </div>
                <div class='progress-track'>
                    <div class='progress-fill' style='width:{min(pc*100//MAX_VISITS_PER_DAY,100)}%;background:{pcol};'></div>
                </div>
                <div style='font-size:13px;color:#64748b;'>
                    {f"🚫 Maximum {MAX_VISITS_PER_DAY} stores reached." if pc >= MAX_VISITS_PER_DAY else f"✅ {MAX_VISITS_PER_DAY-pc} more store(s) can be added today."}
                </div>
            </div>""", unsafe_allow_html=True)

        if pc < MIN_VISITS_PER_DAY:
            st.warning(f"⚠️ {visit_date.strftime('%d %b %Y')} has {pc} store(s). "
                       f"Add at least {MIN_VISITS_PER_DAY - pc} more — minimum {MIN_VISITS_PER_DAY} per day is required.")
        else:
            st.success(f"✅ Minimum of {MIN_VISITS_PER_DAY} stores met for {visit_date.strftime('%d %b %Y')}.")

        search_query = st.text_input("🔍 Search stores by name, city or GST…", key="store_search", placeholder="e.g. Sharma Medical, Lucknow, 09AAA…")

        show_cities = st.session_state.selected_cities or safe_col(employee_stores, "City").unique().tolist()
        city_stores = employee_stores[safe_col(employee_stores, "City").isin(show_cities)]
        planned_ids = safe_col(daily_plans, "StoreID").tolist()
        available   = city_stores[~safe_col(city_stores, "StoreID").isin(planned_ids)]

        if search_query.strip():
            q = search_query.strip().lower()
            mask = (
                safe_col(available, "StoreName").str.lower().str.contains(q, na=False) |
                safe_col(available, "City").str.lower().str.contains(q, na=False) |
                safe_col(available, "GSTNumber").str.lower().str.contains(q, na=False)
            )
            available = available[mask]

        if not daily_plans.empty:
            with st.expander(f"✅ Planned stores for {visit_date.strftime('%d %b %Y')} ({pc})"):
                show = [c for c in ["Store","City","GSTNumber"] if c in daily_plans.columns]
                st.dataframe(daily_plans[show], use_container_width=True, hide_index=True)

        if pc < MAX_VISITS_PER_DAY:
            section_header("🏪", f"Available Stores ({len(available)})")
            if available.empty:
                st.info("No stores found. Try a different search or city.")
            else:
                for idx, row in available.iterrows():
                    col1, col2 = st.columns([5, 1])
                    with col1:
                        st.markdown(f"""
                            <div class='store-card'>
                                <div class='store-name'>🏪 {row.get('StoreName','—')}</div>
                                <div class='store-meta'>
                                    <span class='store-chip'>📍 {row.get('City','—')}</span>
                                    <span class='store-chip'>🪪 {row.get('StoreID','—')}</span>
                                    <span class='store-chip'>🧾 {row.get('GSTNumber','—')}</span>
                                </div>
                            </div>""", unsafe_allow_html=True)
                    with col2:
                        st.markdown("<br><br>", unsafe_allow_html=True)
                        if st.button("➕ Add", key=f"add_{idx}_{visit_date}"):
                            new_record = {
                                "EmployeeCode": emp_code,
                                "EmployeeName": emp_name,
                                "City":         row.get("City", ""),
                                "Store":        row.get("StoreName", ""),
                                "StoreID":      row.get("StoreID", ""),
                                "GSTNumber":    row.get("GSTNumber", ""),
                                "VisitDate":    visit_date,
                            }
                            new_id = insert_planned_visit(new_record)
                            if new_id is not None:
                                new_record["id"] = new_id
                                new_record["VisitDate"] = visit_date
                                st.session_state.planned_df = pd.concat(
                                    [st.session_state.planned_df, pd.DataFrame([new_record])],
                                    ignore_index=True
                                )
                                st.success(f"✅ {row.get('StoreName','')} added!")
                                st.rerun()

        st.markdown("---")
        emp_plans = st.session_state.planned_df[
            safe_col(st.session_state.planned_df, "EmployeeCode").astype(str) == str(emp_code)]
        download_beat_plan_button(emp_plans, "emp_dl", f"Beat_Plan_{emp_code}")

    # ── MONTH PLAN ──
    elif emp_menu == "🗓️ Month Plan":
        st.markdown("### 🗓️ Month Plan")
        st.caption(f"ℹ️ Every day needs at least {MIN_VISITS_PER_DAY} visits"
                   f"{' (Sundays excluded)' if SKIP_SUNDAYS else ''}.")
        c1, c2 = st.columns(2)
        with c1:
            yr = st.number_input("Year", 2024, 2100, get_plan_window()[0].year, key="mp_year")
        with c2:
            mn = st.selectbox("Month", list(range(1, 13)), index=get_plan_window()[0].month - 1,
                              format_func=lambda m: calendar.month_name[m], key="mp_month")
        comp = get_month_compliance(emp_code, int(yr), int(mn))
        ok, total = month_summary(comp)
        st.progress(ok / total if total else 0.0, text=f"{ok}/{total} days complete")
        only_gaps = st.checkbox("Show only days that need attention", value=True, key="mp_gaps")
        view = comp[comp["Visits"] < MIN_VISITS_PER_DAY] if only_gaps else comp
        if view.empty:
            st.success("✅ All days are complete.")
        else:
            st.dataframe(view, use_container_width=True, hide_index=True)

    # ── PENDING STORES (never planned) ──
    elif emp_menu == "📦 Pending Stores":
        st.markdown("### 📦 Pending Stores")
        st.caption("ℹ️ Stores assigned to you that have not been included in ANY beat plan yet (all-time).")

        pend_stores = get_pending_stores_for_employee(emp_code)

        c1, c2 = st.columns(2)
        with c1:
            st.markdown(f"""
                <div class='metric-card blue'>
                    <div class='metric-icon'>🏪</div>
                    <div class='metric-label'>Total Assigned Stores</div>
                    <div class='metric-value'>{len(employee_stores)}</div>
                </div>""", unsafe_allow_html=True)
        with c2:
            st.markdown(f"""
                <div class='metric-card red'>
                    <div class='metric-icon'>📦</div>
                    <div class='metric-label'>Never Planned</div>
                    <div class='metric-value'>{len(pend_stores)}</div>
                </div>""", unsafe_allow_html=True)

        st.markdown("---")

        if pend_stores.empty:
            st.success("🎉 You've planned every assigned store at least once!")
        else:
            col_search, col_date = st.columns([3, 2])
            with col_search:
                search_q = st.text_input("🔍 Search pending stores…", key="pend_store_search", placeholder="Store name, city, GST…")
            with col_date:
                plan_for_date = st.date_input("📅 Plan for date", key="pend_store_plan_date", **plan_date_kwargs())

            is_sunday = SKIP_SUNDAYS and plan_for_date.weekday() == 6
            if is_sunday:
                st.error(f"🚫 {plan_for_date.strftime('%d %b %Y')} is a Sunday - weekly off. "
                         f"Select a working day to plan stores.")

            view_df = pend_stores.copy()
            if search_q.strip():
                q = search_q.strip().lower()
                mask = (
                    safe_col(view_df, "StoreName").str.lower().str.contains(q, na=False) |
                    safe_col(view_df, "City").str.lower().str.contains(q, na=False) |
                    safe_col(view_df, "GSTNumber").str.lower().str.contains(q, na=False)
                )
                view_df = view_df[mask]

            existing_on_date = st.session_state.planned_df[
                (safe_col(st.session_state.planned_df, "EmployeeCode").astype(str) == str(emp_code)) &
                (st.session_state.planned_df["VisitDate"] == plan_for_date)
            ] if "VisitDate" in st.session_state.planned_df.columns else pd.DataFrame()
            slots_left = MAX_VISITS_PER_DAY - len(existing_on_date)

            section_header("📦", f"Never-Planned Stores ({len(view_df)})")
            st.caption(f"📅 Adding to **{plan_for_date.strftime('%d %b %Y')}** — {max(slots_left,0)} slot(s) left that day "
                       f"(min {MIN_VISITS_PER_DAY}, max {MAX_VISITS_PER_DAY}/day).")

            for idx, row in view_df.iterrows():
                col1, col2 = st.columns([5, 1])
                with col1:
                    st.markdown(f"""
                        <div class='store-card'>
                            <div class='store-name'>🏪 {row.get('StoreName','—')}</div>
                            <div class='store-meta'>
                                <span class='store-chip'>📍 {row.get('City','—')}</span>
                                <span class='store-chip'>🪪 {row.get('StoreID','—')}</span>
                                <span class='store-chip'>🧾 {row.get('GSTNumber','—')}</span>
                            </div>
                        </div>""", unsafe_allow_html=True)
                with col2:
                    st.markdown("<br><br>", unsafe_allow_html=True)
                    if is_sunday:
                        st.button("🚫 Off", key=f"plan_pending_{idx}", disabled=True)
                    elif slots_left <= 0:
                        st.button("🚫 Full", key=f"plan_pending_{idx}", disabled=True)
                    elif st.button("➕ Plan", key=f"plan_pending_{idx}"):
                        new_record = {
                            "EmployeeCode": emp_code,
                            "EmployeeName": emp_name,
                            "City":         row.get("City", ""),
                            "Store":        row.get("StoreName", ""),
                            "StoreID":      row.get("StoreID", ""),
                            "GSTNumber":    row.get("GSTNumber", ""),
                            "VisitDate":    plan_for_date,
                        }
                        new_id = insert_planned_visit(new_record)
                        if new_id is not None:
                            new_record["id"] = new_id
                            new_record["VisitDate"] = plan_for_date
                            st.session_state.planned_df = pd.concat(
                                [st.session_state.planned_df, pd.DataFrame([new_record])],
                                ignore_index=True
                            )
                            st.success(f"✅ {row.get('StoreName','')} added to {plan_for_date.strftime('%d %b %Y')}!")
                            st.rerun()

            st.markdown("---")
            download_pending_stores_button(pend_stores, "emp_pend_store_dl", f"Pending_Stores_{emp_code}")

    # ── MY PLANS (with delete) ──
    elif emp_menu == "📅 My Plans":
        my = st.session_state.planned_df[
            safe_col(st.session_state.planned_df, "EmployeeCode").astype(str) == str(emp_code)].copy()

        if my.empty:
            st.info("No plans yet.")
        else:
            c1, c2, c3 = st.columns(3)
            with c1: st.metric("Total Plans",  len(my))
            with c2: st.metric("Cities",       safe_col(my, "City").nunique())
            with c3: st.metric("Unique Dates", len(safe_col(my, "VisitDate").unique()))

            st.markdown("---")

            col_f1, col_f2 = st.columns(2)
            with col_f1:
                del_search = st.text_input("🔍 Search my plans…", placeholder="Store name, city…", key="my_plan_search")
            with col_f2:
                date_filter = st.date_input("📅 Filter by date", value=date.today(), key="my_plan_date")
                use_date    = st.checkbox("Apply date filter", key="my_plan_use_date")

            filtered = my.copy()
            if del_search.strip():
                q = del_search.strip().lower()
                mask = (
                    safe_col(filtered, "Store").str.lower().str.contains(q, na=False) |
                    safe_col(filtered, "City").str.lower().str.contains(q, na=False)
                )
                filtered = filtered[mask]
            if use_date and "VisitDate" in filtered.columns:
                filtered = filtered[filtered["VisitDate"] == date_filter]

            section_header("📋", f"My Plans ({len(filtered)})")

            if filtered.empty:
                st.info("No plans match the filter.")
            else:
                for i, (idx, row) in enumerate(filtered.iterrows()):
                    col_info, col_del = st.columns([6, 1])
                    with col_info:
                        vd = row.get("VisitDate", "")
                        vd_str = vd.strftime("%d %b %Y") if hasattr(vd, "strftime") else str(vd)
                        st.markdown(f"""
                            <div class='del-row'>
                                <div style='font-size:24px;'>🏪</div>
                                <div class='del-info'>
                                    <div style='font-weight:700;font-size:15px;'>{row.get('Store','—')}</div>
                                    <div class='del-date'>📍 {row.get('City','—')} &nbsp;|&nbsp; 🧾 {row.get('GSTNumber','—')} &nbsp;|&nbsp; 📅 {vd_str}</div>
                                </div>
                            </div>""", unsafe_allow_html=True)
                    with col_del:
                        st.markdown("<br>", unsafe_allow_html=True)
                        if st.button("🗑️", key=f"del_plan_{idx}_{i}", help="Remove this entry"):
                            vd_del = row.get("VisitDate")
                            day_total = int((my["VisitDate"] == vd_del).sum())
                            if day_total >= MIN_VISITS_PER_DAY and day_total - 1 < MIN_VISITS_PER_DAY:
                                st.error(f"🚫 That day has exactly {MIN_VISITS_PER_DAY} stores. "
                                         f"Add a replacement store first, then delete this one.")
                            else:
                                row_id = row.get("id")
                                if row_id and str(row_id).lower() not in ("", "nan", "none"):
                                    if delete_planned_visit(row_id):
                                        st.session_state.planned_df = st.session_state.planned_df.drop(index=idx).reset_index(drop=True)
                                        st.success("✅ Entry removed.")
                                        st.rerun()
                                else:
                                    st.session_state.planned_df = st.session_state.planned_df.drop(index=idx).reset_index(drop=True)
                                    st.warning("⚠️ Removed from session. DB row may persist — refresh data to sync.")
                                    st.rerun()

            st.markdown("---")
            download_beat_plan_button(my, "my_dl", f"My_Plans_{emp_code}")

    # ── UPCOMING PLANS ──
    elif emp_menu == "📆 Upcoming Plans":
        if "VisitDate" not in st.session_state.planned_df.columns:
            st.info("No upcoming visits.")
        else:
            upcoming = st.session_state.planned_df[
                (safe_col(st.session_state.planned_df, "EmployeeCode").astype(str) == str(emp_code)) &
                (st.session_state.planned_df["VisitDate"] >= date.today())
            ].sort_values("VisitDate")
            if upcoming.empty:
                st.info("No upcoming visits.")
            else:
                for vdate in sorted(upcoming["VisitDate"].unique()):
                    plans = upcoming[upcoming["VisitDate"] == vdate]
                    label = "🟢 Today" if vdate == date.today() else ""
                    warn = f" ⚠️ under {MIN_VISITS_PER_DAY}" if len(plans) < MIN_VISITS_PER_DAY else ""
                    st.markdown(f"""
                        <div style='background:#f0f9ff;border-left:4px solid #1a56db;
                             padding:12px 16px;border-radius:10px;margin-bottom:8px;'>
                            <strong>📅 {vdate.strftime('%A, %d %B %Y')}</strong>
                            &nbsp;<span style='color:#1a56db;font-size:13px;font-weight:600;'>{label}</span>
                            &nbsp;— {len(plans)} store(s){warn}
                        </div>""", unsafe_allow_html=True)
                    for _, p in plans.iterrows():
                        st.markdown(f"&nbsp;&nbsp;&nbsp;&nbsp;• **{p.get('Store','—')}** — {p.get('City','—')}")

    # ── ANALYTICS ──
    elif emp_menu == "📊 Analytics":
        my = st.session_state.planned_df[
            safe_col(st.session_state.planned_df, "EmployeeCode").astype(str) == str(emp_code)]
        if my.empty:
            st.info("No data yet.")
        else:
            c1, c2, c3, c4 = st.columns(4)
            with c1: st.metric("Total Visits", len(my))
            with c2: st.metric("Cities",       safe_col(my, "City").nunique())
            with c3: st.metric("Stores",       safe_col(my, "Store").nunique())
            with c4:
                tm = my[pd.to_datetime(safe_col(my, "VisitDate"), errors="coerce").dt.month == date.today().month] \
                    if "VisitDate" in my.columns else pd.DataFrame()
                st.metric("This Month", len(tm))
            st.markdown("---")
            c1, c2 = st.columns(2)
            with c1:
                st.subheader("Visits by City")
                if "City" in my.columns: st.bar_chart(my.groupby("City").size())
            with c2:
                st.subheader("Visits Over Time")
                if "VisitDate" in my.columns:
                    tmp = my.copy()
                    tmp["Month"] = pd.to_datetime(tmp["VisitDate"], errors="coerce").dt.to_period("M").astype(str)
                    st.line_chart(tmp.groupby("Month").size())

    # ── REQUEST NEW STORE ──
    elif emp_menu == "➕ Request New Store":
        st.subheader("➕ Add New Store")
        with st.form("store_req"):
            c1, c2 = st.columns(2)
            with c1:
                sname = st.text_input("Store Name*")
                city  = st.text_input("City*")
            with c2:
                gst   = st.text_input("GST Number*", max_chars=15)
                _     = st.text_area("Remarks (optional)", height=100)
            if st.form_submit_button("✅ Add Store", type="primary"):
                gc = gst.strip().upper()
                if not sname or not city or not gc:
                    st.error("❌ All fields required!")
                elif not is_valid_gstin(gc):
                    st.error("❌ Invalid GST! e.g. 22AAAAA0000A1Z5")
                elif safe_col(st.session_state.gst_df, "GSTNumber").astype(str).str.upper().eq(gc).any():
                    st.error("❌ GST exists!")
                else:
                    nid = f"S{len(st.session_state.gst_df)+1:05d}"
                    new_record = {
                        "StoreID": nid,
                        "StoreName": sname.strip().title(),
                        "GSTNumber": gc,
                        "City": city.strip().title(),
                        "EmployeeCode": emp_code,
                    }
                    new_id = insert_gst_row(new_record)
                    if new_id is not None:
                        new_record["id"] = new_id
                        st.session_state.gst_df = pd.concat(
                            [st.session_state.gst_df, pd.DataFrame([new_record])],
                            ignore_index=True
                        )
                        st.success(f"✅ '{sname.title()}' added!")
                        st.rerun()

# ====================== FOOTER ======================
st.markdown("---")
st.caption("Beat Plan Pro © 2026 | 🚀 Created By Bipin Pandey")
