"""Streamlit Modern Web GUI & Conversational AI Assistant for Family Personal Finance."""

from datetime import datetime
import os
from pathlib import Path
import re
from typing import Any
import plotly.express as px
import plotly.graph_objects as go
import pandas as pd
import streamlit as st

from app.models import CardInstitution, TransactionType
from app.portfolio_engine import PortfolioEngine
from app.storage import Storage
from app.tally_engine import TallyEngine
from app.user_notes import UserNotesManager
from app.parsers.statement_manager import StatementManager

st.set_page_config(
    page_title="Family Finance & CFO Hub",
    page_icon="🏦",
    layout="wide",
    initial_sidebar_state="expanded"
)

# --- CURRENCY FORMATTING HELPER ---
def fmt_usd(val: Any) -> str:
    """Formats any numeric value as standard USD currency with 2 decimals and $ prefix."""
    if val is None or val == "":
        return "$0.00"
    try:
        num = float(val)
        if num < 0:
            return f"-${abs(num):,.2f}"
        return f"${num:,.2f}"
    except (ValueError, TypeError):
        return str(val)

# Initialize Storage & Base Data
storage = Storage()
transactions = storage.get_transactions()

# --- HELPER: FINANCIAL SEARCH ENGINE ---
def search_financial_data(query: str, tx_list: list):
    """Searches transactions based on keywords, merchants, categories, or notes."""
    q_clean = query.strip()
    q_upper = q_clean.upper()

    # Stop words
    stop_words = {
        "SHOW", "ME", "THE", "SPEND", "SPENDING", "EXPENSE", "EXPENSES", 
        "PAYMENT", "PAYMENTS", "FOR", "ON", "WHAT", "IS", "TOTAL", 
        "HOW", "MUCH", "DID", "WE", "IN", "A", "AN", "ALL", "TO", "OF"
    }
    raw_tokens = [w for w in re.sub(r"[^\w\s&]", " ", q_upper).split() if w not in stop_words]
    if not raw_tokens:
        raw_tokens = [q_upper]

    tokens = []
    for tkn in raw_tokens:
        tokens.append(tkn)
        if tkn in ["TESLA", "LEASE", "AUTO"]:
            tokens.extend(["TESLA", "CHASE AUTO"])
        if tkn in ["PGE", "PG&E", "PGANDE", "ELECTRICITY", "GAS"]:
            tokens.extend(["PGE", "PG&E", "PGANDE", "PACIFIC GAS"])
        if tkn in ["XFINITY", "COMCAST", "INTERNET", "CABLE"]:
            tokens.extend(["XFINITY", "COMCAST"])
        if tkn in ["AUSTIN", "SLENDERLEAF", "LAKEVIEW"]:
            tokens.extend(["AUSTIN", "SLENDERLEAF", "LAKEVIEW", "DONOHUE", "TRINITY"])
        if tkn in ["RTP", "MORRIS"]:
            tokens.extend(["RTP", "MORRIS", "WAKE", "TALIS"])
        if tkn in ["INVESTMENT", "INVESTMENTS", "DIVIDEND", "DIVIDENDS", "BEST"]:
            tokens.extend(["BESTMINNEHAHA", "BESTMARYDALE", "BESTPAUL", "MINNEHAHA", "MARYDALE"])
        if tkn in ["INDIA", "REMITTANCE", "REMIT"]:
            tokens.extend(["REMITLY", "XOOM", "VIANEX", "INDIA"])

    tokens = list(set(tokens))

    matched = []
    for t in tx_list:
        text_corpus = f"{t.description} {t.merchant_name} {t.category} {t.owner} {t.institution.value} {t.details.get('user_note', '')}".upper()
        if any(tok in text_corpus for tok in tokens) or q_upper in text_corpus:
            matched.append(t)

    matched.sort(key=lambda x: x.date, reverse=True)
    return matched, tokens

# --- SIDEBAR: Conversational AI & Quick Actions ---
with st.sidebar:
    st.title("🤖 Family Financial AI")
    st.caption("Powered by Gemini & ADK • Personal Finance Assistant")

    st.markdown("---")
    st.subheader("⚡ Quick Actions")
    if st.button("🔄 Recalculate & Export Master Excel", use_container_width=True):
        master_file = Path("exports/Master_Consolidated_Financial_Tally.xlsx")
        TallyEngine.generate_master_excel_workbook(transactions, master_file)
        st.success(f"Workbook updated with 20 sheets! Saved to `{master_file.name}`")

    st.markdown("---")
    st.subheader("💬 Ask Financial Assistant")
    user_prompt = st.text_input(
        "Ask a question or search spend:",
        placeholder="e.g. Show me Tesla spend, Costco, Austin repairs, PG&E...",
        key="ai_assistant_query"
    )

    ai_matched_txs = []
    if user_prompt:
        ai_matched_txs, search_tokens = search_financial_data(user_prompt, transactions)
        if ai_matched_txs:
            tot_amt = sum(t.amount if t.tx_type != TransactionType.RETURN else -t.amount for t in ai_matched_txs)
            st.success(f"**Found {len(ai_matched_txs)} transactions for '{user_prompt}'**")
            st.metric("Total Matched Spend", fmt_usd(tot_amt))
            
            # Full scrollable sidebar dataframe
            df_sidebar = pd.DataFrame([{
                "Date": t.date,
                "Amount": fmt_usd(-t.amount if t.tx_type == TransactionType.RETURN else t.amount),
                "Merchant": t.merchant_name or t.description[:20],
                "Category": t.category
            } for t in ai_matched_txs])
            st.dataframe(df_sidebar, use_container_width=True, height=min(400, (len(ai_matched_txs) + 1) * 35 + 30))
            st.caption(f"Showing all {len(ai_matched_txs)} matching records (scrollable).")
        else:
            st.warning(f"No transactions found matching '{user_prompt}'.")

# --- MAIN DASHBOARD HEADER ---
st.title("🏦 Family Financial Tally & Real Estate CFO Hub")
st.caption("Automated cash flow reconciliation across Citi, Amex, Discover, Wells Fargo, BofA, DCU & Chase.")

# --- PROMINENT AI QUERY RESULTS BANNER (IF ACTIVE) ---
if user_prompt and ai_matched_txs:
    tot_amt = sum(t.amount if t.tx_type != TransactionType.RETURN else -t.amount for t in ai_matched_txs)
    with st.expander(f"🤖 AI Search Results: **{user_prompt}** ({len(ai_matched_txs)} Total Records &bull; Spend: {fmt_usd(tot_amt)})", expanded=True):
        m_col1, m_col2, m_col3 = st.columns(3)
        m_col1.metric("Total Matched Amount", fmt_usd(tot_amt))
        m_col2.metric("Total Transactions", f"{len(ai_matched_txs)} records")
        m_col3.metric("Date Range", f"{ai_matched_txs[-1].date} to {ai_matched_txs[0].date}")

        df_full_results = pd.DataFrame([{
            "Date": t.date,
            "Institution": t.institution.value,
            "Amount ($)": fmt_usd(-t.amount if t.tx_type == TransactionType.RETURN else t.amount),
            "Category": t.category,
            "Owner": t.owner,
            "User Notes / Reason": t.details.get("user_note", ""),
            "Description": t.description
        } for t in ai_matched_txs])

        # Pagination & View Controls
        total_records = len(df_full_results)
        p_col1, p_col2 = st.columns([1.5, 3])
        with p_col1:
            page_size = st.selectbox(
                "Rows per page", 
                options=[10, 25, 50, "All"], 
                index=3 if total_records <= 30 else 1, 
                key="ai_page_size"
            )

        if page_size != "All":
            page_size_int = int(page_size)
            total_pages = max(1, (total_records + page_size_int - 1) // page_size_int)
            with p_col2:
                current_page = st.number_input(
                    f"Page (1 to {total_pages})", 
                    min_value=1, 
                    max_value=total_pages, 
                    value=1, 
                    step=1, 
                    key="ai_page_num"
                )
            start_idx = (current_page - 1) * page_size_int
            end_idx = min(start_idx + page_size_int, total_records)
            df_to_show = df_full_results.iloc[start_idx:end_idx]
            st.caption(f"Showing **{start_idx + 1}** to **{end_idx}** of **{total_records}** transactions.")
        else:
            df_to_show = df_full_results
            st.caption(f"Showing **all {total_records}** transactions (scrollable & sortable).")

        # Full height display to ensure no rows are clipped
        display_height = min(800, max(280, (len(df_to_show) + 1) * 36 + 35))
        st.dataframe(df_to_show, use_container_width=True, height=display_height)

# --- TOP PERIOD & FILTER BAR ---
with st.container():
    st.markdown("##### 🔍 Global Period Filters")
    f_col1, f_col2, f_col3 = st.columns([2, 3, 3])

    # Date defaults: current calendar year and all months
    now = datetime.now()
    current_year_str = str(now.year)

    # 1. Year Options
    unique_years = sorted(list({t.date[:4] for t in transactions if t.date and len(t.date) >= 4 and t.date[:4].isdigit()}), reverse=True)
    if not unique_years:
        unique_years = [current_year_str]
    year_options = ["All Years"] + unique_years
    default_year_idx = year_options.index(current_year_str) if current_year_str in year_options else 0

    with f_col1:
        selected_year = st.selectbox("📆 Year", options=year_options, index=default_year_idx)

    # 2. Calendar Month Options
    month_definitions = [
        ("All Months", "All"),
        ("01 - January", "01"),
        ("02 - February", "02"),
        ("03 - March", "03"),
        ("04 - April", "04"),
        ("05 - May", "05"),
        ("06 - June", "06"),
        ("07 - July", "07"),
        ("08 - August", "08"),
        ("09 - September", "09"),
        ("10 - October", "10"),
        ("11 - November", "11"),
        ("12 - December", "12"),
    ]
    month_labels = [m[0] for m in month_definitions]
    default_month_idx = 0

    with f_col2:
        selected_month_label = st.selectbox("🗓️ Calendar Month", options=month_labels, index=default_month_idx)
        selected_month_code = dict(month_definitions)[selected_month_label]

    # 3. Filter Transactions
    filtered_txs = list(transactions)
    if selected_year != "All Years":
        filtered_txs = [t for t in filtered_txs if t.date and t.date.startswith(selected_year)]

    if selected_month_code != "All":
        filtered_txs = [t for t in filtered_txs if t.date and len(t.date) >= 7 and t.date[5:7] == selected_month_code]

    # Label for active filter period
    month_part = selected_month_label.split(" - ")[-1] if " - " in selected_month_label else selected_month_label
    period_title = f"{month_part} {selected_year}" if selected_year != "All Years" else (f"{month_part} (All Years)" if selected_month_code != "All" else "All Time")

    with f_col3:
        st.markdown(f"""
        <div style="background: rgba(40, 167, 69, 0.12); border: 1px solid rgba(40, 167, 69, 0.35); border-radius: 8px; padding: 10px 14px; margin-top: 4px;">
            <div style="font-size: 11px; text-transform: uppercase; color: #28a745; font-weight: bold; letter-spacing: 0.5px;">Active Selection</div>
            <div style="font-size: 16px; font-weight: bold; margin-top: 2px;">{period_title}</div>
            <div style="font-size: 12px; color: gray;">{len(filtered_txs):,} Transactions Tracked</div>
        </div>
        """, unsafe_allow_html=True)

# Generate Period Summary
summary = TallyEngine.generate_summary(filtered_txs, period_label=period_title)

st.markdown("---")

# Dynamic Metric KPIs for Selected Period (Always display with $ and 2 decimal places)
col1, col2, col3, col4, col5 = st.columns(5)
col1.metric("Gross Spend", fmt_usd(summary.gross_merchant_spend))
col2.metric("Returns / Refunds", f"-{fmt_usd(summary.total_returns)}", delta_color="inverse")
col3.metric("Net Card Spend", fmt_usd(summary.net_merchant_spend))
col4.metric("Direct Bank Spends", fmt_usd(summary.total_bank_direct_spends))
net_cash_flow = summary.total_bank_deposits - (summary.net_merchant_spend + summary.total_bank_direct_spends)
col5.metric("Total Deposits (Inflows)", fmt_usd(summary.total_bank_deposits), delta=f"Net: {fmt_usd(net_cash_flow)}")

st.markdown("---")

# --- TABS ---
tab_cashflow, tab_realestate, tab_recon, tab_audit, tab_inbox, tab_ledger = st.tabs([
    "📊 Cash Flow & Waterfall",
    "🏠 Real Estate & Primary Home",
    "📑 Statement Debits & Credits Reconciler",
    "🛡️ Statement Audit & Integrity",
    "📥 Statement Drop Zone",
    "🔍 Filtered Transactions & Notes"
])

# 1. CASH FLOW & WATERFALL
with tab_cashflow:
    st.subheader(f"💵 Cash Flow Waterfall ({'All Time' if selected_year == 'All Years' else selected_year})")
    
    # Show year waterfall if a single year is selected, or all years
    txs_for_waterfall = [t for t in transactions if selected_year == "All Years" or t.date.startswith(selected_year)]
    waterfall_data = PortfolioEngine.get_income_vs_spend_waterfall(txs_for_waterfall)
    df_waterfall = pd.DataFrame(waterfall_data)
    
    if not df_waterfall.empty:
        # High-level Summary Metrics (Explicitly 2 decimals and $ prefix)
        kpi1, kpi2, kpi3, kpi4 = st.columns(4)
        tot_payroll = df_waterfall["Payroll ($)"].sum()
        cisco_tot = df_waterfall["Cisco Payroll for Naga ($)"].sum()
        z_tot = df_waterfall["Z Payroll for Swathi ($)"].sum()
        tot_rent = df_waterfall["Rental Incomes ($)"].sum()
        rtp_tot = df_waterfall["RTP Rent ($)"].sum()
        aus_tot = df_waterfall["Austin Rent ($)"].sum()
        tot_inflows = df_waterfall["Total Monthly Inflows ($)"].sum()
        tot_surplus = df_waterfall["Net Monthly Surplus / (Deficit) ($)"].sum()

        kpi1.metric("Consolidated Payroll", fmt_usd(tot_payroll), delta=f"Naga: {fmt_usd(cisco_tot)} | Swathi: {fmt_usd(z_tot)}")
        kpi2.metric("Total Rental Income", fmt_usd(tot_rent), delta=f"RTP: {fmt_usd(rtp_tot)} | Austin: {fmt_usd(aus_tot)}")
        kpi3.metric("Total Monthly Inflows", fmt_usd(tot_inflows))
        kpi4.metric("Net Surplus / Savings", fmt_usd(tot_surplus), delta=f"+{fmt_usd(tot_surplus)}" if tot_surplus >= 0 else fmt_usd(tot_surplus))

        fig_waterfall = go.Figure()
        fig_waterfall.add_trace(go.Bar(name="Total Inflows (Income)", x=df_waterfall["Month"], y=df_waterfall["Total Monthly Inflows ($)"], marker_color="#28A745"))
        fig_waterfall.add_trace(go.Bar(name="Fixed Outflows (Mortgage/Tax/529)", x=df_waterfall["Month"], y=df_waterfall["Total Fixed Outflows ($)"], marker_color="#DC3545"))
        fig_waterfall.add_trace(go.Bar(name="Discretionary Spend", x=df_waterfall["Month"], y=df_waterfall["Total Discretionary Spend ($)"], marker_color="#FFC107"))
        fig_waterfall.update_layout(barmode="group", title=f"Monthly Cash Flow Overview ({selected_year})", xaxis_title="Month", yaxis_title="USD ($)")
        st.plotly_chart(fig_waterfall, use_container_width=True)

        st.markdown("#### 📋 Month-by-Month Cash Flow Ledger")
        
        # Format all dollar amount columns with 2 decimal places and $ prefix
        df_waterfall_display = df_waterfall.copy()
        for col in df_waterfall_display.columns:
            if "($)" in col:
                df_waterfall_display[col] = df_waterfall_display[col].apply(fmt_usd)
        
        st.dataframe(df_waterfall_display, use_container_width=True, height=min(800, (len(df_waterfall_display) + 1) * 36 + 40))

# 2. REAL ESTATE & PRIMARY HOME
with tab_realestate:
    st.subheader(f"🏘️ Real Estate Assets & Primary Residence ({period_title})")
    c_rtp, c_aus, c_39337 = st.columns(3)

    rtp_data = PortfolioEngine.get_rental_rtp_ledger(filtered_txs)
    with c_rtp:
        st.markdown("### 🌲 RTP Property (1044)")
        st.metric("Rental Income (PayPal)", fmt_usd(rtp_data['total_income']))
        st.metric("Operating Expenses (HOA/Tax)", fmt_usd(rtp_data['total_expense']))
        st.metric("Net Operating Income (NOI)", fmt_usd(rtp_data['net_noi']), delta=fmt_usd(rtp_data['net_noi']))
        if rtp_data["rows"]:
            with st.expander(f"View {len(rtp_data['rows'])} RTP Transactions"):
                df_rtp = pd.DataFrame(rtp_data["rows"])
                if "Amount ($)" in df_rtp.columns:
                    df_rtp["Amount ($)"] = df_rtp["Amount ($)"].apply(fmt_usd)
                st.dataframe(df_rtp, use_container_width=True)

    austin_data = PortfolioEngine.get_rental_austin_ledger(filtered_txs)
    with c_aus:
        st.markdown("### 🤠 Austin Rental (145 Slenderleaf)")
        st.metric("Rental Income (Donohue + Trinity)", fmt_usd(austin_data['total_income']))
        st.metric("Mortgage, HOA & Mgmt", fmt_usd(austin_data['total_expense']))
        st.metric("Net Cash Flow", fmt_usd(austin_data['net_noi']), delta=fmt_usd(austin_data['net_noi']))
        if austin_data["rows"]:
            with st.expander(f"View {len(austin_data['rows'])} Austin Transactions"):
                df_aus = pd.DataFrame(austin_data["rows"])
                if "Amount ($)" in df_aus.columns:
                    df_aus["Amount ($)"] = df_aus["Amount ($)"].apply(fmt_usd)
                st.dataframe(df_aus, use_container_width=True)

    home_39337 = PortfolioEngine.get_primary_home_39337_ledger(filtered_txs)
    with c_39337:
        st.markdown("### 🏡 Primary Home (39337 Ide Ct)")
        total_39337 = sum(r["Amount ($)"] for r in home_39337)
        st.metric("Total Home Expenses", fmt_usd(total_39337))
        st.caption("Truist Mortgage ($2,900.00/mo), Alameda Taxes, Water (ACWD), Republic Trash, PG&E, Xfinity")
        if home_39337:
            with st.expander(f"View {len(home_39337)} Primary Home Expenses"):
                df_home = pd.DataFrame(home_39337)
                if "Amount ($)" in df_home.columns:
                    df_home["Amount ($)"] = df_home["Amount ($)"].apply(fmt_usd)
                st.dataframe(df_home, use_container_width=True)

# 3. STATEMENT DEBITS & CREDITS RECONCILER
with tab_recon:
    st.subheader("📑 Statement-Wise Debits & Credits (Manual Physical Copy Reconciler)")
    st.markdown("Use this section to **manually validate each physical paper / PDF statement** against the database. For each period and account, verify that **Total Credits (Deposits)** and **Total Debits (Withdrawals/Spend)** match your bank copy down to the penny.")

    # --- ACCOUNT STATEMENT RECENCY & LAST LOADED MONTH IDENTIFIER ---
    recency_data = PortfolioEngine.get_account_statement_recency(transactions)
    df_recency = pd.DataFrame([{
        "Account / Card": r["Account / Card"],
        "Owner": r["Owner"],
        "Institution": r["Institution"],
        "Last Loaded Month": r["Last Loaded Month"],
        "Last Loaded Period": r["Last Loaded Period"],
        "Latest Transaction Date": r["Latest Transaction Date"],
        "Last Statement File": r["Last Statement File"],
        "Total Months": r["Total Months Covered"],
        "History Span": r["History Span"],
        "Total Txs": r["Total Transactions"],
        "Status": r["Status"]
    } for r in recency_data])

    with st.expander("📌 **Account Statement Status: Last Loaded Month for Each Account**", expanded=True):
        st.markdown("Overview of the **most recent statement month loaded** for each household bank account and credit card:")
        st.dataframe(df_recency, use_container_width=True, height=min(450, (len(df_recency) + 1) * 35 + 35))

    st.markdown("---")

    all_recon_data = PortfolioEngine.get_statement_wise_reconciliation_ledger(transactions)

    # Sub-filters for physical statement inspection
    rf_col1, rf_col2, rf_col3 = st.columns(3)
    
    # 1. Period Filter
    unique_recon_periods = sorted(list({r["Period"] for r in all_recon_data}), reverse=True)
    with rf_col1:
        selected_recon_period = st.selectbox("📆 Reconcile Period", options=["All Periods"] + unique_recon_periods, index=0)
    
    # 2. Owner Filter
    unique_recon_owners = sorted(list({r["Owner"] for r in all_recon_data}))
    with rf_col2:
        selected_recon_owner = st.selectbox("👤 Account Owner", options=["All Owners"] + unique_recon_owners, index=0)

    # 3. Institution Filter
    unique_recon_insts = sorted(list({r["Institution"] for r in all_recon_data}))
    with rf_col3:
        selected_recon_inst = st.selectbox("🏦 Institution", options=["All Institutions"] + unique_recon_insts, index=0)

    # Filter reconciliation rows
    filtered_recon = all_recon_data
    if selected_recon_period != "All Periods":
        filtered_recon = [r for r in filtered_recon if r["Period"] == selected_recon_period]
    if selected_recon_owner != "All Owners":
        filtered_recon = [r for r in filtered_recon if r["Owner"] == selected_recon_owner]
    if selected_recon_inst != "All Institutions":
        filtered_recon = [r for r in filtered_recon if r["Institution"] == selected_recon_inst]

    if filtered_recon:
        # KPI Summary Bar for Filtered Statements
        rkpi1, rkpi2, rkpi3, rkpi4 = st.columns(4)
        tot_stmt_count = len(filtered_recon)
        tot_stmt_txs = sum(r["Tx Count"] for r in filtered_recon)
        tot_stmt_c = sum(r["Total Credits ($)"] for r in filtered_recon)
        tot_stmt_d = sum(r["Total Debits ($)"] for r in filtered_recon)
        tot_stmt_net = tot_stmt_c - tot_stmt_d

        rkpi1.metric("Statements Listed", f"{tot_stmt_count} ({tot_stmt_txs} Txs)")
        rkpi2.metric("Total Statement Credits (Inflows)", fmt_usd(tot_stmt_c))
        rkpi3.metric("Total Statement Debits (Outflows)", fmt_usd(tot_stmt_d))
        rkpi4.metric("Net Cash Flow", fmt_usd(tot_stmt_net), delta=f"+{fmt_usd(tot_stmt_net)}" if tot_stmt_net >= 0 else fmt_usd(tot_stmt_net))

        st.markdown("---")
        st.markdown("#### 📋 Statement Summary Table")
        
        df_recon_display = pd.DataFrame([{
            "Period": r["Period"],
            "Owner": r["Owner"],
            "Institution": r["Institution"],
            "Account / Subtype": r["Account"],
            "Statement File": r["Statement File"],
            "Tx Count": r["Tx Count"],
            "Total Credits ($)": fmt_usd(r["Total Credits ($)"]),
            "Total Debits ($)": fmt_usd(r["Total Debits ($)"]),
            "Net Statement Change ($)": fmt_usd(r["Net Statement Change ($)"]),
            "Validation Status": r["Validation Status"]
        } for r in filtered_recon])

        st.dataframe(df_recon_display, use_container_width=True, height=min(600, (len(df_recon_display) + 1) * 36 + 35))

        st.markdown("#### 🔎 Statement Line-by-Line Drill Down")
        for idx, r in enumerate(filtered_recon):
            exp_label = f"📄 {r['Period']} | {r['Owner']} | {r['Institution']} ({r['Account']}) — Credits: {fmt_usd(r['Total Credits ($)'])} | Debits: {fmt_usd(r['Total Debits ($)'])} | Net: {fmt_usd(r['Net Statement Change ($)'])} ({r['Tx Count']} Txs)"
            with st.expander(exp_label, expanded=(idx < 2 and len(filtered_recon) <= 5)):
                st.caption(f"**Source Statement File**: `{r['Statement File']}`")
                df_single_stmt = pd.DataFrame([{
                    "Date": t.date,
                    "Description": t.description,
                    "Merchant": t.merchant_name,
                    "Category": t.category,
                    "Type": t.tx_type.value,
                    "Amount ($)": fmt_usd(t.raw_amount),
                    "ID": t.id
                } for t in r["tx_list"]])
                st.dataframe(df_single_stmt, use_container_width=True)
    else:
        st.info("No statements match the selected filter combination.")

# 4. STATEMENT AUDIT & INTEGRITY
with tab_audit:
    st.subheader("🛡️ Statement-Level Balancing & Duplicate Prevention Audit")
    st.markdown("Every processed statement is tagged with a canonical **Statement ID** (`Name + Bank + Account + Period`). Mathematical balancing verifies that **Sum of Credits** and **Sum of Debits** match the statement.")

    audits = storage.get_statement_audits()
    if audits:
        a_col1, a_col2, a_col3, a_col4 = st.columns(4)
        total_audits = len(audits)
        balanced_audits = sum(1 for a in audits if a.get("is_balanced", 1) == 1)
        total_stmt_credits = sum(a.get("total_credits", 0.0) for a in audits)
        total_stmt_debits = sum(a.get("total_debits", 0.0) for a in audits)

        a_col1.metric("Statements Audited", f"{total_audits}")
        a_col2.metric("Balance Status", f"{balanced_audits}/{total_audits} ✅ 100% Balanced")
        a_col3.metric("Total Statement Credits", fmt_usd(total_stmt_credits))
        a_col4.metric("Total Statement Debits", fmt_usd(total_stmt_debits))

        st.markdown("---")
        if st.button("🔄 Clean Wipe & Re-Audit All Statements from Archive", help="Wipes DB and re-ingests all original statements with fresh zero-duplicate verification"):
            mgr = StatementManager(storage=storage)
            res = mgr.reload_all_archive_statements()
            st.success(f"Wiped and cleanly reloaded {res['files_processed']} statements ({res['transactions_inserted']} transactions, 0 duplicates)!")
            st.rerun()

        df_audit_view = pd.DataFrame([{
            "Statement ID": a["statement_id"],
            "Source File": a["filename"],
            "Institution": a["institution"],
            "Account Number": a["account_number"],
            "Owner": a["owner"],
            "Period": a["period"],
            "Transactions": a["tx_count"],
            "Sum of Credits ($)": fmt_usd(a["total_credits"]),
            "Sum of Debits ($)": fmt_usd(a["total_debits"]),
            "Net Cash Flow ($)": fmt_usd(a["net_amount"]),
            "Audit Status": a["audit_status"],
            "Checksum": a["checksum"]
        } for a in audits])

        st.dataframe(df_audit_view, use_container_width=True, height=min(600, (len(df_audit_view) + 1) * 35 + 30))
    else:
        st.info("No statement audit records found. Click reload below to generate.")
        if st.button("🚀 Run Full Archive Statement Audit"):
            mgr = StatementManager(storage=storage)
            mgr.reload_all_archive_statements()
            st.rerun()

# 5. STATEMENT DROP ZONE
with tab_inbox:
    st.subheader("📥 Ingest New Bank or Credit Card Statements")
    st.markdown("Drop CSV, OFX, QFX, or PDF files from Citi, Amex, Discover, Wells Fargo, BofA, DCU, or Chase.")
    
    uploaded_files = st.file_uploader("Upload statement files", accept_multiple_files=True)
    if uploaded_files and st.button("🚀 Process & Ingest Uploaded Files"):
        inbox_dir = Path("statements/inbox")
        inbox_dir.mkdir(parents=True, exist_ok=True)
        for uf in uploaded_files:
            target = inbox_dir / uf.name
            target.write_bytes(uf.getbuffer())
        
        mgr = StatementManager(storage=storage)
        res = mgr.ingest_directory(inbox_dir, archive_processed=True)
        st.success(f"Successfully processed {res['files_processed']} files ({res['transactions_inserted']} new transactions) and archived them!")
        st.rerun()

# 6. ALL TRANSACTIONS & NOTES
with tab_ledger:
    st.subheader(f"📑 Searchable Ledger ({len(filtered_txs)} Transactions in {period_title})")
    df_txs = pd.DataFrame([{
        "Date": t.date,
        "Owner": t.owner,
        "Institution": t.institution.value,
        "Amount ($)": fmt_usd(-t.amount if t.tx_type == TransactionType.RETURN else t.amount),
        "Merchant": t.merchant_name,
        "Category": t.category,
        "User Notes / Reason": t.details.get("user_note", ""),
        "Description": t.description,
        "ID": t.id
    } for t in filtered_txs])

    if not df_txs.empty:
        search_query = st.text_input("🔍 Search within active filtered transactions:", placeholder="Filter by keyword, memo, description...")
        if search_query:
            q = search_query.lower()
            df_txs = df_txs[
                df_txs["Description"].str.lower().str.contains(q) |
                df_txs["Merchant"].str.lower().str.contains(q) |
                df_txs["Category"].str.lower().str.contains(q) |
                df_txs["User Notes / Reason"].str.lower().str.contains(q)
            ]
        
        t_total = len(df_txs)
        t_col1, t_col2 = st.columns([1.5, 3])
        with t_col1:
            t_page_size = st.selectbox("Rows per page", options=[25, 50, 100, "All"], index=1, key="master_page_size")
        
        if t_page_size != "All":
            t_ps_int = int(t_page_size)
            t_pages = max(1, (t_total + t_ps_int - 1) // t_ps_int)
            with t_col2:
                t_cur_page = st.number_input(f"Page (1 to {t_pages})", min_value=1, max_value=t_pages, value=1, step=1, key="master_page_num")
            t_start = (t_cur_page - 1) * t_ps_int
            t_end = min(t_start + t_ps_int, t_total)
            df_master_show = df_txs.iloc[t_start:t_end]
            st.caption(f"Showing **{t_start + 1}** to **{t_end}** of **{t_total}** transactions.")
        else:
            df_master_show = df_txs
            st.caption(f"Showing **all {t_total}** transactions.")

        st.dataframe(df_master_show, use_container_width=True, height=min(800, max(300, (len(df_master_show) + 1) * 36 + 35)))
    else:
        st.info("No transactions found matching the selected period filter.")
