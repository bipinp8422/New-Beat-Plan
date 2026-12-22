from html import escape
from pathlib import Path

import streamlit as st

import bridge


HERE = Path(__file__).resolve().parent
ROLES = {"Employee": "employee", "Team Lead": "tl", "Admin": "admin"}
PAGES = {
    "beat": ("beat_plan.py", "Beat Plan", "📅"),
    "tps": ("tps.py", "TPS Counters", "🏬"),
}
TPS_COLUMNS = {"emp_id": "Employee ID", "partner_name": "Counter", "gst_number": "GST number", "city": "City"}
BEAT_COLUMNS = {"EmployeeCode": "Employee ID", "StoreName": "Store", "GSTNumber": "GST number", "City": "City"}

st.set_page_config(page_title="Beat Plan + TPS", page_icon="📅", layout="wide",
                   initial_sidebar_state="expanded")

for key, value in dict(logged_in=False, role="", user_type=None, user_id="", user_name="",
                       emp_code="", emp_name="", selected_cities=[]).items():
    st.session_state.setdefault(key, value)


def banner(title, subtitle):
    st.markdown(
        '<header style="background:linear-gradient(115deg,#12344a,#145c60);'
        'color:white;padding:1.4rem 1.6rem;border-radius:14px;margin-bottom:1rem">'
        f'<h1 style="color:white;font-size:clamp(1.55rem,4vw,2.25rem);padding:0">'
        f'{escape(str(title))}</h1><p style="margin:.35rem 0 0;color:#e1f3ee">'
        f'{escape(str(subtitle))}</p></header>', unsafe_allow_html=True
    )


def first(db, table, **filters):
