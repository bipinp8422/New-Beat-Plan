from html import escape
from pathlib import Path

import streamlit as st

import bridge


st.set_page_config(
    page_title="Beat Plan + TPS",
    page_icon="📅",
    layout="wide",
    initial_sidebar_state="expanded",
)

ROOT = Path(__file__).resolve().parent

ROLE_LABELS = {
    "employee": "Employee",
    "tl": "Team Lead",
    "admin": "Admin",
}

DEFAULTS = {
    "logged_in": False,
    "role": "",
    "user_type": None,
    "user_id": "",
    "user_name": "",
    "emp_code": "",
    "emp_name": "",
    "selected_cities": [],
}

for key, value in DEFAULTS.items():
    st.session_state.setdefault(key, value)


def banner(title, subtitle):
    st.markdown(
        f"""
        <div style="
            background:linear-gradient(110deg,#12344a,#14645f);
            padding:1.4rem 1.6rem;
            border-radius:14px;
            margin-bottom:1.2rem;
        ">
            <h1 style="color:white;margin:0;padding:0;font-size:2rem;">
                {escape(str(title))}
            </h1>
            <p style="color:#e0f4ef;margin:0.4rem 0 0;">
                {escape(str(subtitle))}
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )


def first(db, table, **filters):
    query = db.table(table).select("*")

    for column, value in filters.items():
        query = query.eq(column, value)

    rows = query.limit(1).execute().data
    return rows[0] if rows else None


def beat_user(table, id_column, uid, password):
    rows = bridge.fetch_all(bridge.beat_db(), table)

    if rows.empty:
        return None

    rows = rows.rename(columns=str.lower)
    ids = rows[id_column].astype("string").str.strip()
    passwords = rows["password"].astype("string").str.strip()
    matches = rows.loc[ids.eq(uid) & passwords.eq(password.strip())]

    if matches.empty:
        return None

    return matches.iloc[0].to_dict()


def authenticate(role, uid, password):
    db = bridge.tps_db()

    if role == "employee":
        user = first(db, "employee_users", emp_id=uid, emp_password=password)
        if user:
            employee = first(db, "employees", emp_id=uid) or {}
            return employee.get("emp_name") or uid

        employee = beat_user("employee_master", "employeecode", uid, password)
        if employee:
            return employee.get("employeename") or uid

    elif role == "tl":
        user = first(db, "tl_users", tl_id=uid, tl_password=password)
        if user:
            return user.get("tl_name") or uid

    elif role == "admin":
        user = first(db, "admin_users", admin_id=uid, admin_password=password)
        if user:
            return user.get("admin_name") or uid

        if beat_user("admin_master", "username", uid, password):
            return uid

    return None


def login():
    _, middle, _ = st.columns([1, 3, 1])

    with middle:
        banner("Beat Plan + TPS", "Plan store visits and manage TPS counters.")

        with st.form("login_form"):
            st.subheader("Sign in")
            role = st.radio(
                "Account type",
                options=list(ROLE_LABELS),
                format_func=ROLE_LABELS.get,
                horizontal=True,
            )
            uid = st.text_input("Employee code or login ID").strip()
            password = st.text_input("Password", type="password")
            submitted = st.form_submit_button(
                "Sign in",
                type="primary",
                use_container_width=True,
            )

        if not submitted:
            return

        if not uid or not password.strip():
            st.warning("Enter your ID and password to continue.")
            return

        try:
            with st.spinner("Signing in…"):
                name = authenticate(role, uid, password)
        except Exception:
            st.error("Sign-in service unavailable. Check the database connection.")
            return

        if name is None:
            st.error("Check your account type, ID and password, then try again.")
            return

        st.session_state.update(
            logged_in=True,
            role=role,
            user_type=role,
            user_id=uid,
            user_name=name,
            emp_code=uid,
            emp_name=name,
        )
        st.rerun()


def assigned_to(frame, column, uid):
    if frame.empty:
        return frame

    ids = frame[column].astype("string").str.strip()
    return frame.loc[ids.eq(uid)]


def show_pending_stores(stores, uid):
    if stores.empty:
        return

    try:
        visits = bridge.fetch_all(bridge.beat_db(), "planned_visits")
        visits = visits.rename(columns=str.lower)
        visits = assigned_to(visits, "employeecode", uid)

        planned_ids = set()
        if not visits.empty:
            planned_ids = set(visits["storeid"].dropna().astype(str).str.strip())

        store_ids = stores["StoreID"].astype("string").str.strip()
        pending = int((~store_ids.isin(planned_ids)).sum())
    except Exception:
        st.warning("Visit history could not be loaded.")
        return

    if pending:
        st.info(
            f"{pending:,} of your {len(stores):,} stores have never appeared "
            "in a beat plan. Open **Beat Plan → Pending Stores** to plan a visit."
        )
    else:
        st.success("Every assigned store has appeared in a beat plan.")


def show_table(frame, columns, search):
    if frame.empty:
        st.success("No missing records in this list.")
        return

    view = frame.loc[:, list(columns)].rename(columns=columns)

    if search:
        matches = view.astype("string").apply(
            lambda column: column.str.contains(
                search, case=False, regex=False, na=False
            )
        )
        view = view.loc[matches.any(axis=1)]

    if view.empty:
        st.info("No matches. Try another name, city, employee ID or GST number.")
        return

    st.caption(f"Showing {len(view):,} of {len(frame):,} records")
    st.dataframe(view, hide_index=True, use_container_width=True)


def home():
    state = st.session_state
    banner(f"Welcome, {state.user_name}", "Beat Plan and TPS counter coverage")

    shortcuts = st.columns(len(module_pages))
    for column, page in zip(shortcuts, module_pages):
        with column:
            st.page_link(page, use_container_width=True)

    if "sync_message" in state:
        st.success(state.pop("sync_message"))

    try:
        with st.spinner("Loading store coverage…"):
            missing_beat, missing_tps, stores, counters = bridge.compare()

            if state.role == "employee":
                uid = state.user_id
                stores = assigned_to(stores, "EmployeeCode", uid)
                counters = assigned_to(counters, "emp_id", uid)
                missing_beat = assigned_to(missing_beat, "emp_id", uid)
                missing_tps = assigned_to(missing_tps, "EmployeeCode", uid)

    except Exception:
        st.error("Coverage could not be loaded. Check the database connection and column names.")
        if st.button("Retry"):
            st.rerun()
        return

    st.subheader("Coverage overview")
    metrics = [
        ("TPS counters", len(counters)),
        ("Beat Plan stores", len(stores)),
        ("Missing in Beat Plan", len(missing_beat)),
        ("Missing in TPS", len(missing_tps)),
    ]

    for column, (label, total) in zip(st.columns(4), metrics):
        with column:
            with st.container(border=True):
                st.metric(label, f"{total:,}")

    if state.role == "employee":
        show_pending_stores(stores, state.user_id)

    if missing_beat.empty and missing_tps.empty:
        if stores.empty and counters.empty:
            st.info("No stores or counters are available for this account.")
        else:
            st.success("All TPS counters and Beat Plan stores have a match.")
        return

    st.subheader("Records to review")
    search = st.text_input(
        "Search both lists",
        placeholder="Enter a store, counter, city, employee ID or GST number",
    ).strip()

    beat_tab, tps_tab = st.tabs(
        [
            f"Missing in Beat Plan ({len(missing_beat):,})",
            f"Missing in TPS ({len(missing_tps):,})",
        ]
    )

    with beat_tab:
        show_table(
            missing_beat,
            {
                "emp_id": "Employee ID",
                "partner_name": "Counter",
                "gst_number": "GST number",
                "city": "City",
            },
            search,
        )

        if state.role == "admin" and not missing_beat.empty:
            if st.button(
                f"Create all {len(missing_beat):,} missing Beat Plan stores",
                type="primary",
                help="Creates every missing store, including rows outside the search results.",
            ):
                try:
                    with st.spinner("Creating missing stores…"):
                        created = bridge.sync_all_missing()
                except Exception:
                    st.error("Sync did not finish. Reload coverage before trying again.")
                    return

                state.pop("gst_df", None)
                state.sync_message = f"Sync completed. Stores created: {created}."
                st.rerun()

    with tps_tab:
        if not missing_tps.empty:
            st.caption("Open TPS Counters to request a missing counter.")

        show_table(
            missing_tps,
            {
                "EmployeeCode": "Employee ID",
                "StoreName": "Store",
                "GSTNumber": "GST number",
                "City": "City",
            },
            search,
        )


def module_page(filename, source_name, builder_name, title, icon):
    target = ROOT / filename
    source = ROOT / source_name

    if not target.exists() and source.is_file():
        try:
            import make_pages

            build = getattr(make_pages, builder_name)
            content = build(source.read_text(encoding="utf-8"))
            target.write_text(content, encoding="utf-8")
        except Exception:
            st.warning(f"Could not build {filename}. Add the generated file to the repository.")

    if target.is_file():
        return st.Page(str(target), title=title, icon=icon)

    def missing_page():
        st.error(f"{title} is unavailable. Place {filename} in the same folder as app.py.")

    return st.Page(
        missing_page,
        title=title,
        icon=icon,
        url_path=target.stem,
    )


if not st.session_state.logged_in:
    login()
    st.stop()

module_pages = []

if st.session_state.role in ("employee", "admin"):
    module_pages.append(
        module_page("beat_plan.py", "beat_original.py", "make_beat", "Beat Plan", "📅")
    )

module_pages.append(
    module_page("tps.py", "tps_original.py", "make_tps", "TPS Counters", "🏬")
)

home_page = st.Page(home, title="Home", icon="🏠", default=True)
navigation = st.navigation([home_page, *module_pages])

with st.sidebar:
    st.divider()
    st.text(st.session_state.user_name)
    st.caption(f"{ROLE_LABELS[st.session_state.role]} · {st.session_state.user_id}")

    if st.button("Sign out", use_container_width=True):
        st.session_state.clear()
        st.rerun()

navigation.run()
