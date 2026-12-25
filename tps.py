import streamlit as st
import pandas as pd
from datetime import datetime
from io import BytesIO
import os
import re
import time
import requests
from dotenv import load_dotenv
from supabase import create_client, Client

# Load environment variables (used for local development only)
load_dotenv()


def get_secret(name: str, default=None):
    """Read a credential from Streamlit Secrets first, then from environment
    variables / .env. Never hardcode keys in this file."""
    try:
        if name in st.secrets:
            return st.secrets[name]
    except Exception:
        pass  # No secrets.toml present (e.g. local run) - fall back to env
    return os.getenv(name, default)


# ── Supabase credentials ──
# Streamlit Cloud: Settings -> Secrets
# Local: .env file (keep .env in .gitignore!)
SUPABASE_URL = "https://bfxviifbzulbxdfybtro.supabase.co"
SUPABASE_KEY = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6ImJmeHZpaWZienVsYnhkZnlidHJvIiwicm9sZSI6ImFub24iLCJpYXQiOjE3ODUwMzY2NDksImV4cCI6MjEwMDYxMjY0OX0.aTQJjN4D7WGo8URaoqu3axoloYW6xY46HdmRXx0xDfs"

# ── UltraMsg WhatsApp API credentials ──
ULTRAMSG_INSTANCE_ID = get_secret("ULTRAMSG_INSTANCE_ID")
ULTRAMSG_TOKEN = get_secret("ULTRAMSG_TOKEN")

if not SUPABASE_URL or not SUPABASE_KEY:
    st.error("❌ Supabase credentials not found! Please set SUPABASE_URL and SUPABASE_KEY in Streamlit Secrets (or a local .env file)")
    st.stop()

try:
    supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)
except Exception as e:
    st.error(f"❌ Failed to connect to Supabase: {str(e)}")
    st.stop()


def send_whatsapp_notification(to_number: str, message: str) -> dict:
    """
    Send a WhatsApp text message via UltraMsg API.
    to_number: Full number with country code, no + or spaces (e.g., 919876543210)
    """
    if not ULTRAMSG_INSTANCE_ID or not ULTRAMSG_TOKEN:
        st.warning("⚠️ UltraMsg credentials not configured. WhatsApp notification skipped.")
        return {"sent": False, "error": "Missing credentials"}

    to_number = str(to_number).strip().replace("+", "").replace(" ", "").replace("-", "")

    url = f"https://api.ultramsg.com/{ULTRAMSG_INSTANCE_ID}/messages/chat"
    payload = {
        "token": ULTRAMSG_TOKEN,
        "to": to_number,
        "body": message,
        "priority": 10,
    }

    try:
        resp = requests.post(url, data=payload, timeout=15)
        resp.raise_for_status()
        return resp.json()
    except Exception as e:
        st.warning(f"⚠️ WhatsApp send failed: {e}")
        return {"sent": False, "error": str(e)}


def get_admin_whatsapp_numbers():
    """
    Numbers that should be notified about new requests (the Admin).
    Sources (all optional, merged):
      - Secret / env var ADMIN_WHATSAPP_NUMBER (comma-separated for several)
      - 'whatsapp_number' column in admin_users, if that column exists
    Numbers: country code + number, no + or spaces (e.g. 919876543210)
    """
    numbers = []

    extra = get_secret("ADMIN_WHATSAPP_NUMBER")
    if extra:
        numbers.extend([n.strip() for n in str(extra).split(",") if n.strip()])

    try:
        res = supabase.table("admin_users").select("whatsapp_number").execute()
        for r in (res.data or []):
            n = r.get("whatsapp_number")
            if n and str(n).strip():
                numbers.append(str(n).strip())
    except Exception:
        pass  # column may not exist - that's fine

    return list(dict.fromkeys(numbers))  # de-duplicate, keep order


# Page configuration
st.set_page_config(
    page_title="TPS Management System",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Columns shown in Excel-style tables, in the same order as TPS_New.xlsx
COUNTER_DISPLAY_COLS = {
    "region": "Region",
    "sales_force_category": "Sales Force Category",
    "emp_id": "Employee ID",
    "emp_name": "Name",
    "contact_number": "Contact Number",
    "email": "FOS Email ID",
    "field_operations_manager": "Field Operations Manager",
    "reporting_manager": "Reporting Manager",
    "regional_manager": "Regional Manager",
    "partner_name": "CAR Counter Name",
    "gst_number": "CAR GST Number",
    "city": "City",
    "state": "State",
}

# Initialize session state
if 'logged_in' not in st.session_state:
    st.session_state.logged_in = False
    st.session_state.user_type = None
    st.session_state.user_id = None
    st.session_state.user_name = None


# ---------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------

def validate_gst_format(gst_number):
    """
    Validate GST format.
    GST is 15 characters: 2 digits (state code) + 10 chars (PAN) + 1 char (entity) + Z + 1 checksum
    Valid GST format example: 27AAFCA1234G2Z0

    Returns: (is_valid: bool, message: str)
    """
    if not gst_number:
        return False, "GST Number is required"

    gst_number = gst_number.strip().upper()

    if len(gst_number) != 15:
        return False, f"❌ GST Number must be exactly 15 characters (currently {len(gst_number)})"

    if not gst_number.isalnum():
        return False, "❌ GST Number must contain only letters and numbers (no spaces or special characters)"

    pattern = r'^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}Z[0-9A-Z]{1}$'

    if re.match(pattern, gst_number):
        return True, "✅ Valid GST format"

    return False, "❌ Invalid GST format. Expected 15 alphanumeric characters (e.g., 27AAFCA1234G2Z0)"


def gst_already_exists(gst_number, exclude_request_id=None):
    """
    Check whether a GST number is already registered as a counter, or already
    has a Pending request. Comparison is case-insensitive.

    exclude_request_id: ignore this request when checking pending requests
    (used when approving that very request).

    Returns: (exists: bool, message: str)
    """
    gst = gst_number.strip().upper()

    # 1) Already a counter in the partners table?
    partner_res = (
        supabase.table("partners")
        .select("partner_id")
        .ilike("gst_number", gst)
        .limit(1)
        .execute()
    )
    if partner_res.data:
        return True, f"❌ GST {gst} is already registered as a counter. Duplicate GST numbers cannot be submitted."

    # 2) Already waiting for Admin approval?
    pending_query = (
        supabase.table("partner_requests")
        .select("request_id")
        .ilike("new_gst_number", gst)
        .eq("status", "Pending")
    )
    if exclude_request_id is not None:
        pending_query = pending_query.neq("request_id", exclude_request_id)
    pending_res = pending_query.limit(1).execute()
    if pending_res.data:
        return True, f"❌ A request with GST {gst} is already pending approval."

    return False, ""


def fetch_all_rows(table_name, select="*", eq_filters=None):
    """Fetch every row from a Supabase table, paging past the default
    1000-row response limit."""
    rows = []
    page_size = 1000
    start = 0
    while True:
        query = supabase.table(table_name).select(select)
        if eq_filters:
            for col, val in eq_filters.items():
                query = query.eq(col, val)
        result = query.range(start, start + page_size - 1).execute()
        chunk = result.data or []
        rows.extend(chunk)
        if len(chunk) < page_size:
            break
        start += page_size
    return rows


def get_tl_region(tl_id):
    """
    Look up the TL's region, tolerant of column-name casing
    (region / Region / REGION).

    Recommended long-term fix (run once in the Supabase SQL editor):
        ALTER TABLE tl_users RENAME COLUMN "Region" TO region;
    """
    for col in ("region", "Region", "REGION"):
        try:
            result = supabase.table("tl_users").select(col).eq("tl_id", tl_id).execute()
            if result.data and len(result.data) > 0:
                return result.data[0].get(col)
            return None
        except Exception as e:
            msg = str(e)
            if "does not exist" in msg or "42703" in msg:
                continue
            raise
    return None


@st.cache_data(ttl=120)
def get_all_employees_df():
    data = fetch_all_rows("employees")
    return pd.DataFrame(data)


@st.cache_data(ttl=120)
def get_all_partners_df():
    data = fetch_all_rows("partners")
    return pd.DataFrame(data)


def format_display(df, col_map=COUNTER_DISPLAY_COLS):
    cols = [c for c in col_map if c in df.columns]
    out = df[cols].rename(columns=col_map)
    return out


def clean_text(value, upper=False):
    if value is None or pd.isna(value):
        return ""
    value = re.sub(r"\s+", " ", str(value)).strip()
    return value.upper() if upper else value


def show_kpi_row(employees_df, partners_df, requests_df):
    pending = int((requests_df["status"] == "Pending").sum()) if not requests_df.empty and "status" in requests_df else 0
    approved = int((requests_df["status"] == "Approved").sum()) if not requests_df.empty and "status" in requests_df else 0
    unique_gsts = partners_df["gst_number"].astype(str).str.upper().nunique() if not partners_df.empty and "gst_number" in partners_df else 0
    metrics = [("Employees", len(employees_df), "👥"), ("Active counters", len(partners_df), "🏬"),
               ("Unique GSTs", unique_gsts, "🧾"), ("Pending requests", pending, "⏳"), ("Approved requests", approved, "✅")]
    for col, (label, value, icon) in zip(st.columns(5), metrics):
        col.metric(f"{icon} {label}", f"{value:,}")


def show_analysis(employees_df, partners_df, requests_df):
    st.subheader("📈 Quick Analysis")
    if employees_df.empty and partners_df.empty:
        st.info("There is no data available for analysis yet.")
        return
    left, right = st.columns(2)
    with left:
        if not employees_df.empty and "region" in employees_df:
            region_counts = employees_df["region"].fillna("Unassigned").value_counts().rename_axis("Region").reset_index(name="Employees")
            st.caption("Employees by region")
            st.dataframe(region_counts, use_container_width=True, hide_index=True)
    with right:
        assigned = partners_df["emp_id"].nunique() if not partners_df.empty and "emp_id" in partners_df else 0
        average = len(partners_df) / assigned if assigned else 0
        st.caption("Counter allocation")
        st.write(f"Average counters per assigned employee: **{average:.1f}**")
        st.write(f"Employees with no counter: **{max(len(employees_df) - assigned, 0)}**")
    if not requests_df.empty and "status" in requests_df:
        status_counts = requests_df["status"].fillna("Unknown").value_counts().rename_axis("Status").reset_index(name="Requests")
        st.caption("Request status")
        st.dataframe(status_counts, use_container_width=True, hide_index=True)


def to_excel_bytes(sheets: dict):
    """Build an in-memory .xlsx file from {sheet_name: DataFrame}."""
    buffer = BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        for sheet_name, df in sheets.items():
            safe_name = sheet_name[:31]  # Excel sheet name limit
            df.to_excel(writer, sheet_name=safe_name, index=False)
    return buffer.getvalue()


def to_excel_bytes_formatted(sheets: dict, title_row=True):
    """Build a formatted .xlsx file with colors and auto-sized columns."""
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

    buffer = BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        for sheet_name, df in sheets.items():
            safe_name = sheet_name[:31]
            df.to_excel(writer, sheet_name=safe_name, index=False)

            worksheet = writer.sheets[safe_name]

            header_fill = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
            header_font = Font(bold=True, color="FFFFFF", size=11)
            header_alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

            for cell in worksheet[1]:
                cell.fill = header_fill
                cell.font = header_font
                cell.alignment = header_alignment

            # Auto-size columns
            for column in worksheet.columns:
                max_length = 0
                column_letter = column[0].column_letter
                for cell in column:
                    try:
                        if cell.value:
                            max_length = max(max_length, len(str(cell.value)))
                    except Exception:
                        pass
                adjusted_width = min(max_length + 2, 50)
                worksheet.column_dimensions[column_letter].width = adjusted_width

            # Borders
            thin_border = Border(
                left=Side(style='thin'),
                right=Side(style='thin'),
                top=Side(style='thin'),
                bottom=Side(style='thin')
            )
            for row in worksheet.iter_rows(min_row=1, max_row=worksheet.max_row,
                                           min_col=1, max_col=worksheet.max_column):
                for cell in row:
                    cell.border = thin_border
                    if cell.row > 1:
                        cell.alignment = Alignment(horizontal="left", vertical="center")

    return buffer.getvalue()


def build_tps_template():
    """Build a blank TPS upload template. Column names match exactly what
    the admin upload code reads, so the file can be re-uploaded as is."""
    emp_cols = [
        "emp_id", "emp_name", "region", "sales_force_category",
        "contact_number", "email", "field_operations_manager",
        "reporting_manager", "regional_manager",
    ]
    counter_cols = ["partner_name", "gst_number", "city", "state", "emp_id"]

    # One sample row each so users see the expected format (delete before upload)
    emp_df = pd.DataFrame([{
        "emp_id": "E1001",
        "emp_name": "Rahul Sharma",
        "region": "North",
        "sales_force_category": "FOS",
        "contact_number": "9876543210",
        "email": "rahul.sharma@example.com",
        "field_operations_manager": "Amit Verma",
        "reporting_manager": "Suresh Gupta",
        "regional_manager": "Neha Singh",
    }], columns=emp_cols)

    counter_df = pd.DataFrame([{
        "partner_name": "Sample Car Counter",
        "gst_number": "27AAFCA1234G2Z0",
        "city": "Jaipur",
        "state": "Rajasthan",
        "emp_id": "E1001",
    }], columns=counter_cols)

    instructions_df = pd.DataFrame({
        "Instructions": [
            "1. Fill the 'Employees' sheet: one row per employee. emp_id and emp_name are mandatory.",
            "2. Fill the 'Counters' sheet: one row per counter. partner_name, gst_number and emp_id are mandatory.",
            "3. emp_id in 'Counters' must match an emp_id in 'Employees'.",
            "4. GST must be 15 characters, e.g. 27AAFCA1234G2Z0. Invalid or duplicate GST rows are skipped.",
            "5. Do NOT rename or reorder column headers.",
            "6. Delete the sample rows before uploading.",
            "7. Upload this file in Admin Dashboard > Upload TPS Excel File and pick the matching sheets.",
        ]
    })

    return to_excel_bytes_formatted({
        "Instructions": instructions_df,
        "Employees": emp_df,
        "Counters": counter_df,
    })


def employee_wise_download_section(emp_df, partners_df, key_prefix):
    """Download the partners/counters list employee-wise: one employee,
    several employees, or all. Optionally one Excel sheet per employee."""
    st.subheader("⬇️ Download Partners List by Employee")

    if emp_df.empty or partners_df.empty:
        st.info("No counters available to download.")
        return

    emp_cols = [c for c in ["emp_id", "region", "sales_force_category", "emp_name",
                            "contact_number", "email", "field_operations_manager",
                            "reporting_manager", "regional_manager"] if c in emp_df.columns]
    merged = partners_df.merge(emp_df[emp_cols], on="emp_id", how="inner")

    if merged.empty:
        st.info("No counters available to download.")
        return

    counts = merged.groupby("emp_id").size().to_dict()
    names = dict(zip(emp_df["emp_id"], emp_df["emp_name"].fillna("")))
    label_to_id = {
        f"{eid} - {names.get(eid, '')} ({n} counters)": eid
        for eid, n in sorted(counts.items())
    }

    select_all = st.checkbox("Select all employees", key=f"{key_prefix}_dl_all")
    chosen = st.multiselect(
        "Select employee(s)",
        options=list(label_to_id.keys()),
        default=list(label_to_id.keys()) if select_all else [],
        key=f"{key_prefix}_dl_pick_{select_all}",
    )

    if not chosen:
        st.caption("Pick one or more employees to enable the download.")
        return

    chosen_ids = [label_to_id[c] for c in chosen]
    selected = merged[merged["emp_id"].isin(chosen_ids)]
    display_df = format_display(selected)

    split_sheets = False
    if len(chosen_ids) > 1:
        split_sheets = st.checkbox(
            "Separate Excel sheet for each employee",
            value=True,
            key=f"{key_prefix}_dl_split",
        )

    if split_sheets:
        sheets = {"All Selected": display_df}
        for eid in chosen_ids:
            sheet_name = re.sub(r'[\[\]:*?/\\]', '', str(eid))[:31] or "Sheet"
            sheets[sheet_name] = format_display(selected[selected["emp_id"] == eid])
    else:
        sheets = {"Counters": display_df}

    stamp = datetime.now().strftime('%Y%m%d')
    if len(chosen_ids) == 1:
        base_name = f"Partners_{chosen_ids[0]}_{stamp}"
    else:
        base_name = f"Partners_{len(chosen_ids)}_employees_{stamp}"

    st.caption(f"{len(chosen_ids)} employee(s) • {len(display_df)} counter(s)")

    d1, d2 = st.columns(2)
    with d1:
        st.download_button(
            "📊 Download Excel",
            to_excel_bytes_formatted(sheets),
            file_name=f"{base_name}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True,
            key=f"{key_prefix}_dl_emp_xlsx",
        )
    with d2:
        st.download_button(
            "📄 Download CSV",
            display_df.to_csv(index=False).encode("utf-8"),
            file_name=f"{base_name}.csv",
            mime="text/csv",
            use_container_width=True,
            key=f"{key_prefix}_dl_emp_csv",
        )


# ---------------------------------------------------------------
# Login
# ---------------------------------------------------------------

def login():
    st.title("🔐 TPS Management System - Login")

    col1, col2, col3 = st.columns([1, 1, 1])

    with col1:
        st.subheader("Employee Login")
        emp_id = st.text_input("Employee ID", key="emp_id")
        emp_password = st.text_input("Password", type="password", key="emp_password")

        if st.button("Login as Employee", key="emp_login_btn", use_container_width=True):
            try:
                auth_result = supabase.table("employee_users").select("emp_id").eq("emp_id", emp_id).eq("emp_password", emp_password).execute()

                if auth_result.data and len(auth_result.data) > 0:
                    emp_result = supabase.table("employees").select("emp_name").eq("emp_id", emp_id).execute()

                    if emp_result.data and len(emp_result.data) > 0:
                        st.session_state.logged_in = True
                        st.session_state.user_type = 'employee'
                        st.session_state.user_id = emp_id
                        st.session_state.user_name = emp_result.data[0]['emp_name']
                        st.success(f"Welcome, {emp_result.data[0]['emp_name']}!")
                        st.rerun()
                    else:
                        st.error("Employee profile not found")
                else:
                    st.error("Invalid Employee ID or Password")
            except Exception as e:
                st.error(f"Login error: {str(e)}")

    with col2:
        st.subheader("Team Lead Login")
        tl_id = st.text_input("TL ID", key="tl_id")
        tl_password = st.text_input("Password", type="password", key="tl_password")

        if st.button("Login as TL", key="tl_login_btn", use_container_width=True):
            try:
                result = supabase.table("tl_users").select("tl_name").eq("tl_id", tl_id).eq("tl_password", tl_password).execute()

                if result.data and len(result.data) > 0:
                    st.session_state.logged_in = True
                    st.session_state.user_type = 'tl'
                    st.session_state.user_id = tl_id
                    st.session_state.user_name = result.data[0]['tl_name']
                    st.success(f"Welcome, {result.data[0]['tl_name']}!")
                    st.rerun()
                else:
                    st.error("Invalid TL ID or Password")
            except Exception as e:
                st.error(f"Login error: {str(e)}")

    with col3:
        st.subheader("Admin Login")
        admin_id = st.text_input("Admin ID", key="admin_id")
        admin_password = st.text_input("Password", type="password", key="admin_password")

        if st.button("Login as Admin", key="admin_login_btn", use_container_width=True):
            try:
                result = supabase.table("admin_users").select("admin_name").eq("admin_id", admin_id).eq("admin_password", admin_password).execute()

                if result.data and len(result.data) > 0:
                    st.session_state.logged_in = True
                    st.session_state.user_type = 'admin'
                    st.session_state.user_id = admin_id
                    st.session_state.user_name = result.data[0]['admin_name']
                    st.success(f"Welcome, {result.data[0]['admin_name']}!")
                    st.rerun()
                else:
                    st.error("Invalid Admin ID or Password")
            except Exception as e:
                st.error(f"Login error: {str(e)}")


# ---------------------------------------------------------------
# Employee Dashboard
# ---------------------------------------------------------------

def employee_dashboard():
    st.title(f"👤 Welcome, {st.session_state.user_name}!")

    try:
        emp_result = supabase.table("employees").select("*").eq("emp_id", st.session_state.user_id).execute()

        if not (emp_result.data and len(emp_result.data) > 0):
            st.warning("No profile data found for this employee ID.")
            return

        emp_data = emp_result.data[0]

        # ---- Profile card ----
        col1, col2, col3 = st.columns(3)
        with col1:
            st.metric("Employee ID", emp_data.get("emp_id", "-"))
        with col2:
            st.metric("Region", emp_data.get("region") or "-")
        with col3:
            st.metric("Category", emp_data.get("sales_force_category") or "-")

        col1, col2, col3 = st.columns(3)
        with col1:
            st.write(f"**Contact Number:** {emp_data.get('contact_number') or '-'}")
            st.write(f"**Email:** {emp_data.get('email') or '-'}")
        with col2:
            st.write(f"**Field Operations Manager:** {emp_data.get('field_operations_manager') or '-'}")
            st.write(f"**Reporting Manager:** {emp_data.get('reporting_manager') or '-'}")
        with col3:
            st.write(f"**Regional Manager:** {emp_data.get('regional_manager') or '-'}")

        st.divider()

        # ---- Counters assigned to this employee ----
        st.subheader("📋 My CAR Counters")
        partners_data = fetch_all_rows("partners", eq_filters={"emp_id": st.session_state.user_id})

        if partners_data:
            full_partner_df = pd.DataFrame(partners_data)
            display_cols = [c for c in ["partner_name", "gst_number", "city", "state", "status", "created_date"] if c in full_partner_df.columns]
            rename = {
                "partner_name": "CAR Counter Name",
                "gst_number": "CAR GST Number",
                "city": "City",
                "state": "State",
                "status": "Status",
                "created_date": "Created Date",
            }

            search = st.text_input("🔎 Search my counters (name, GST, city, state)", key="my_counter_search")

            partner_df = full_partner_df
            if search:
                mask = partner_df.apply(
                    lambda r: search.lower() in " ".join(str(v).lower() for v in r.values), axis=1
                )
                partner_df = partner_df[mask]

            counters_display_df = partner_df[display_cols].rename(columns=rename)

            profile_df = pd.DataFrame([{
                "Employee ID": emp_data.get("emp_id"),
                "Name": emp_data.get("emp_name"),
                "Region": emp_data.get("region"),
                "Category": emp_data.get("sales_force_category"),
                "Contact Number": emp_data.get("contact_number"),
                "Email": emp_data.get("email"),
                "Field Operations Manager": emp_data.get("field_operations_manager"),
                "Reporting Manager": emp_data.get("reporting_manager"),
                "Regional Manager": emp_data.get("regional_manager"),
            }])

            # Download buttons - export exactly what the table below shows
            cap_col, xl_col, csv_col = st.columns([2, 1, 1])
            with cap_col:
                st.caption(f"{len(counters_display_df)} counter(s)")
            with xl_col:
                st.download_button(
                    "📊 Download Excel",
                    to_excel_bytes_formatted({
                        "My Profile": profile_df,
                        "My Counters": counters_display_df,
                    }),
                    file_name=f"TPS_{st.session_state.user_id}_{datetime.now().strftime('%Y%m%d')}.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    use_container_width=True,
                    key="emp_dl_xlsx",
                )
            with csv_col:
                st.download_button(
                    "📄 Download CSV",
                    counters_display_df.to_csv(index=False).encode("utf-8"),
                    file_name=f"My_Counters_{st.session_state.user_id}_{datetime.now().strftime('%Y%m%d')}.csv",
                    mime="text/csv",
                    use_container_width=True,
                    key="emp_dl_csv",
                )

            st.dataframe(counters_display_df, use_container_width=True, hide_index=True)
        else:
            st.info("No counters assigned yet.")

        st.divider()

        # ---- Request new partner/counter ----
        st.subheader("➕ Request New Counter/Partner")

        st.info("📋 **GST Format:** 15 alphanumeric characters (e.g., 27AAFCA1234G2Z0). A GST number that already exists in the system cannot be submitted again.")

        with st.form("new_partner_request"):
            col1, col2 = st.columns(2)

            with col1:
                new_partner_name = st.text_input("New Partner Name")
                new_gst = st.text_input("New GST Number", placeholder="e.g., 27AAFCA1234G2Z0")
                new_city = st.text_input("City")

            with col2:
                new_state = st.text_input("State")
                reason = st.text_area("Reason for New Counter", height=80)

            submitted_new = st.form_submit_button("Submit Request", use_container_width=True)

            if submitted_new:
                if not (new_partner_name and new_gst and reason):
                    st.error("Please fill all required fields (name, GST, reason)")
                else:
                    gst_valid, gst_message = validate_gst_format(new_gst)

                    if not gst_valid:
                        st.error(gst_message)
                    else:
                        # ── Duplicate GST check ──
                        try:
                            is_duplicate, dup_message = gst_already_exists(new_gst)
                        except Exception as e:
                            # Fail safe: if we can't verify, don't submit
                            is_duplicate = True
                            dup_message = f"Could not verify GST uniqueness: {str(e)}"

                        if is_duplicate:
                            st.error(dup_message)
                        else:
                            try:
                                request_data = {
                                    'emp_id': st.session_state.user_id,
                                    'emp_name': emp_data['emp_name'],
                                    'new_partner_name': new_partner_name,
                                    'new_gst_number': new_gst.strip().upper(),
                                    'new_city': new_city,
                                    'new_state': new_state,
                                    'reason': reason,
                                    'requested_date': datetime.now().isoformat(),
                                    'status': 'Pending'
                                }
                                supabase.table("partner_requests").insert(request_data).execute()

                                # ── 🔔 WhatsApp Notify Admin ──
                                admin_numbers = get_admin_whatsapp_numbers()
                                if admin_numbers:
                                    msg = (
                                        f"📢 *New Partner Request*\n\n"
                                        f"👤 Employee: *{emp_data['emp_name']}* ({st.session_state.user_id})\n"
                                        f"🏢 Region: *{emp_data.get('region') or '-'}*\n\n"
                                        f"🆕 Partner: *{new_partner_name}*\n"
                                        f"📋 GST: `{new_gst.strip().upper()}`\n"
                                        f"📍 City/State: {new_city or '-'} / {new_state or '-'}\n"
                                        f"📝 Reason: {reason}\n\n"
                                        f"⏳ Status: *Pending Approval*\n"
                                        f"🔗 Please review in the Admin Dashboard."
                                    )
                                    for _num in admin_numbers:
                                        send_whatsapp_notification(_num, msg)

                                st.success("✅ Request submitted successfully! Waiting for Admin approval.")
                                get_all_partners_df.clear()
                            except Exception as e:
                                st.error(f"Error submitting request: {str(e)}")

        st.divider()

        # ---- Request history ----
        st.subheader("📜 Your Request History")
        requests_result = supabase.table("partner_requests").select("*").eq("emp_id", st.session_state.user_id).order("requested_date", desc=True).execute()

        if requests_result.data and len(requests_result.data) > 0:
            request_df = pd.DataFrame(requests_result.data)
            cols = [c for c in ["request_id", "new_partner_name", "new_gst_number", "new_city", "new_state", "requested_date", "status", "tl_comments"] if c in request_df.columns]
            st.dataframe(request_df[cols].rename(columns={"tl_comments": "admin_comments"}), use_container_width=True, hide_index=True)
        else:
            st.info("No requests yet")

        st.divider()

        # ---- Request Counter Removal ----
        st.subheader("🗑️ Request Counter Removal")

        if partners_data:
            with st.form("remove_counter_request"):
                col1, col2 = st.columns(2)

                with col1:
                    counter_options = {f"{p['partner_name']} ({p['gst_number']})": p['partner_id']
                                       for p in partners_data}
                    selected_counter = st.selectbox(
                        "Select Counter to Remove",
                        options=list(counter_options.keys()),
                        key="remove_counter_select"
                    )

                with col2:
                    removal_reason = st.text_area(
                        "Reason for Removal",
                        placeholder="e.g., Counter closed, Merger, Business restructuring",
                        height=100,
                        key="removal_reason"
                    )

                if st.form_submit_button("Submit Removal Request", use_container_width=True, type="secondary"):
                    if selected_counter and removal_reason:
                        try:
                            selected_partner_id = counter_options[selected_counter]
                            selected_partner = next(p for p in partners_data if p['partner_id'] == selected_partner_id)

                            removal_request_data = {
                                'emp_id': st.session_state.user_id,
                                'emp_name': emp_data['emp_name'],
                                'partner_id': selected_partner_id,
                                'partner_name': selected_partner['partner_name'],
                                'gst_number': selected_partner['gst_number'],
                                'removal_reason': removal_reason,
                                'requested_date': datetime.now().isoformat(),
                                'status': 'Pending'
                            }
                            supabase.table("counter_removal_requests").insert(removal_request_data).execute()

                            # ── 🔔 WhatsApp Notify Admin ──
                            admin_numbers = get_admin_whatsapp_numbers()
                            if admin_numbers:
                                msg = (
                                    f"🗑️ *Counter Removal Request*\n\n"
                                    f"👤 Employee: *{emp_data['emp_name']}* ({st.session_state.user_id})\n"
                                    f"🏢 Region: *{emp_data.get('region') or '-'}*\n\n"
                                    f"🏬 Counter: *{selected_partner['partner_name']}*\n"
                                    f"📋 GST: `{selected_partner['gst_number']}`\n"
                                    f"📝 Reason: {removal_reason}\n\n"
                                    f"⏳ Status: *Pending Approval*\n"
                                    f"🔗 Please review in the Admin Dashboard."
                                )
                                for _num in admin_numbers:
                                    send_whatsapp_notification(_num, msg)

                            st.success("✅ Removal request submitted! Waiting for Admin approval.")
                            get_all_partners_df.clear()
                        except Exception as e:
                            st.error(f"Error submitting removal request: {str(e)}")
                    else:
                        st.error("Please select a counter and provide a reason")
        else:
            st.info("No counters available to remove")

        st.divider()

        # ---- Removal Request History ----
        st.subheader("📜 Your Removal Request History")
        removal_requests_result = supabase.table("counter_removal_requests").select("*").eq("emp_id", st.session_state.user_id).order("requested_date", desc=True).execute()

        if removal_requests_result.data and len(removal_requests_result.data) > 0:
            removal_df = pd.DataFrame(removal_requests_result.data)
            cols = [c for c in ["partner_name", "gst_number", "removal_reason", "requested_date", "status", "tl_comments"] if c in removal_df.columns]
            st.dataframe(removal_df[cols].rename(columns={"tl_comments": "admin_comments"}), use_container_width=True, hide_index=True)
        else:
            st.info("No removal requests yet")

    except Exception as e:
        st.error(f"Error loading dashboard: {str(e)}")


# ---------------------------------------------------------------
# TL Dashboard
# ---------------------------------------------------------------

def tl_dashboard():
    st.title(f"👨‍💼 TL Dashboard - {st.session_state.user_name}")

    try:
        tl_region = get_tl_region(st.session_state.user_id)

        if tl_region:
            st.success(f"🔍 Region: **{tl_region}** - Viewing employees and requests from this region only")
        else:
            st.warning("⚠️ TL region not assigned. Contact admin to set your region. Showing all regions until then.")

        st.info("ℹ️ Approvals are handled by the Admin. You can reassign counters between employees of your region in the 'Reassign Counters' tab.")

        emp_df_all = get_all_employees_df()
        if tl_region and not emp_df_all.empty and "region" in emp_df_all.columns:
            region_emp_ids = set(emp_df_all[emp_df_all["region"] == tl_region]["emp_id"])
        else:
            region_emp_ids = set(emp_df_all["emp_id"]) if not emp_df_all.empty else set()

        st.divider()

        tab1, tab2, tab3, tab4, tab5, tab6, tab7, tab8 = st.tabs([
            "📥 Pending New Counter Requests", "✅ Approved Requests", "❌ Rejected Requests",
            "👥 All Employees", "🏬 All Counters (Excel view)",
            "🗑️ Pending Removal Requests", "✅ Approved Removals",
            "🔄 Reassign Counters"
        ])

        # Tab 1: Pending Requests (view-only - the Admin approves)
        with tab1:
            st.subheader("Pending Partner Requests (awaiting Admin approval)")
            pending_result = supabase.table("partner_requests").select("*").eq("status", "Pending").order("requested_date").execute()
            pending_rows = [req for req in (pending_result.data or []) if req.get('emp_id') in region_emp_ids]

            if pending_rows:
                pending_df = pd.DataFrame(pending_rows)
                cols = [c for c in ["emp_name", "emp_id", "new_partner_name", "new_gst_number", "new_city", "new_state", "reason", "requested_date"] if c in pending_df.columns]
                st.dataframe(pending_df[cols], use_container_width=True, hide_index=True)
            else:
                st.info("No pending requests")

        # Tab 2: Approved Requests
        with tab2:
            st.subheader("Approved Partner Requests")
            approved_result = supabase.table("partner_requests").select("*").eq("status", "Approved").order("reviewed_date", desc=True).execute()

            if approved_result.data:
                approved_result.data = [req for req in approved_result.data if req.get('emp_id') in region_emp_ids]

            if approved_result.data and len(approved_result.data) > 0:
                approved_df = pd.DataFrame(approved_result.data)
                cols = [c for c in ["emp_name", "new_partner_name", "new_gst_number", "new_city", "new_state", "requested_date", "reviewed_date"] if c in approved_df.columns]
                st.dataframe(approved_df[cols], use_container_width=True, hide_index=True)
            else:
                st.info("No approved requests")

        # Tab 3: Rejected Requests
        with tab3:
            st.subheader("Rejected Partner Requests")
            rejected_result = supabase.table("partner_requests").select("*").eq("status", "Rejected").order("reviewed_date", desc=True).execute()

            if rejected_result.data:
                rejected_result.data = [req for req in rejected_result.data if req.get('emp_id') in region_emp_ids]

            if rejected_result.data and len(rejected_result.data) > 0:
                rejected_df = pd.DataFrame(rejected_result.data)
                cols = [c for c in ["emp_name", "new_partner_name", "new_gst_number", "new_city", "new_state", "requested_date", "reviewed_date"] if c in rejected_df.columns]
                st.dataframe(rejected_df[cols], use_container_width=True, hide_index=True)
            else:
                st.info("No rejected requests")

        # Tab 4: All Employees (master data)
        with tab4:
            st.subheader("Employee Master Data")
            emp_df = get_all_employees_df()
            emp_df = emp_df[emp_df["emp_id"].isin(region_emp_ids)] if not emp_df.empty else emp_df
            partners_df = get_all_partners_df()
            partners_df = partners_df[partners_df["emp_id"].isin(region_emp_ids)] if not partners_df.empty else partners_df

            if emp_df.empty:
                st.info("No employees found.")
            else:
                counter_counts = (
                    partners_df.groupby("emp_id").size().rename("counter_count")
                    if not partners_df.empty else pd.Series(dtype=int)
                )
                emp_df = emp_df.merge(counter_counts, how="left", left_on="emp_id", right_index=True)
                emp_df["counter_count"] = emp_df["counter_count"].fillna(0).astype(int)

                fcol1, fcol2, fcol3 = st.columns(3)
                with fcol1:
                    regions = ["All"] + sorted([r for r in emp_df["region"].dropna().unique()])
                    region_filter = st.selectbox("Region", regions)
                with fcol2:
                    cats = ["All"] + sorted([c for c in emp_df["sales_force_category"].dropna().unique()])
                    cat_filter = st.selectbox("Category", cats)
                with fcol3:
                    search = st.text_input("🔎 Search (name / ID / manager)")

                filtered = emp_df.copy()
                if region_filter != "All":
                    filtered = filtered[filtered["region"] == region_filter]
                if cat_filter != "All":
                    filtered = filtered[filtered["sales_force_category"] == cat_filter]
                if search:
                    mask = filtered.apply(
                        lambda r: search.lower() in " ".join(str(v).lower() for v in r.values), axis=1
                    )
                    filtered = filtered[mask]

                display_cols = ["emp_id", "emp_name", "region", "sales_force_category", "contact_number",
                                "email", "field_operations_manager", "reporting_manager", "regional_manager",
                                "counter_count"]
                display_cols = [c for c in display_cols if c in filtered.columns]
                rename = {
                    "emp_id": "Employee ID", "emp_name": "Name", "region": "Region",
                    "sales_force_category": "Category", "contact_number": "Contact Number",
                    "email": "FOS Email ID", "field_operations_manager": "Field Operations Manager",
                    "reporting_manager": "Reporting Manager", "regional_manager": "Regional Manager",
                    "counter_count": "# Counters",
                }
                st.caption(f"{len(filtered)} employee(s)")
                st.dataframe(filtered[display_cols].rename(columns=rename), use_container_width=True, hide_index=True)

        # Tab 5: All Counters, flat Excel-style view
        with tab5:
            st.subheader("All CAR Counters (matches TPS_New.xlsx layout)")
            emp_df = get_all_employees_df()
            partners_df = get_all_partners_df()
            partners_df = partners_df[partners_df["emp_id"].isin(region_emp_ids)] if not partners_df.empty else partners_df

            if partners_df.empty:
                st.info("No counters found.")
            else:
                merge_cols = [c for c in ["emp_id", "region", "sales_force_category", "emp_name",
                                          "contact_number", "email", "field_operations_manager",
                                          "reporting_manager", "regional_manager"] if c in emp_df.columns]
                merged = partners_df.merge(emp_df[merge_cols], on="emp_id", how="left")

                fcol1, fcol2, fcol3, fcol4 = st.columns(4)
                with fcol1:
                    regions = ["All"] + sorted([r for r in merged["region"].dropna().unique()])
                    region_filter = st.selectbox("Region", regions, key="counters_region")
                with fcol2:
                    states = ["All"] + sorted([s for s in merged["state"].dropna().unique()])
                    state_filter = st.selectbox("State", states, key="counters_state")
                with fcol3:
                    cats = ["All"] + sorted([c for c in merged["sales_force_category"].dropna().unique()])
                    cat_filter = st.selectbox("Category", cats, key="counters_cat")
                with fcol4:
                    search = st.text_input("🔎 Search (name, GST, city...)", key="counters_search")

                filtered = merged.copy()
                if region_filter != "All":
                    filtered = filtered[filtered["region"] == region_filter]
                if state_filter != "All":
                    filtered = filtered[filtered["state"] == state_filter]
                if cat_filter != "All":
                    filtered = filtered[filtered["sales_force_category"] == cat_filter]
                if search:
                    mask = filtered.apply(
                        lambda r: search.lower() in " ".join(str(v).lower() for v in r.values), axis=1
                    )
                    filtered = filtered[mask]

                st.caption(f"{len(filtered)} counter(s)")
                display_df = format_display(filtered)
                st.dataframe(display_df, use_container_width=True, hide_index=True)

                dl1, dl2 = st.columns(2)
                with dl1:
                    st.download_button(
                        "📊 Download filtered view (Excel)",
                        to_excel_bytes_formatted({"Counters": display_df}),
                        file_name=f"tps_counters_export_{datetime.now().strftime('%Y%m%d')}.xlsx",
                        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        use_container_width=True,
                        key="tl_dl_xlsx",
                    )
                with dl2:
                    st.download_button(
                        "📄 Download filtered view (CSV)",
                        display_df.to_csv(index=False).encode("utf-8"),
                        file_name="tps_counters_export.csv",
                        mime="text/csv",
                        use_container_width=True,
                        key="tl_dl_csv",
                    )

                st.divider()
                employee_wise_download_section(emp_df, partners_df, key_prefix="tl")

        # Tab 6: Pending Removal Requests (view-only - the Admin approves)
        with tab6:
            st.subheader("Pending Counter Removal Requests (awaiting Admin approval)")
            pending_removal_result = supabase.table("counter_removal_requests").select("*").eq("status", "Pending").order("requested_date").execute()
            pending_removal_rows = [req for req in (pending_removal_result.data or []) if req.get('emp_id') in region_emp_ids]

            if pending_removal_rows:
                pending_removal_df = pd.DataFrame(pending_removal_rows)
                cols = [c for c in ["emp_name", "emp_id", "partner_name", "gst_number", "removal_reason", "requested_date"] if c in pending_removal_df.columns]
                st.dataframe(pending_removal_df[cols], use_container_width=True, hide_index=True)
            else:
                st.info("No pending removal requests")

        # Tab 7: Approved Removals
        with tab7:
            st.subheader("Approved Counter Removals")
            approved_removal_result = supabase.table("counter_removal_requests").select("*").eq("status", "Approved").order("reviewed_date", desc=True).execute()

            if approved_removal_result.data:
                approved_removal_result.data = [req for req in approved_removal_result.data if req.get('emp_id') in region_emp_ids]

            if approved_removal_result.data and len(approved_removal_result.data) > 0:
                approved_removal_df = pd.DataFrame(approved_removal_result.data)
                cols = [c for c in ["emp_name", "partner_name", "gst_number", "removal_reason", "requested_date", "reviewed_date"] if c in approved_removal_df.columns]
                st.dataframe(approved_removal_df[cols], use_container_width=True, hide_index=True)
            else:
                st.info("No approved removals")

        # Tab 8: Reassign counters to another employee
        with tab8:
            st.subheader("🔄 Reassign Counters to Another Employee")

            emp_all = get_all_employees_df()
            if emp_all.empty:
                st.info("No employees found.")
            else:
                region_emps = emp_all[emp_all["emp_id"].isin(region_emp_ids)].copy()
                region_emps["label"] = (
                    region_emps["emp_id"].astype(str) + " - " + region_emps["emp_name"].fillna("").astype(str)
                )
                label_to_id = dict(zip(region_emps["label"], region_emps["emp_id"]))

                if len(label_to_id) < 2:
                    st.info("At least two employees are needed in your region to reassign counters.")
                else:
                    # Always read fresh data here so a just-made transfer shows up
                    live_partners = fetch_all_rows("partners")
                    live_df = pd.DataFrame(live_partners)

                    c1, c2 = st.columns(2)
                    with c1:
                        from_label = st.selectbox("Move counters FROM", sorted(label_to_id.keys()), key="reassign_from")
                    from_id = label_to_id.get(from_label)

                    with c2:
                        to_options = [l for l in sorted(label_to_id.keys()) if label_to_id[l] != from_id]
                        to_label = st.selectbox("Move counters TO", to_options, key="reassign_to")
                    to_id = label_to_id.get(to_label)

                    if live_df.empty or "emp_id" not in live_df.columns:
                        st.info("No counters found.")
                    else:
                        emp_counters = live_df[live_df["emp_id"] == from_id]

                        if emp_counters.empty:
                            st.info("This employee has no counters.")
                        else:
                            counter_map = {
                                f"{r['partner_name']} ({r['gst_number']}) - {r.get('city') or '-'}": r["partner_id"]
                                for _, r in emp_counters.iterrows()
                            }
                            select_all = st.checkbox("Select all counters of this employee", key="reassign_all")
                            chosen = st.multiselect(
                                "Counters to move",
                                options=list(counter_map.keys()),
                                default=list(counter_map.keys()) if select_all else [],
                                key=f"reassign_pick_{from_id}_{select_all}",
                            )
                            reason = st.text_input("Reason (optional)", key="reassign_reason")

                            if chosen and to_id:
                                st.warning(
                                    f"{len(chosen)} counter(s) will move from **{from_label}** to **{to_label}**."
                                )

                            if st.button("🔄 Reassign Selected Counters", type="primary",
                                         disabled=not (chosen and to_id), key="reassign_btn"):
                                try:
                                    ids = [counter_map[c] for c in chosen]

                                    supabase.table("partners").update({"emp_id": to_id}).in_("partner_id", ids).execute()

                                    # Audit log (optional - works only if the table exists)
                                    try:
                                        log_rows = [{
                                            "partner_id": pid,
                                            "from_emp_id": from_id,
                                            "to_emp_id": to_id,
                                            "reassigned_by": st.session_state.user_id,
                                            "reason": reason or None,
                                            "reassigned_date": datetime.now().isoformat(),
                                        } for pid in ids]
                                        supabase.table("partner_transfers").insert(log_rows).execute()
                                    except Exception:
                                        pass

                                    # Optional WhatsApp heads-up to Admin
                                    admin_numbers = get_admin_whatsapp_numbers()
                                    if admin_numbers:
                                        msg = (
                                            f"🔄 *Counters Reassigned*\n\n"
                                            f"👨‍💼 By TL: *{st.session_state.user_name}* ({st.session_state.user_id})\n"
                                            f"From: *{from_label}*\nTo: *{to_label}*\n"
                                            f"🏬 Counters moved: *{len(ids)}*\n"
                                            f"📝 Reason: {reason or '-'}"
                                        )
                                        for _num in admin_numbers:
                                            send_whatsapp_notification(_num, msg)

                                    get_all_partners_df.clear()
                                    st.success(f"✅ {len(ids)} counter(s) reassigned to {to_label}.")
                                    time.sleep(1)
                                    st.rerun()
                                except Exception as e:
                                    st.error(f"Error reassigning counters: {str(e)}")

    except Exception as e:
        st.error(f"Error loading TL dashboard: {str(e)}")


# ---------------------------------------------------------------
# Admin Dashboard
# ---------------------------------------------------------------

def admin_approvals_section():
    """Admin approves / rejects new-counter requests and counter-removal requests."""
    st.subheader("✅ Approvals (Admin)")

    emp_df_ap = get_all_employees_df()
    if not emp_df_ap.empty and "region" in emp_df_ap.columns:
        region_map = dict(zip(emp_df_ap["emp_id"], emp_df_ap["region"]))
    else:
        region_map = {}

    new_pending = (
        supabase.table("partner_requests").select("*")
        .eq("status", "Pending").order("requested_date").execute().data or []
    )
    removal_pending = (
        supabase.table("counter_removal_requests").select("*")
        .eq("status", "Pending").order("requested_date").execute().data or []
    )

    tab_new, tab_removal, tab_history = st.tabs([
        f"📥 New Counter Requests ({len(new_pending)})",
        f"🗑️ Removal Requests ({len(removal_pending)})",
        "📜 Decision History",
    ])

    # ---- Pending new counter requests ----
    with tab_new:
        if not new_pending:
            st.info("✅ No pending new counter requests!")

        for req in new_pending:
            with st.container(border=True):
                col1, col2 = st.columns(2)

                with col1:
                    st.write(f"**Employee:** {req['emp_name']} ({req['emp_id']})")
                    st.write(f"**Region:** {region_map.get(req['emp_id']) or '-'}")
                    st.write(f"**New Partner:** {req['new_partner_name']}")
                    st.write(f"**GST Number:** {req['new_gst_number']}")

                with col2:
                    st.write(f"**City/State:** {req.get('new_city') or '-'} / {req.get('new_state') or '-'}")
                    st.write(f"**Reason:** {req['reason']}")
                    st.write(f"**Requested:** {req['requested_date']}")

                admin_comment = st.text_area("Add Comments", key=f"admin_comment_{req['request_id']}", height=80)

                btn1, btn2 = st.columns(2)

                with btn1:
                    if st.button("✅ Approve", key=f"admin_approve_{req['request_id']}", use_container_width=True):
                        try:
                            # Re-check duplicate GST at approval time
                            is_duplicate, dup_message = gst_already_exists(
                                req['new_gst_number'],
                                exclude_request_id=req['request_id'],
                            )
                            if is_duplicate:
                                st.error(
                                    f"{dup_message} Cannot approve - please reject this request "
                                    f"or resolve the duplicate first."
                                )
                            else:
                                supabase.table("partner_requests").update({
                                    'status': 'Approved',
                                    'tl_comments': admin_comment,
                                    'reviewed_by': st.session_state.user_id,
                                    'reviewed_date': datetime.now().isoformat()
                                }).eq("request_id", req['request_id']).execute()

                                supabase.table("partners").insert({
                                    'partner_id': f"P{datetime.now().strftime('%Y%m%d%H%M%S')}",
                                    'partner_name': req['new_partner_name'],
                                    'gst_number': req['new_gst_number'],
                                    'city': req.get('new_city'),
                                    'state': req.get('new_state'),
                                    'emp_id': req['emp_id'],
                                    'status': 'Active',
                                    'created_date': datetime.now().isoformat()
                                }).execute()

                                get_all_partners_df.clear()
                                st.rerun()
                        except Exception as e:
                            st.error(f"Error: {str(e)}")

                with btn2:
                    if st.button("❌ Reject", key=f"admin_reject_{req['request_id']}", use_container_width=True):
                        try:
                            supabase.table("partner_requests").update({
                                'status': 'Rejected',
                                'tl_comments': admin_comment,
                                'reviewed_by': st.session_state.user_id,
                                'reviewed_date': datetime.now().isoformat()
                            }).eq("request_id", req['request_id']).execute()
                            st.rerun()
                        except Exception as e:
                            st.error(f"Error: {str(e)}")

    # ---- Pending removal requests ----
    with tab_removal:
        if not removal_pending:
            st.info("✅ No pending removal requests!")

        for req in removal_pending:
            with st.container(border=True):
                col1, col2 = st.columns(2)

                with col1:
                    st.write(f"**Employee:** {req['emp_name']} ({req['emp_id']})")
                    st.write(f"**Region:** {region_map.get(req['emp_id']) or '-'}")
                    st.write(f"**Counter to Remove:** {req['partner_name']}")
                    st.write(f"**GST Number:** {req['gst_number']}")

                with col2:
                    st.write(f"**Reason:** {req['removal_reason']}")
                    st.write(f"**Requested:** {req['requested_date']}")

                admin_comment = st.text_area("Add Comments", key=f"admin_removal_comment_{req['partner_id']}", height=80)

                btn1, btn2 = st.columns(2)

                with btn1:
                    if st.button("✅ Approve & Remove", key=f"admin_approve_removal_{req['partner_id']}", use_container_width=True):
                        try:
                            supabase.table("counter_removal_requests").update({
                                'status': 'Approved',
                                'tl_comments': admin_comment,
                                'reviewed_by': st.session_state.user_id,
                                'reviewed_date': datetime.now().isoformat()
                            }).eq("partner_id", req['partner_id']).eq("status", "Pending").execute()

                            supabase.table("partners").delete().eq("partner_id", req['partner_id']).execute()

                            get_all_partners_df.clear()
                            st.rerun()
                        except Exception as e:
                            st.error(f"Error: {str(e)}")

                with btn2:
                    if st.button("❌ Reject Removal", key=f"admin_reject_removal_{req['partner_id']}", use_container_width=True):
                        try:
                            supabase.table("counter_removal_requests").update({
                                'status': 'Rejected',
                                'tl_comments': admin_comment,
                                'reviewed_by': st.session_state.user_id,
                                'reviewed_date': datetime.now().isoformat()
                            }).eq("partner_id", req['partner_id']).eq("status", "Pending").execute()
                            st.rerun()
                        except Exception as e:
                            st.error(f"Error: {str(e)}")

    # ---- Decision history ----
    with tab_history:
        st.markdown("**New counter requests**")
        hist_new = (
            supabase.table("partner_requests").select("*")
            .in_("status", ["Approved", "Rejected"]).order("reviewed_date", desc=True).execute().data or []
        )
        if hist_new:
            hist_new_df = pd.DataFrame(hist_new)
            cols = [c for c in ["emp_name", "new_partner_name", "new_gst_number", "new_city", "new_state",
                                "status", "tl_comments", "reviewed_by", "requested_date", "reviewed_date"]
                    if c in hist_new_df.columns]
            st.dataframe(hist_new_df[cols].rename(columns={"tl_comments": "admin_comments"}),
                         use_container_width=True, hide_index=True)
        else:
            st.info("No decisions yet")

        st.markdown("**Counter removal requests**")
        hist_rem = (
            supabase.table("counter_removal_requests").select("*")
            .in_("status", ["Approved", "Rejected"]).order("reviewed_date", desc=True).execute().data or []
        )
        if hist_rem:
            hist_rem_df = pd.DataFrame(hist_rem)
            cols = [c for c in ["emp_name", "partner_name", "gst_number", "removal_reason",
                                "status", "tl_comments", "reviewed_by", "requested_date", "reviewed_date"]
                    if c in hist_rem_df.columns]
            st.dataframe(hist_rem_df[cols].rename(columns={"tl_comments": "admin_comments"}),
                         use_container_width=True, hide_index=True)
        else:
            st.info("No decisions yet")


def admin_dashboard():
    st.title(f"🛡️ Admin Dashboard - {st.session_state.user_name}")

    try:
        emp_df = get_all_employees_df()
        partners_df = get_all_partners_df()
        requests_result = supabase.table("partner_requests").select("*").execute()
        requests_df = pd.DataFrame(requests_result.data or [])

        # ---- Management overview ----
        st.caption(f"Last refreshed: {datetime.now().strftime('%d %b %Y, %I:%M %p')}")
        show_kpi_row(emp_df, partners_df, requests_df)
        with st.expander("View management analysis", expanded=True):
            show_analysis(emp_df, partners_df, requests_df)

        st.divider()

        admin_approvals_section()

        st.divider()

        # ---- Upload TPS Excel File ----
        st.subheader("📤 Upload TPS Excel File")

        with st.expander("ℹ️ Upload Instructions", expanded=False):
            st.info("""
            **Excel File Requirements:**
            - File must have sheets with employees and counters data
            - Expected columns for employees: emp_id, emp_name, region, sales_force_category, contact_number, email, field_operations_manager, reporting_manager, regional_manager
            - Expected columns for counters: partner_name, gst_number, city, state, emp_id (to link to employee)
            - GST numbers must be in valid format (15 alphanumeric characters, e.g., 27AAFCA1234G2Z0)
            - Counters with a GST number that already exists (in the database or earlier in the file) are skipped
            - Tip: download the template below, fill it in, and upload it here
            """)

        # ---- Template download ----
        st.download_button(
            "📥 Download Upload Template",
            data=build_tps_template(),
            file_name="TPS_Upload_Template.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            key="download_tps_template",
        )

        uploaded_file = st.file_uploader("Choose TPS Excel file", type=["xlsx", "xls"], key="tps_upload")

        if uploaded_file:
            try:
                xls = pd.ExcelFile(uploaded_file)
                sheet_names = xls.sheet_names

                st.info(f"📋 Found sheets: {', '.join(sheet_names)}")

                # Default to the template's sheet names when present
                emp_default = sheet_names.index("Employees") if "Employees" in sheet_names else 0
                counter_default = sheet_names.index("Counters") if "Counters" in sheet_names else 0

                col1, col2 = st.columns(2)
                with col1:
                    emp_sheet = st.selectbox("Sheet with Employee Data", sheet_names, index=emp_default, key="emp_sheet_select")
                with col2:
                    counter_sheet = st.selectbox("Sheet with Counter Data", sheet_names, index=counter_default, key="counter_sheet_select")

                if st.button("Preview Data", key="preview_upload_btn"):
                    emp_df_upload = pd.read_excel(uploaded_file, sheet_name=emp_sheet)
                    counter_df_upload = pd.read_excel(uploaded_file, sheet_name=counter_sheet)

                    st.subheader("👥 Employee Preview")
                    st.dataframe(emp_df_upload.head(), use_container_width=True)

                    st.subheader("🏬 Counter Preview")
                    st.dataframe(counter_df_upload.head(), use_container_width=True)

                if st.button("⬆️ Upload & Import Data", key="upload_tps_btn", type="primary"):
                    emp_df_upload = pd.read_excel(uploaded_file, sheet_name=emp_sheet, dtype=str)
                    counter_df_upload = pd.read_excel(uploaded_file, sheet_name=counter_sheet, dtype=str)

                    progress_bar = st.progress(0)
                    status_placeholder = st.empty()

                    try:
                        emp_df_upload.columns = emp_df_upload.columns.str.strip()
                        counter_df_upload.columns = counter_df_upload.columns.str.strip()

                        # Upload employees
                        emp_count = 0
                        for idx, row in emp_df_upload.iterrows():
                            emp_data = {
                                "emp_id": str(row.get("emp_id", "")).strip(),
                                "emp_name": str(row.get("emp_name", "")).strip(),
                                "region": str(row.get("region", "")) if pd.notna(row.get("region")) else None,
                                "sales_force_category": str(row.get("sales_force_category", "")) if pd.notna(row.get("sales_force_category")) else None,
                                "contact_number": str(row.get("contact_number", "")) if pd.notna(row.get("contact_number")) else None,
                                "email": str(row.get("email", "")) if pd.notna(row.get("email")) else None,
                                "field_operations_manager": str(row.get("field_operations_manager", "")) if pd.notna(row.get("field_operations_manager")) else None,
                                "reporting_manager": str(row.get("reporting_manager", "")) if pd.notna(row.get("reporting_manager")) else None,
                                "regional_manager": str(row.get("regional_manager", "")) if pd.notna(row.get("regional_manager")) else None,
                            }

                            if emp_data["emp_id"] and emp_data["emp_id"].lower() != "nan":
                                try:
                                    supabase.table("employees").insert(emp_data).execute()
                                    emp_count += 1
                                except Exception:
                                    # Employee might already exist, try update
                                    try:
                                        supabase.table("employees").update(emp_data).eq("emp_id", emp_data["emp_id"]).execute()
                                        emp_count += 1
                                    except Exception:
                                        pass

                        progress_bar.progress(50)
                        status_placeholder.info(f"✅ Imported {emp_count} employees")

                        # Upload counters
                        counter_count = 0
                        invalid_gst_count = 0
                        duplicate_gst_count = 0
                        run_stamp = datetime.now().strftime('%Y%m%d%H%M%S')

                        # Load every GST already in the database (case-insensitive),
                        # and keep adding to the set so duplicates inside the file
                        # are caught as well.
                        existing_rows = fetch_all_rows("partners", select="gst_number")
                        known_gsts = {
                            str(r.get("gst_number", "")).strip().upper()
                            for r in existing_rows if r.get("gst_number")
                        }

                        for idx, row in counter_df_upload.iterrows():
                            raw_gst = row.get("gst_number", "")
                            gst = "" if pd.isna(raw_gst) else str(raw_gst).strip().upper()

                            gst_valid, _ = validate_gst_format(gst)

                            if not gst_valid:
                                invalid_gst_count += 1
                                st.warning(f"Row {idx+2}: Invalid GST format '{gst}' - Skipping this counter")
                                continue

                            if gst in known_gsts:
                                duplicate_gst_count += 1
                                st.warning(f"Row {idx+2}: GST '{gst}' already exists - Skipping this counter")
                                continue

                            counter_data = {
                                "partner_id": f"P{run_stamp}{idx}",
                                "partner_name": str(row.get("partner_name", "")).strip(),
                                "gst_number": gst,
                                "city": str(row.get("city", "")) if pd.notna(row.get("city")) else None,
                                "state": str(row.get("state", "")) if pd.notna(row.get("state")) else None,
                                "emp_id": str(row.get("emp_id", "")).strip(),
                                "status": "Active",
                                "created_date": datetime.now().isoformat()
                            }

                            if counter_data["partner_name"] and counter_data["emp_id"]:
                                try:
                                    supabase.table("partners").insert(counter_data).execute()
                                    counter_count += 1
                                    known_gsts.add(gst)
                                except Exception as e:
                                    st.warning(f"Row {idx+2}: Could not insert counter - {str(e)}")

                        progress_bar.progress(100)

                        st.success(f"""
                        ✅ **Upload Complete!**
                        - Employees imported: {emp_count}
                        - Counters imported: {counter_count}
                        - Invalid GST numbers skipped: {invalid_gst_count}
                        - Duplicate GST numbers skipped: {duplicate_gst_count}
                        """)

                        get_all_employees_df.clear()
                        get_all_partners_df.clear()

                        time.sleep(2)
                        st.rerun()

                    except Exception as e:
                        st.error(f"❌ Error during upload: {str(e)}")

            except Exception as e:
                st.error(f"❌ Error reading file: {str(e)}")

        st.divider()

        # ---- Excel-style merged counters view ----
        if not partners_df.empty:
            merge_cols = [c for c in ["emp_id", "region", "sales_force_category", "emp_name",
                                      "contact_number", "email", "field_operations_manager",
                                      "reporting_manager", "regional_manager"] if c in emp_df.columns]
            merged = partners_df.merge(emp_df[merge_cols], on="emp_id", how="left")
            counters_export = format_display(merged)
        else:
            counters_export = pd.DataFrame()

        # ---- Manage Employees ----
        st.subheader("👤 Manage Employees")
        add_tab, delete_tab = st.tabs(["➕ Add Employee", "🗑️ Delete Employee"])

        with add_tab:
            with st.form("add_employee_form", clear_on_submit=True):
                col1, col2 = st.columns(2)
                with col1:
                    new_emp_id = st.text_input("Employee ID *")
                    new_emp_name = st.text_input("Name *")
                    new_contact = st.text_input("Contact Number")
                    new_email = st.text_input("Email")
                    new_category = st.text_input("Sales Force Category")
                with col2:
                    new_region = st.text_input("Region")
                    new_fom = st.text_input("Field Operations Manager")
                    new_rm = st.text_input("Reporting Manager")
                    new_regional_mgr = st.text_input("Regional Manager")

                if st.form_submit_button("Add Employee", use_container_width=True):
                    if new_emp_id and new_emp_name:
                        try:
                            supabase.table("employees").insert({
                                "emp_id": new_emp_id.strip(),
                                "emp_name": new_emp_name.strip(),
                                "contact_number": new_contact or None,
                                "email": new_email or None,
                                "sales_force_category": new_category or None,
                                "region": new_region or None,
                                "field_operations_manager": new_fom or None,
                                "reporting_manager": new_rm or None,
                                "regional_manager": new_regional_mgr or None,
                            }).execute()
                            st.success(f"✅ Employee {new_emp_id} added.")
                            get_all_employees_df.clear()
                            st.rerun()
                        except Exception as e:
                            st.error(f"Error adding employee: {str(e)}")
                    else:
                        st.error("Employee ID and Name are required")

        with delete_tab:
            if emp_df.empty:
                st.info("No employees to delete.")
            else:
                options = (emp_df["emp_id"] + " - " + emp_df["emp_name"].fillna("")).tolist()
                choice = st.selectbox("Select employee to delete", options, key="delete_emp_select")
                emp_id_to_delete = choice.split(" - ")[0] if choice else None

                if emp_id_to_delete:
                    counter_count = len(partners_df[partners_df["emp_id"] == emp_id_to_delete]) if not partners_df.empty else 0
                    st.warning(
                        f"Deleting **{choice}** will also permanently delete their "
                        f"**{counter_count} counter(s)** and any partner request history for this employee."
                    )
                    confirm = st.checkbox("I understand this cannot be undone", key="delete_emp_confirm")
                    if st.button("🗑️ Delete Employee", disabled=not confirm, use_container_width=True):
                        try:
                            supabase.table("partners").delete().eq("emp_id", emp_id_to_delete).execute()
                            supabase.table("partner_requests").delete().eq("emp_id", emp_id_to_delete).execute()
                            supabase.table("employees").delete().eq("emp_id", emp_id_to_delete).execute()
                            st.success(f"✅ Employee {emp_id_to_delete} and related data deleted.")
                            get_all_employees_df.clear()
                            get_all_partners_df.clear()
                            st.rerun()
                        except Exception as e:
                            st.error(f"Error deleting employee: {str(e)}")

        st.divider()

        # ---- Full data view, Excel-style, filterable ----
        st.subheader("📊 All Counters (Excel view)")
        if counters_export.empty:
            st.info("No counters found.")
        else:
            fcol1, fcol2, fcol3, fcol4 = st.columns(4)
            with fcol1:
                regions = ["All"] + sorted([r for r in counters_export["Region"].dropna().unique()])
                region_filter = st.selectbox("Region", regions, key="admin_region")
            with fcol2:
                states = ["All"] + sorted([s for s in counters_export["State"].dropna().unique()])
                state_filter = st.selectbox("State", states, key="admin_state")
            with fcol3:
                cats = ["All"] + sorted([c for c in counters_export["Sales Force Category"].dropna().unique()])
                cat_filter = st.selectbox("Category", cats, key="admin_cat")
            with fcol4:
                search = st.text_input("🔎 Search", key="admin_search")

            filtered = counters_export.copy()
            if region_filter != "All":
                filtered = filtered[filtered["Region"] == region_filter]
            if state_filter != "All":
                filtered = filtered[filtered["State"] == state_filter]
            if cat_filter != "All":
                filtered = filtered[filtered["Sales Force Category"] == cat_filter]
            if search:
                mask = filtered.apply(
                    lambda r: search.lower() in " ".join(str(v).lower() for v in r.values), axis=1
                )
                filtered = filtered[mask]

            st.caption(f"{len(filtered)} counter(s)")
            st.dataframe(filtered, use_container_width=True, hide_index=True)

            filtered_excel_bytes = to_excel_bytes({"Filtered Counters": filtered})
            st.download_button(
                "⬇️ Download this view (Excel)",
                filtered_excel_bytes,
                file_name=f"TPS_Counters_Filtered_{datetime.now().strftime('%Y%m%d')}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )

            st.divider()
            employee_wise_download_section(emp_df, partners_df, key_prefix="admin")

    except Exception as e:
        st.error(f"Error loading Admin dashboard: {str(e)}")


# ---------------------------------------------------------------
# Main app
# ---------------------------------------------------------------

def main():
    if not st.session_state.logged_in:
        login()
    else:
        with st.sidebar:
            st.title("Navigation")
            if st.button("🚪 Logout", use_container_width=True):
                st.session_state.logged_in = False
                st.session_state.user_type = None
                st.rerun()

        if st.session_state.user_type == 'employee':
            employee_dashboard()
        elif st.session_state.user_type == 'tl':
            tl_dashboard()
        elif st.session_state.user_type == 'admin':
            admin_dashboard()


if __name__ == "__main__":
    main()
