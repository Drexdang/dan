import streamlit as st
import pandas as pd
import sqlite3
from io import BytesIO
from datetime import datetime, timedelta
import bcrypt

try:
    from fpdf import FPDF
    USE_FPDF = True
except ImportError:
    USE_FPDF = False

# ─── Database Setup ────────────────────────────────────────────────────────────
def init_db():
    conn = sqlite3.connect('loans.db')
    c = conn.cursor()

    # Loans table
    c.execute('''CREATE TABLE IF NOT EXISTS loans (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        sn INTEGER,
        names TEXT,
        date TEXT,
        amount REAL,
        int_rate REAL,
        duration INTEGER,
        admin_fees REAL,
        interest REAL,
        penalty_charged REAL,
        total REAL,
        g_total REAL,
        amt_remitted REAL,
        balance REAL
    )''')

    # Expenses table
    c.execute('''CREATE TABLE IF NOT EXISTS expenses (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        category TEXT NOT NULL,
        amount REAL NOT NULL,
        date TEXT NOT NULL,
        description TEXT
    )''')

    # Other Income table
    c.execute('''CREATE TABLE IF NOT EXISTS other_income (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        category TEXT NOT NULL,
        amount REAL NOT NULL,
        date TEXT NOT NULL,
        description TEXT
    )''')

    # Users table (admins)
    c.execute('''CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )''')

    # Insert default admin if not exists
    c.execute("SELECT COUNT(*) FROM users WHERE username = 'admin'")
    if c.fetchone()[0] == 0:
        hashed = bcrypt.hashpw("password".encode('utf-8'), bcrypt.gensalt())
        c.execute("INSERT INTO users (username, password_hash) VALUES (?, ?)", ("admin", hashed))

    conn.commit()
    conn.close()


@st.cache_data(ttl=10)
def load_loans_df():
    conn = sqlite3.connect('loans.db')
    df = pd.read_sql_query("SELECT * FROM loans ORDER BY sn ASC", conn)
    conn.close()
    if df.empty:
        return pd.DataFrame(columns=['id','sn','names','date','amount','int_rate','duration','admin_fees','interest','penalty_charged','total','g_total','amt_remitted','balance'])
    df['date'] = pd.to_datetime(df['date'], errors='coerce')
    return df


@st.cache_data(ttl=10)
def load_expenses_df():
    conn = sqlite3.connect('loans.db')
    df = pd.read_sql_query("SELECT * FROM expenses ORDER BY date DESC", conn)
    conn.close()
    if df.empty:
        return pd.DataFrame(columns=['id','category','amount','date','description'])
    df['date'] = pd.to_datetime(df['date'], errors='coerce')
    return df


@st.cache_data(ttl=10)
def load_other_income_df():
    conn = sqlite3.connect('loans.db')
    df = pd.read_sql_query("SELECT * FROM other_income ORDER BY date DESC", conn)
    conn.close()
    if df.empty:
        return pd.DataFrame(columns=['id','category','amount','date','description'])
    df['date'] = pd.to_datetime(df['date'], errors='coerce')
    return df


@st.cache_data(ttl=10)
def load_users_df():
    conn = sqlite3.connect('loans.db')
    df = pd.read_sql_query("SELECT id, username, created_at FROM users ORDER BY created_at DESC", conn)
    conn.close()
    return df


def save_loans_df(df):
    conn = sqlite3.connect('loans.db')
    df.to_sql('loans', conn, if_exists='replace', index=False)
    conn.close()


def save_expense(category, amount, date_str, description=""):
    conn = sqlite3.connect('loans.db')
    c = conn.cursor()
    c.execute("INSERT INTO expenses (category, amount, date, description) VALUES (?, ?, ?, ?)",
              (category, amount, date_str, description))
    conn.commit()
    conn.close()


def save_other_income(category, amount, date_str, description=""):
    conn = sqlite3.connect('loans.db')
    c = conn.cursor()
    c.execute("INSERT INTO other_income (category, amount, date, description) VALUES (?, ?, ?, ?)",
              (category, amount, date_str, description))
    conn.commit()
    conn.close()


def add_new_user(username, password):
    hashed = bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt())
    conn = sqlite3.connect('loans.db')
    c = conn.cursor()
    try:
        c.execute("INSERT INTO users (username, password_hash) VALUES (?, ?)", (username, hashed))
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False
    finally:
        conn.close()


def delete_user(user_id, current_username):
    conn = sqlite3.connect('loans.db')
    c = conn.cursor()
    c.execute("DELETE FROM users WHERE id = ? AND username != ? AND username != 'admin'", (user_id, current_username))
    conn.commit()
    conn.close()


def verify_login(username, password):
    conn = sqlite3.connect('loans.db')
    c = conn.cursor()
    c.execute("SELECT password_hash FROM users WHERE username = ?", (username,))
    result = c.fetchone()
    conn.close()
    if result:
        return bcrypt.checkpw(password.encode('utf-8'), result[0])
    return False


# ─── Loan Calculations ─────────────────────────────────────────────────────────
def months_overdue(loan_date_str, duration_months):
    try:
        start = datetime.strptime(loan_date_str, "%Y-%m-%d")
        due = start + timedelta(days=int(duration_months * 30.437))
        today = datetime.now()
        if today <= due:
            return 0
        delta_days = (today - due).days
        return delta_days // 30
    except:
        return 0


def calculate_loan_fields(amount, rate, duration, admin_fees, remitted, loan_date_str):
    interest = amount * (rate / 100) * duration
    overdue_months = months_overdue(loan_date_str, duration)
    penalty = amount * 0.10 * overdue_months

    provisional = amount + admin_fees + interest - remitted
    if provisional <= 0:
        penalty = 0.0

    total_add = admin_fees + interest + penalty
    g_total = amount + total_add
    balance = g_total - remitted

    return (
        round(interest, 2),
        round(penalty, 2),
        round(total_add, 2),
        round(g_total, 2),
        round(max(balance, 0), 2)
    )


# ─── Fancy Client PDF ──────────────────────────────────────────────────────────
def generate_fancy_pdf_single_client(row_or_df):
    pdf = FPDF(orientation='P', unit='mm', format='A4')
    pdf.add_page()

    pdf.set_fill_color(33, 150, 243)
    pdf.rect(0, 0, 210, 40, 'F')
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Arial", "B", 22)
    pdf.cell(0, 22, "LOAN STATEMENT", ln=1, align='C')
    pdf.set_font("Arial", "", 11)
    pdf.cell(0, 12, f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}", ln=1, align='C')

    pdf.ln(12)

    if isinstance(row_or_df, pd.DataFrame):
        if row_or_df.empty:
            pdf.set_text_color(200, 0, 0)
            pdf.set_font("Arial", "B", 14)
            pdf.cell(0, 12, "No loan record found.", ln=1, align='C')
            buf = BytesIO()
            pdf.output(buf)
            buf.seek(0)
            return buf
        row = row_or_df.iloc[0]
    else:
        row = row_or_df

    pdf.set_text_color(0, 0, 0)
    pdf.set_font("Arial", "B", 16)
    pdf.cell(0, 12, f"Client: {row['names']}", ln=1)
    pdf.set_font("Arial", "", 11)
    pdf.cell(0, 10, f"Disbursement Date: {row['date']}", ln=1)

    pdf.ln(10)

    pdf.set_fill_color(240, 248, 255)
    pdf.rect(10, pdf.get_y(), 190, 60, 'F')
    pdf.set_xy(15, pdf.get_y() + 6)

    pdf.set_font("Arial", "B", 12)
    pdf.cell(65, 9, "Principal Amount:", 0, 0)
    pdf.cell(0, 9, f"NGN {row['amount']:,.2f}", ln=1)

    pdf.cell(65, 9, "Total Interest:", 0, 0)
    pdf.cell(0, 9, f"NGN {row['interest']:,.2f}", ln=1)

    pdf.cell(65, 9, "Penalty Accumulated:", 0, 0)
    pdf.cell(0, 9, f"NGN {row['penalty_charged']:,.2f}", ln=1)

    pdf.cell(65, 9, "Grand Total Due:", 0, 0)
    pdf.cell(0, 9, f"NGN {row['g_total']:,.2f}", ln=1)

    pdf.set_font("Arial", "B", 13)
    pdf.set_text_color(220, 53, 69)
    pdf.cell(65, 10, "Outstanding Balance:", 0, 0)
    pdf.cell(0, 10, f"NGN {row['balance']:,.2f}", ln=1)

    pdf.set_text_color(0, 0, 0)
    pdf.ln(20)

    pdf.set_font("Arial", "B", 11)
    pdf.set_fill_color(245, 245, 245)
    headers = ["SN", "Date", "Int. Rate", "Duration", "Admin Fee", "Remitted", "Balance"]
    widths = [15, 30, 28, 25, 30, 30, 35]

    for i, h in enumerate(headers):
        pdf.cell(widths[i], 10, h, 1, 0, 'C', True)
    pdf.ln()

    pdf.set_font("Arial", "", 10)
    pdf.cell(widths[0], 10, str(row['sn']), 1, 0, 'C')
    pdf.cell(widths[1], 10, str(row['date']), 1, 0, 'C')
    pdf.cell(widths[2], 10, f"{row['int_rate']}%", 1, 0, 'C')
    pdf.cell(widths[3], 10, str(row['duration']), 1, 0, 'C')
    pdf.cell(widths[4], 10, f"NGN {row['admin_fees']:,.2f}", 1, 0, 'C')
    pdf.cell(widths[5], 10, f"NGN {row['amt_remitted']:,.2f}", 1, 0, 'C')
    pdf.cell(widths[6], 10, f"NGN {row['balance']:,.2f}", 1, 1, 'C')

    buf = BytesIO()
    pdf.output(buf)
    buf.seek(0)
    return buf


# ─── Profit & Loss PDF ─────────────────────────────────────────────────────────
def generate_profit_loss_pdf(pl_data, period_text):
    pdf = FPDF(orientation='P', unit='mm', format='A4')
    pdf.add_page()

    pdf.set_fill_color(0, 102, 204)
    pdf.rect(0, 0, 210, 35, 'F')
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Arial", "B", 20)
    pdf.cell(0, 18, "PROFIT & LOSS STATEMENT", ln=1, align='C')
    pdf.set_font("Arial", "", 12)
    pdf.cell(0, 10, f"Period: {period_text}", ln=1, align='C')
    pdf.cell(0, 8, f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}", ln=1, align='C')

    pdf.ln(12)
    pdf.set_text_color(0, 0, 0)

    # INCOME
    pdf.set_font("Arial", "B", 14)
    pdf.cell(0, 12, "INCOME (Revenue)", ln=1)
    pdf.set_font("Arial", "", 12)

    pdf.cell(140, 10, "Interest Income", border=1)
    pdf.cell(50, 10, f"NGN {pl_data['interest']:,.2f}", border=1, ln=1, align='R')

    pdf.cell(140, 10, "Admin / Processing Fees", border=1)
    pdf.cell(50, 10, f"NGN {pl_data['admin_fees']:,.2f}", border=1, ln=1, align='R')

    pdf.cell(140, 10, "Penalty Income", border=1)
    pdf.cell(50, 10, f"NGN {pl_data['penalty']:,.2f}", border=1, ln=1, align='R')

    for cat, amt in pl_data['other_income'].items():
        pdf.cell(140, 10, cat, border=1)
        pdf.cell(50, 10, f"NGN {amt:,.2f}", border=1, ln=1, align='R')

    pdf.set_font("Arial", "B", 13)
    pdf.cell(140, 12, "TOTAL REVENUE", border=1)
    pdf.cell(50, 12, f"NGN {pl_data['total_revenue']:,.2f}", border=1, ln=1, align='R')

    # EXPENSES
    pdf.ln(10)
    pdf.set_font("Arial", "B", 14)
    pdf.cell(0, 12, "OPERATING EXPENSES", ln=1)
    pdf.set_font("Arial", "", 12)

    for cat, amt in pl_data['expenses'].items():
        pdf.cell(140, 10, cat, border=1)
        pdf.cell(50, 10, f"NGN {amt:,.2f}", border=1, ln=1, align='R')

    pdf.set_font("Arial", "B", 13)
    pdf.cell(140, 12, "TOTAL EXPENSES", border=1)
    pdf.cell(50, 12, f"NGN {pl_data['total_expenses']:,.2f}", border=1, ln=1, align='R')

    # NET & CAPITAL
    pdf.ln(12)
    pdf.set_font("Arial", "B", 14)
    pdf.cell(0, 12, "NET RESULT", ln=1)

    pdf.set_font("Arial", "B", 15)
    net_op = pl_data['net_operating_profit']
    color = (0, 128, 0) if net_op >= 0 else (200, 0, 0)
    pdf.set_text_color(*color)
    pdf.cell(0, 12, f"Net Operating Profit / (Loss): NGN {net_op:,.2f}", ln=1, align='C')

    pdf.ln(8)
    pdf.set_text_color(0, 102, 204)
    pdf.set_font("Arial", "B", 14)
    pdf.cell(0, 12, f"Owner's Equity Contribution: NGN {pl_data['equity_contribution']:,.2f}", ln=1, align='C')

    pdf.ln(8)
    pdf.set_font("Arial", "B", 16)
    final = net_op + pl_data['equity_contribution']
    color = (0, 128, 0) if final >= 0 else (200, 0, 0)
    pdf.set_text_color(*color)
    pdf.cell(0, 15, f"Final Net Position: NGN {final:,.2f}", ln=1, align='C')

    buf = BytesIO()
    pdf.output(buf)
    buf.seek(0)
    return buf


# ─── App initialization ────────────────────────────────────────────────────────
init_db()

st.set_page_config(page_title="Loan Management", layout="wide", page_icon="💰")

st.markdown("""
<style>
    .main {background-color: #f9fafb;}
    div.stButton > button {background-color: #2563eb; color:white; border-radius:6px;}
    div.stButton > button:hover {background-color: #1d4ed8;}
</style>
""", unsafe_allow_html=True)


# Session state - separate authentication per restricted section
if 'general_auth' not in st.session_state:
    st.session_state.general_auth = False
if 'add_loan_auth' not in st.session_state:
    st.session_state.add_loan_auth = False
if 'edit_loan_auth' not in st.session_state:
    st.session_state.edit_loan_auth = False
if 'admin_auth' not in st.session_state:
    st.session_state.admin_auth = False

if 'current_user' not in st.session_state:
    st.session_state.current_user = None

if 'df' not in st.session_state:
    st.session_state.df = load_loans_df()
if 'page' not in st.session_state:
    st.session_state.page = "Dashboard"


# ─── Auth Helpers ──────────────────────────────────────────────────────────────
def general_login_form():
    st.sidebar.header("Admin Login (for Reports & Restricted Sections)")
    u = st.sidebar.text_input("Username")
    p = st.sidebar.text_input("Password", type="password")
    if st.sidebar.button("Login", type="primary"):
        if verify_login(u.strip(), p.strip()):
            st.session_state.general_auth = True
            st.session_state.current_user = u.strip()
            st.rerun()
        else:
            st.sidebar.error("Invalid credentials")


def section_login_form(section_name, session_key):
    st.header(f"Login Required - {section_name}")
    st.info("This section requires admin authentication.")
    col1, col2 = st.columns([3, 1])
    with col1:
        u = st.text_input("Username", key=f"u_{session_key}")
        p = st.text_input("Password", type="password", key=f"p_{session_key}")
        if st.button("Login to Access", type="primary", key=f"login_{session_key}"):
            if verify_login(u.strip(), p.strip()):
                st.session_state[session_key] = True
                st.session_state.current_user = u.strip()
                st.rerun()
            else:
                st.error("Invalid username or password")


def logout_button():
    if st.button("Logout", type="primary"):
        for key in list(st.session_state.keys()):
            if 'auth' in key or key == 'current_user':
                del st.session_state[key]
        st.rerun()


# ─── Sidebar ───────────────────────────────────────────────────────────────────
with st.sidebar:
    if st.session_state.general_auth:
        st.success(f"Logged in as: **{st.session_state.current_user}**")
        logout_button()

    st.header("Navigation")
    pages = {
        "Dashboard": "Dashboard",
        "View Records": "View Records",
        "Reports": "Reports"
    }
    if st.session_state.general_auth:
        pages.update({
            "Add Loan": "Add Loan",
            "Edit Loans": "Edit Loans",
            "Admin Controls": "Admin Controls"
        })

    st.session_state.page = pages[st.selectbox("Section", list(pages.keys()))]

    st.markdown("---")
    if st.button("Refresh Data"):
        st.session_state.df = load_loans_df()
        st.success("Data refreshed")
        st.rerun()


# ─── Main Content ──────────────────────────────────────────────────────────────
st.title("Loan Management System")

df = st.session_state.df.copy()

# Recalculate loan fields
if not df.empty:
    for i, row in df.iterrows():
        interest, penalty, total_add, g_total, balance = calculate_loan_fields(
            row['amount'], row['int_rate'], row['duration'],
            row['admin_fees'], row['amt_remitted'],
            row['date'].strftime("%Y-%m-%d") if pd.notnull(row['date']) else ""
        )
        df.at[i, 'interest']        = interest
        df.at[i, 'penalty_charged'] = penalty
        df.at[i, 'total']           = total_add
        df.at[i, 'g_total']         = g_total
        df.at[i, 'balance']         = balance
    st.session_state.df = df
    save_loans_df(df)


# ─── Page Routing ──────────────────────────────────────────────────────────────
if st.session_state.page == "Dashboard":
    if not df.empty:
        cols = st.columns(4)
        cols[0].metric("Total Principal", f"NGN {df['amount'].sum():,.0f}")
        cols[1].metric("Total Balance Due", f"NGN {df['balance'].sum():,.0f}")
        cols[2].metric("Total Interest Earned", f"NGN {df['interest'].sum():,.0f}")
        cols[3].metric("Total Paid", f"NGN {df['amt_remitted'].sum():,.0f}")

        st.subheader("Outstanding Balances")
        st.bar_chart(df.set_index('names')['balance'])
    else:
        st.info("No loans yet.")


elif st.session_state.page == "View Records":
    if not df.empty:
        search_name = st.text_input("Search by Client Name (optional)", "")
        filtered = df if not search_name.strip() else df[df['names'].str.contains(search_name.strip(), case=False, na=False)]

        st.dataframe(
            filtered.drop(columns=['id']).style.format(precision=0, thousands=","),
            use_container_width=True,
            hide_index=True,
            column_config={
                "date": st.column_config.TextColumn("Date", disabled=True),
                "sn": st.column_config.NumberColumn(disabled=True),
                "interest": st.column_config.NumberColumn(disabled=True),
                "penalty_charged": st.column_config.NumberColumn(disabled=True),
                "total": st.column_config.NumberColumn(disabled=True),
                "g_total": st.column_config.NumberColumn(disabled=True),
                "balance": st.column_config.NumberColumn(disabled=True),
            }
        )
    else:
        st.info("No records.")


elif st.session_state.page == "Reports":
    if st.session_state.general_auth:
        tab1, tab2 = st.tabs(["Client Loan Report", "Profit & Loss Statement"])

        with tab1:
            if not df.empty:
                st.subheader("Client Loan Report")

                client_names = ["All Clients"] + sorted(df['names'].unique().tolist())
                selected_client = st.selectbox("Select Client", client_names, key="client_select")

                if selected_client == "All Clients":
                    filtered = df
                    fname_suffix = "all_clients"
                else:
                    filtered = df[df['names'] == selected_client]
                    fname_suffix = selected_client.replace(" ", "_").lower()

                if filtered.empty:
                    st.warning("No record found.")
                else:
                    c1, c2 = st.columns(2)
                    today_str = datetime.now().strftime("%Y-%m-%d")
                    fname = f"loan_report_{fname_suffix}_{today_str}"

                    with c1:
                        csv_data = filtered.drop(columns=['id']).to_csv(index=False).encode('utf-8')
                        st.download_button("Download CSV", csv_data, f"{fname}.csv", "text/csv")

                    with c2:
                        pdf_buf = generate_fancy_pdf_single_client(filtered) if selected_client != "All Clients" else BytesIO()
                        if selected_client == "All Clients":
                            st.info("PDF export for all clients not implemented in this version.")
                        else:
                            st.download_button("Download PDF", pdf_buf, f"{fname}.pdf", "application/pdf")

                    st.markdown("**Preview:**")
                    st.dataframe(filtered.drop(columns=['id']).style.format(precision=0, thousands=","), use_container_width=True)
            else:
                st.info("No data available.")

        with tab2:
            if not df.empty:
                st.subheader("Profit & Loss Statement")

                period_options = ["All Time", "This Year", "Last 12 Months", "Custom Range"]
                period = st.selectbox("Select Reporting Period", period_options)

                start_date = None
                end_date = datetime.now()

                if period == "This Year":
                    start_date = datetime(end_date.year, 1, 1)
                elif period == "Last 12 Months":
                    start_date = end_date - timedelta(days=365)
                elif period == "Custom Range":
                    col1, col2 = st.columns(2)
                    start_date = col1.date_input("From Date", value=end_date - timedelta(days=365))
                    end_date = col2.date_input("To Date", value=end_date)

                if start_date:
                    start_date = pd.to_datetime(start_date)
                    end_date = pd.to_datetime(end_date)
                    loans_filtered = df[(df['date'] >= start_date) & (df['date'] <= end_date)]
                    expenses_filtered = load_expenses_df()
                    expenses_filtered = expenses_filtered[(expenses_filtered['date'] >= start_date) & (expenses_filtered['date'] <= end_date)]
                    income_filtered = load_other_income_df()
                    income_filtered = income_filtered[(income_filtered['date'] >= start_date) & (income_filtered['date'] <= end_date)]
                else:
                    loans_filtered = df
                    expenses_filtered = load_expenses_df()
                    income_filtered = load_other_income_df()

                # Revenue
                revenue = {
                    'interest': loans_filtered['interest'].sum(),
                    'admin_fees': loans_filtered['admin_fees'].sum(),
                    'penalty': loans_filtered['penalty_charged'].sum(),
                }

                other_income_grouped = income_filtered.groupby('category')['amount'].sum().to_dict()
                total_other_income = sum(other_income_grouped.values())

                total_revenue = revenue['interest'] + revenue['admin_fees'] + revenue['penalty'] + total_other_income

                # Expenses
                expenses_grouped = expenses_filtered[expenses_filtered['category'] != "Owner's Equity Contribution"].groupby('category')['amount'].sum().to_dict()
                total_expenses = sum(expenses_grouped.values())

                # Equity
                equity_df = expenses_filtered[expenses_filtered['category'] == "Owner's Equity Contribution"]
                equity_contribution = equity_df['amount'].sum() if not equity_df.empty else 0.0

                # Net
                net_operating = total_revenue - total_expenses
                final_position = net_operating + equity_contribution

                # Display
                st.markdown("### Financial Summary")
                cols = st.columns(4)
                cols[0].metric("Total Revenue", f"NGN {total_revenue:,.2f}")
                cols[1].metric("Total Expenses", f"NGN {total_expenses:,.2f}")
                cols[2].metric("Net Operating Profit", f"NGN {net_operating:,.2f}", delta_color="normal")
                cols[3].metric("Capital Introduced", f"NGN {equity_contribution:,.2f}")

                st.markdown(f"**Final Net Position: NGN {final_position:,.2f}**")

                # Add Other Income
                with st.expander("Add New Income Source"):
                    with st.form("add_other_income"):
                        inc_category = st.selectbox("Income Category", [
                            "Other Income", "Loan Recovery Fees", "Consultancy Income",
                            "Investment Income", "Custom"
                        ])
                        if inc_category == "Custom":
                            inc_category = st.text_input("Custom Income Category Name")

                        inc_amount = st.number_input("Amount (NGN)", min_value=0.0, step=1000.0, format="%.2f")
                        inc_date = st.date_input("Date", datetime.today())
                        inc_desc = st.text_input("Description (optional)")

                        submitted_inc = st.form_submit_button("Record Income")

                        if submitted_inc and inc_category and inc_amount > 0:
                            save_other_income(inc_category, inc_amount, inc_date.strftime("%Y-%m-%d"), inc_desc)
                            st.success("Income recorded")
                            st.rerun()

                # Add Expense / Equity
                with st.expander("Add Expense or Capital Contribution"):
                    with st.form("add_expense"):
                        exp_category = st.selectbox("Category", [
                            "Allowances", "Social Support", "Administrative Expenses",
                            "Owner's Equity Contribution", "Other"
                        ])
                        if exp_category == "Other":
                            exp_category = st.text_input("Custom Expense Category Name")

                        exp_amount = st.number_input("Amount (NGN)", min_value=-1000000000.0, max_value=1000000000.0, step=1000.0, format="%.2f")
                        exp_date = st.date_input("Date", datetime.today())
                        exp_desc = st.text_input("Description (optional)")

                        submitted_exp = st.form_submit_button("Record")

                        if submitted_exp and exp_category:
                            save_expense(exp_category, exp_amount, exp_date.strftime("%Y-%m-%d"), exp_desc)
                            st.success("Recorded")
                            st.rerun()

                # Export
                pl_data = {
                    'interest': revenue['interest'],
                    'admin_fees': revenue['admin_fees'],
                    'penalty': revenue['penalty'],
                    'other_income': other_income_grouped,
                    'total_revenue': total_revenue,
                    'expenses': expenses_grouped,
                    'total_expenses': total_expenses,
                    'equity_contribution': equity_contribution,
                    'net_operating_profit': net_operating,
                    'final_position': final_position
                }

                c1, c2 = st.columns(2)
                today_str = datetime.now().strftime("%Y-%m-%d")
                fname_pl = f"profit_loss_{period.lower().replace(' ','_')}_{today_str}"

                with c1:
                    pl_flat = {
                        'Period': period,
                        'Total Revenue': total_revenue,
                        'Total Expenses': total_expenses,
                        'Net Operating Profit': net_operating,
                        'Owner Equity Contribution': equity_contribution,
                        'Final Net Position': final_position
                    }
                    pl_flat.update({f"Income - {k}": v for k,v in other_income_grouped.items()})
                    pl_flat.update({f"Expense - {k}": v for k,v in expenses_grouped.items()})
                    pl_df = pd.DataFrame([pl_flat])
                    csv_pl = pl_df.to_csv(index=False).encode('utf-8')
                    st.download_button("Download CSV", csv_pl, f"{fname_pl}.csv", "text/csv")

                with c2:
                    pdf_pl = generate_profit_loss_pdf(pl_data, period)
                    st.download_button("Download PDF", pdf_pl, f"{fname_pl}.pdf", "application/pdf")

                st.markdown("**Transactions Preview**")
                st.dataframe(loans_filtered.drop(columns=['id']).style.format(precision=0, thousands=","), use_container_width=True)

                col_exp1, col_exp2 = st.columns(2)
                with col_exp1:
                    if not expenses_filtered.empty:
                        st.markdown("**Expense Details**")
                        st.dataframe(expenses_filtered.style.format(precision=2, thousands=","), use_container_width=True)
                with col_exp2:
                    if not income_filtered.empty:
                        st.markdown("**Other Income Details**")
                        st.dataframe(income_filtered.style.format(precision=2, thousands=","), use_container_width=True)
            else:
                st.info("No data for P&L.")
    else:
        general_login_form()


elif st.session_state.page == "Add Loan":
    if st.session_state.add_loan_auth:
        st.header("New Loan")
        with st.form("new_loan"):
            col1, col2 = st.columns(2)
            with col1:
                name = st.text_input("Client Name *")
                disp_date = st.date_input("Disbursement Date", datetime.today())
                principal = st.number_input("Principal (NGN)", min_value=1000.0, step=5000.0, format="%.0f")
            with col2:
                rate_pct = st.number_input("Monthly Interest %", min_value=0.0, step=0.5, value=5.0)
                months = st.number_input("Duration (months)", min_value=1, step=1, value=3)
                admin_fee = st.number_input("Admin Fee (NGN)", min_value=0.0, step=1000.0, format="%.0f")
                already_paid = st.number_input("Already Paid (NGN)", min_value=0.0, step=5000.0, format="%.0f")

            if st.form_submit_button("Save Loan", type="primary"):
                if name.strip() and principal > 0:
                    i_val, p_val, t_val, gt_val, b_val = calculate_loan_fields(
                        principal, rate_pct, months, admin_fee, already_paid,
                        disp_date.strftime("%Y-%m-%d")
                    )
                    sn_next = int(df['sn'].max() if not df.empty else 0) + 1
                    new = pd.DataFrame([{
                        'sn': sn_next, 'names': name.strip(), 'date': disp_date.strftime("%Y-%m-%d"),
                        'amount': principal, 'int_rate': rate_pct, 'duration': months,
                        'admin_fees': admin_fee, 'interest': i_val, 'penalty_charged': p_val,
                        'total': t_val, 'g_total': gt_val, 'amt_remitted': already_paid, 'balance': b_val
                    }])
                    st.session_state.df = pd.concat([df, new], ignore_index=True)
                    save_loans_df(st.session_state.df)
                    st.success("Loan saved")
                    st.rerun()
                else:
                    st.error("Name and principal required")
    else:
        section_login_form("Add Loan", 'add_loan_auth')


elif st.session_state.page == "Edit Loans":
    if st.session_state.edit_loan_auth:
        st.header("Edit Loans")
        if not df.empty:
            edited = st.data_editor(
                df.drop(columns=['id']),
                num_rows="dynamic",
                use_container_width=True,
                column_config={
                    "sn": st.column_config.NumberColumn(disabled=True),
                    "date": st.column_config.TextColumn("Date", disabled=True),
                    "interest": st.column_config.NumberColumn(disabled=True),
                    "penalty_charged": st.column_config.NumberColumn(disabled=True),
                    "total": st.column_config.NumberColumn(disabled=True),
                    "g_total": st.column_config.NumberColumn(disabled=True),
                    "balance": st.column_config.NumberColumn(disabled=True),
                }
            )

            if st.button("Recalculate & Save", type="primary"):
                for idx, row in edited.iterrows():
                    i_val, p_val, t_val, gt_val, b_val = calculate_loan_fields(
                        row['amount'], row['int_rate'], row['duration'],
                        row['admin_fees'], row['amt_remitted'], row['date'].strftime("%Y-%m-%d")
                    )
                    edited.at[idx, 'interest']        = i_val
                    edited.at[idx, 'penalty_charged'] = p_val
                    edited.at[idx, 'total']           = t_val
                    edited.at[idx, 'g_total']         = gt_val
                    edited.at[idx, 'balance']         = b_val

                edited.insert(0, 'id', df['id'] if 'id' in df else range(len(edited)))
                st.session_state.df = edited
                save_loans_df(edited)
                st.success("Changes saved")
                st.rerun()
        else:
            st.info("No loans to edit.")
    else:
        section_login_form("Edit Loans", 'edit_loan_auth')


elif st.session_state.page == "Admin Controls":
    if st.session_state.admin_auth:
        st.header("Admin Controls")
        st.subheader("Manage Users")

        col1, col2 = st.columns(2)

        with col1:
            st.subheader("Create New Admin User")
            with st.form("new_user"):
                new_username = st.text_input("New Username")
                new_password = st.text_input("New Password", type="password")
                submitted = st.form_submit_button("Create User")

                if submitted:
                    if new_username.strip() and new_password.strip():
                        if add_new_user(new_username.strip(), new_password.strip()):
                            st.success(f"User '{new_username}' created successfully")
                        else:
                            st.error("Username already exists")
                    else:
                        st.error("Both fields required")

        with col2:
            st.subheader("Existing Users")
            users = load_users_df()
            if not users.empty:
                for _, user in users.iterrows():
                    col_a, col_b = st.columns([4, 1])
                    col_a.write(f"**{user['username']}** (created {user['created_at'][:10]})")
                    if user['username'] != st.session_state.get('current_user') and st.button("Delete", key=f"del_{user['id']}"):
                        delete_user(user['id'], st.session_state.current_user)
                        st.success(f"User {user['username']} deleted")
                        st.rerun()
            else:
                st.info("No additional users yet (only default admin)")

        st.markdown("---")
        st.warning("Irreversible action")
        if st.button("RESET ALL LOAN DATA", type="primary"):
            st.session_state.df = pd.DataFrame(columns=st.session_state.df.columns)
            save_loans_df(st.session_state.df)
            st.success("Loan database cleared")
            st.rerun()
    else:
        section_login_form("Admin Controls", 'admin_auth')


# Footer
st.markdown("---")
st.caption("Loan Management • Section-Level Authentication • Full P&L with Dynamic Income & Expenses")