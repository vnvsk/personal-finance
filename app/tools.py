"""ADK Tools for personal finance data ingestion, tallying, reconciliation, 17-sheet master workbook, user notes, and Google Sheets sync."""

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.models import CardInstitution, TallySummary, Transaction, TransactionType
from app.ownership import OwnershipResolver
from app.parsers.statement_manager import StatementManager
from app.portfolio_engine import PortfolioEngine
from app.storage import Storage
from app.tally_engine import TallyEngine
from app.user_notes import UserNotesManager
from app.google_sheets_sync import GoogleSheetsSync

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
EXPORTS_DIR = Path(__file__).resolve().parent.parent / "exports"
STATEMENTS_DIR = Path(__file__).resolve().parent.parent / "statements"

storage = Storage()
statement_manager = StatementManager(storage=storage)


def ingest_statements(
    directory_path: str = "",
    file_path: str = "",
    archive_processed: bool = True
) -> str:
    """Ingests credit card and bank checking/savings statements (CSV, OFX, QFX, PDF) from a directory or single file."""
    if file_path:
        target = Path(file_path)
        if not target.exists():
            return f"Error: File '{file_path}' does not exist."
        account, txs = statement_manager.ingest_file(target)
        if not account or not txs:
            return f"No transactions could be parsed from '{target.name}'."
        return f"Successfully ingested {len(txs)} transactions for {account.institution.value} ({account.name}) from `{target.name}`."

    target_dir = Path(directory_path) if directory_path else STATEMENTS_DIR / "inbox"
    if not target_dir.exists():
        return f"Inbox directory '{target_dir}' does not exist."

    stats = statement_manager.ingest_directory(target_dir, archive_processed=archive_processed)

    master_file = EXPORTS_DIR / "Master_Consolidated_Financial_Tally.xlsx"
    TallyEngine.generate_master_excel_workbook(storage.get_transactions(), master_file)

    lines = [
        "## 📥 Statement Ingestion & Archiving Summary",
        f"- **Directory Scanned**: `{target_dir}`",
        f"- **Files Processed**: `{stats.get('files_processed', 0)}`",
        f"- **Files Previously Ingested**: `{stats.get('files_previously_ingested', 0)}`",
        f"- **Total Transactions Inserted**: `{stats.get('transactions_inserted', 0)}`",
        f"- **Transactions Skipped (Duplicate)**: `{stats.get('duplicates_skipped', 0)}`",
        f"- **Archived Directory**: `statements/archive/` ({stats.get('files_archived', 0)} files moved)",
        f"- **Master 17-Sheet Excel Updated**: `{master_file}`\n",
        "### 📑 Processed Statements Detail",
        "| File Name | Institution | Account Name | Transactions | Date Range | Status |",
        "| :--- | :--- | :--- | :--- | :--- | :--- |"
    ]

    for d in stats.get("details", []):
        date_range = f"{d.get('first_date', '')} to {d.get('last_date', '')}" if d.get('first_date') else "—"
        tx_count = d.get("total_txs", d.get("transactions_count", d.get("inserted", 0)))
        status_val = d.get("status", "success" if not d.get("is_previously_processed") else "already ingested")
        stat_label = "✅ Ingested & Archived" if status_val == "success" else f"⚠️ {status_val}"
        lines.append(
            f"| `{d['filename']}` | {d.get('institution', '—')} | {d.get('account_name', '—')} | "
            f"{tx_count} | {date_range} | {stat_label} |"
        )

    return "\n".join(lines)


def list_ingested_statements() -> str:
    """Lists all stored credit card accounts, bank accounts, and processed files from SQLite registry."""
    accounts = storage.get_accounts()
    processed_files = storage.get_all_processed_files()

    lines = ["## 💳 Registered Accounts & Statements\n"]
    if accounts:
        lines.append("### 🏦 Accounts")
        lines.append("| Institution | Account Name | Last 4 | Subtype | Currency | Current Balance | Limit |")
        lines.append("| :--- | :--- | :--- | :--- | :--- | :--- | :--- |")
        for acc in accounts:
            cur_bal = f"${acc.balance_current:,.2f}" if acc.balance_current is not None else "—"
            lim = f"${acc.balance_limit:,.2f}" if acc.balance_limit is not None else "—"
            lines.append(f"| {acc.institution.value} | {acc.name} | {acc.last_four} | {acc.subtype} | {acc.currency} | {cur_bal} | {lim} |")
        lines.append("")

    if processed_files:
        lines.append("### 📁 Processed Files Registry (Deduplication Layer)")
        lines.append("| File Name | Institution | Tx Count | Date Range | Processed At |")
        lines.append("| :--- | :--- | :--- | :--- | :--- |")
        for pf in processed_files:
            dr = f"{pf['first_date']} to {pf['last_date']}" if pf.get("first_date") else "—"
            lines.append(f"| `{pf['filename']}` | {pf['institution']} | {pf['transaction_count']} | {dr} | {pf['processed_at'][:19]} |")

    return "\n".join(lines)


def generate_consolidated_tally_report(
    period: str = "All Time",
    start_date: str = "",
    end_date: str = ""
) -> str:
    """Generates the Consolidated Expense & Tally Report and updates the 17-sheet Master Excel Workbook."""
    txs = storage.get_transactions(start_date=start_date, end_date=end_date)
    if not txs:
        return "No transactions found for the specified period."

    summary = TallyEngine.generate_summary(txs, period_label=period)
    report_md = TallyEngine.render_markdown_report(summary)

    master_file = EXPORTS_DIR / "Master_Consolidated_Financial_Tally.xlsx"
    TallyEngine.generate_master_excel_workbook(storage.get_transactions(), master_file)

    exported = TallyEngine.export_to_files(summary, EXPORTS_DIR)
    report_md += "\n\n### 📁 Exported Report Files\n"
    report_md += f"- **Master Consolidated 17-Tab Workbook**: `{master_file}`\n"
    report_md += f"- **Period Excel Workbook**: `{exported['excel']}`\n"
    report_md += f"- **Full Markdown Report**: `{exported['markdown']}`\n"

    return report_md


def query_expenses(
    merchant: str = "",
    category: str = "",
    institution: str = "",
    person: str = "",
    tx_type: str = "",
    start_date: str = "",
    end_date: str = ""
) -> str:
    """Queries transactions filtered by merchant, category, institution, person/owner, or transaction type."""
    txs = storage.get_transactions(
        start_date=start_date,
        end_date=end_date,
        institution=institution,
        tx_type=tx_type,
        merchant=merchant,
        category=category,
        owner=person
    )

    if not txs:
        return "No transactions matched your query criteria."

    total_amount = sum(t.amount for t in txs)
    lines = [
        f"Found {len(txs)} transactions matching criteria (Total: ${total_amount:,.2f}):\n",
        "| Date | Owner | Institution | Type | Merchant / Description | Category | Amount | Note |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |"
    ]
    for t in txs:
        amt_str = f"-${t.amount:,.2f}" if t.tx_type.value == "return" else f"${t.amount:,.2f}"
        note = t.details.get("user_note", "")
        lines.append(f"| {t.date} | {t.owner} | {t.institution.value} | {t.tx_type.value} | {t.merchant_name} | {t.category} | {amt_str} | {note} |")

    return "\n".join(lines)


def add_transaction_note(
    tx_id_or_keyword: str,
    note: str,
    entity: str = ""
) -> str:
    """Attaches a custom reason/note to a transaction or adds a keyword annotation rule (e.g. 'Living Room Sofas', 'Austin Trip')."""
    if tx_id_or_keyword.startswith("tx_"):
        UserNotesManager.set_note_for_tx(tx_id_or_keyword, note)
        msg = f"Attached custom note `{note}` to transaction `{tx_id_or_keyword}`."
    else:
        UserNotesManager.add_keyword_rule(tx_id_or_keyword, note, entity=entity)
        msg = f"Created keyword rule: Any transaction matching `{tx_id_or_keyword}` will be annotated with `{note}` ({entity})."

    master_file = EXPORTS_DIR / "Master_Consolidated_Financial_Tally.xlsx"
    TallyEngine.generate_master_excel_workbook(storage.get_transactions(), master_file)
    return f"✅ {msg}\nMaster Excel workbook updated with new notes: `{master_file}`"


def generate_rental_tax_report(year: str = "All") -> str:
    """Generates the IRS Form 1040 Schedule E line-by-line tax report for RTP and Austin rental properties."""
    txs = storage.get_transactions()
    sched_e_rows = PortfolioEngine.get_schedule_e_tax_pack(txs, year=year)

    lines = [
        f"## 📋 IRS Form 1040 Schedule E Rental Tax Pack ({year})",
        "",
        "| IRS Schedule E Line | RTP Property (NC) ($) | Austin Property (TX) ($) | Total Rental Portfolio ($) |",
        "| :--- | :--- | :--- | :--- |"
    ]
    for r in sched_e_rows:
        lines.append(f"| **{r['IRS Schedule E Line']}** | ${r['RTP Property (NC) ($)']:,.2f} | ${r['Austin Property (TX) ($)']:,.2f} | **${r['Total Rental Portfolio ($)']:,.2f}** |")

    return "\n".join(lines)


def get_income_vs_spend_waterfall(period: str = "All Time") -> str:
    """Calculates and displays the monthly Income vs. Spend Waterfall with Tallied status."""
    txs = storage.get_transactions()
    rows = PortfolioEngine.get_income_vs_spend_waterfall(txs)

    lines = [
        f"## 💵 Monthly Income vs. Spend Waterfall ({period})",
        "",
        "| Month | Inflows (Income) | Fixed Outflows | Discretionary Spend | Net Surplus / (Deficit) | Tally Status |",
        "| :--- | :--- | :--- | :--- | :--- | :--- |"
    ]
    for r in rows:
        lines.append(
            f"| {r['Month']} | ${r['Total Monthly Inflows ($)']:,.2f} | ${r['Total Fixed Outflows ($)']:,.2f} | "
            f"${r['Total Discretionary Spend ($)']:,.2f} | **${r['Net Monthly Surplus / (Deficit) ($)']:,.2f}** | {r['Tally Status']} |"
        )
    return "\n".join(lines)


def sync_to_google_sheets(spreadsheet_title: str = "Family Financial Master Tally") -> str:
    """Syncs the 17-sheet master workbook directly to Google Sheets in Google Drive."""
    master_file = EXPORTS_DIR / "Master_Consolidated_Financial_Tally.xlsx"
    if not master_file.exists():
        TallyEngine.generate_master_excel_workbook(storage.get_transactions(), master_file)

    res = GoogleSheetsSync.sync_workbook_to_google_sheets(master_file, spreadsheet_title=spreadsheet_title)
    if res["status"] == "success":
        return f"✅ Successfully synced {res['synced_sheets_count']} worksheets to Google Sheets!\n🔗 **Google Spreadsheet**: {res['spreadsheet_url']}"
    elif res["status"] == "config_required":
        return f"ℹ️ {res['message']}"
    else:
        return f"⚠️ {res['message']}"


def configure_account_owners(
    person_1_name: str = "",
    person_2_name: str = "",
    joint_name: str = "",
    set_file_owner: str = "",
    set_owner_to: str = ""
) -> str:
    """Configures family member labels and account/file ownership mapping."""
    cfg = OwnershipResolver.load_config()

    if person_1_name:
        cfg["person_1_label"] = person_1_name
    if person_2_name:
        cfg["person_2_label"] = person_2_name
    if joint_name:
        cfg["joint_label"] = joint_name
    if set_file_owner and set_owner_to:
        if "file_mapping" not in cfg:
            cfg["file_mapping"] = {}
        cfg["file_mapping"][set_file_owner] = set_owner_to

    OwnershipResolver.save_config(cfg)

    lines = [
        "### 👥 Active Family Ownership Configuration",
        f"- **Person 1 Label**: `{cfg.get('person_1_label')}`",
        f"- **Person 2 Label**: `{cfg.get('person_2_label')}`",
        f"- **Joint / Both Label**: `{cfg.get('joint_label')}`\n",
        "#### 📁 File / Account Mappings",
        "| Statement / Account Key | Assigned Owner |",
        "| :--- | :--- |"
    ]
    for k, v in cfg.get("file_mapping", {}).items():
        lines.append(f"| `{k}` | **{v}** |")

    return "\n".join(lines)


def list_family_spend_by_person(period: str = "All Time") -> str:
    """Calculates and displays family spend breakdown split by Person 1, Person 2, and Joint (Both)."""
    all_txs = storage.get_transactions()
    if period and period != "All Time":
        all_txs = [t for t in all_txs if t.date.startswith(period)]

    summary = TallyEngine.generate_summary(all_txs, period_label=period)

    lines = [
        f"## 👥 Family Spend Breakdown by Person ({period})",
        "",
        "| Person / Ownership | Card Gross Spend | Returns | Card Net Spend | Direct Bank Spends | Total Net Outflow | Share of Family Spend (%) |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |"
    ]

    total_outflows = sum(v.get("total_outflow", 0.0) for v in summary.person_breakdown.values())

    for person, vals in summary.person_breakdown.items():
        share = round((vals["total_outflow"] / total_outflows * 100), 1) if total_outflows > 0 else 0.0
        lines.append(
            f"| **{person}** | ${vals['spend']:,.2f} | -${vals['returns']:,.2f} | "
            f"${vals['net_spend']:,.2f} | ${vals['bank_direct_spends']:,.2f} | "
            f"**${vals['total_outflow']:,.2f}** | **{share}%** |"
        )

    lines.append("")
    lines.append(f"**Total Family Outflow**: **${total_outflows:,.2f}** across {summary.total_transactions} transactions.")
    return "\n".join(lines)


def reconcile_payments_and_bank_transfers(
    period: str = "All Time",
    start_date: str = "",
    end_date: str = ""
) -> str:
    """Reconciles credit card payments against checking/savings account debits (Bank of America, Wells Fargo, DCU, Chase)."""
    from app.reconciliation_engine import ReconciliationEngine

    all_txs = storage.get_transactions(start_date=start_date, end_date=end_date)
    card_txs = [t for t in all_txs if "card" in t.institution.value.lower() or t.institution in (CardInstitution.CITI, CardInstitution.AMEX, CardInstitution.DISCOVER, CardInstitution.WELLS_FARGO_CREDIT)]
    bank_txs = [t for t in all_txs if t.details.get("is_bank_account") or t.institution in (CardInstitution.BANK_OF_AMERICA, CardInstitution.WELLS_FARGO_BANK, CardInstitution.DCU, CardInstitution.CHASE)]

    recon = ReconciliationEngine.reconcile(card_txs, bank_txs, period_label=period)

    master_file = EXPORTS_DIR / "Master_Consolidated_Financial_Tally.xlsx"
    TallyEngine.generate_master_excel_workbook(storage.get_transactions(), master_file)

    lines = [
        f"## 🔄 Payment Reconciliation Report ({period})",
        f"**Master Workbook**: `{master_file}` *(Matched rows highlighted in Green)*\n",
        "### 📊 Reconciliation KPIs",
        "| Metric | Count | Amount ($) |",
        "| :--- | :--- | :--- |",
        f"| **✅ Reconciled & Matched** | **{recon.matched_count}** | **${recon.total_matched_amount:,.2f}** |",
        f"| **⚠️ Unmatched Card Payments** | {recon.unmatched_card_count} | ${recon.total_unmatched_card_amount:,.2f} |",
        f"| **⚠️ Unmatched Bank Transfers** | {recon.unmatched_bank_count} | ${recon.total_unmatched_bank_amount:,.2f} |",
        "",
        "### 📑 Reconciliation Details",
        "| Status | Card Date | Card Issuer | Payoff ($) | Bank Date | Bank Account | Debit ($) | Diff (Days) | Card Payee / Bank Memo |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |"
    ]

    for r in recon.records:
        status_icon = "✅ Matched" if r.reconciliation_status.value == "matched" else "⚠️ Unmatched"
        c_amt = f"${r.card_amount:,.2f}" if r.card_amount is not None else "—"
        b_amt = f"${r.bank_amount:,.2f}" if r.bank_amount is not None else "—"
        diff_d = f"{r.date_difference_days}d" if r.date_difference_days is not None else "—"
        desc = f"{r.card_description or ''} / {r.bank_description or ''}".strip(" /")

        lines.append(
            f"| {status_icon} | {r.card_date or '—'} | {r.card_institution or '—'} | {c_amt} | "
            f"{r.bank_date or '—'} | {r.bank_institution or '—'} | {b_amt} | {diff_d} | {desc[:40]} |"
        )

    return "\n".join(lines)
