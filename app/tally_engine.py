"""Tally and categorization engine for personal finance transactions, bank direct spends, payment reconciliation, and 17-sheet master workbook."""

import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
import pandas as pd

from app.models import (
    Account,
    BankDirectSpendSummary,
    CardInstitution,
    CardPaymentSummary,
    CategorySpendSummary,
    MerchantSpendSummary,
    ReconciliationRecord,
    ReconciliationStatus,
    ReconciliationSummary,
    ReturnSummary,
    TallySummary,
    Transaction,
    TransactionType,
)
from app.ownership import OwnershipResolver
from app.portfolio_engine import PortfolioEngine
from app.reconciliation_engine import ReconciliationEngine
from app.user_notes import UserNotesManager


PAYMENT_PATTERNS = [
    r"\bPAYMENT\b",
    r"\bAUTOPAY\b",
    r"\bTHANK YOU\b",
    r"\bEPAYMENT\b",
    r"\bONLINE PYMT\b",
    r"\bMOBILE PMT\b",
    r"\bDIRECT DEBIT\b",
    r"\bINTERNET PMT\b",
    r"\bE-PAYMENT\b",
    r"\bPAYMENT RECEIVED\b",
    r"\bTRANSFER IN\b",
]

RETURN_PATTERNS = [
    r"\bRETURN\b",
    r"\bREFUND\b",
    r"\bREVERSAL\b",
    r"\bCREDIT BAL\b",
    r"\bMERCHANDISE RETURN\b",
]

FEE_PATTERNS = [
    r"\bANNUAL (?:MEMBERSHIP )?FEE\b",
    r"\bLATE FEE\b",
    r"\bINTEREST CHARG(?:E|ED)\b",
    r"\bFINANCE CHARGE\b",
    r"\bOVERDRAFT FEE\b",
    r"\bFOREIGN TRANSACTION FEE\b",
]

CATEGORY_RULES = [
    (r"WHOLE FOODS|TRADER JOE|SAFEWAY|KROGER|COSTCO|ALDI|GROCERY|INDIAN MARKET|INDIA CASH|CASH & CARRY|SUPERMARKET|SPROUTS|BAZAAR|PATEL BROTHERS", "Groceries"),
    (r"NOBU|STARBUCKS|UBER EATS|DOORDASH|RESTAURANT|CHIPOTLE|MCDONALD|CAFE|DINING|BAKERY|THAI|PIZZA|BURGER|NOODLE|GRILL|SUSHI|KITCHEN|SWEETS|CHAAT|BIRYANI|GHIRARDELLI|PAPAYA|IN OUT", "Dining & Restaurants"),
    (r"DELTA|UNITED|AMERICAN AIR|AIRBNB|HOTEL|EXPEDIA|MARRIOTT|HILTON|FLIGHT|AIRLINES|INDIAN EAGLE|CLIPPER", "Travel & Lodging"),
    (r"CHEVRON|SHELL|EXXON|BP |GAS |UBER |LYFT|TRANSIT|PARKING|TESLA|EV CHARG|FAST CHARG|BRIDGE|TOLL|FASTRAK|PRESIDIO|MTA|BART|CALTRAIN", "Transportation & Gas"),
    (r"AMAZON|TARGET|BEST BUY|WALMART|APPLE|NORDSTROM|HOME DEPOT|SHOPPING|STORE|LOWE'?S|TEMU|IKEA|WAYFAIR|KOHL|MACY|TJ MAXX|ROSS|SEPHORA|EBAY|DOLLAR TREE", "Shopping & Retail"),
    (r"INSURANCE|METROMILE|LEMONADE|GEICO|PROGRESSIVE|STATE FARM|ALLSTATE|CSAA|AAA INSURANCE|PROTECTIVE LIFE", "Insurance"),
    (r"TELLO|MINT MOBILE|T-MOBILE|MOBILE|CELLULAR|COMCAST|AT&T|VERIZON|XFINITY", "Phone & Internet"),
    (r"NETFLIX|SPOTIFY|HULU|DISNEY|HBO|APPLE\.COM/BILL|CINEMA|THEATRE|SUBSCRIPTION|YOUTUBE|WSJ|MOVIE|SKY ZONE|GILROY GARDENS", "Entertainment & Subscriptions"),
    (r"PG&E|PGE|PGANDE|PACIFIC GAS|CONED|ELECTRIC|WATER|UTILITY|SOLAR|POWER|GARBAGE|TRASH|ACWD|REPUBLIC", "Utilities & Bills"),
    (r"CVS|WALGREENS|PHARMACY|DOCTOR|DENTAL|HOSPITAL|HEALTH|CLINIC|LAB|OPTOMETRY|LAB CORP", "Health & Medical"),
    (r"FITNESS|GYM|SPORTS CLUB|YOGA|SWIMMING|ATHLETIC|BAY CLUB", "Health & Fitness"),
    (r"KUMON|CHESS|FREMONT REC|TUITION|SCHOOL|EDUCATION", "Kids & Education"),
]


class TallyEngine:
    @staticmethod
    def classify_and_normalize(
        raw_tx: Dict[str, Any],
        account: Account
    ) -> Transaction:
        """Classifies a raw transaction into Spend, Return, Payment, Bank Transfer, or Fee, and resolves ownership and user notes."""
        tx_id = raw_tx.get("id", "")
        acc_id = raw_tx.get("account_id", account.account_id)
        inst = account.institution
        date_str = raw_tx.get("date", "")
        desc = raw_tx.get("description", "").strip()
        
        # Parse numeric amount
        raw_amt_val = raw_tx.get("raw_amount")
        if raw_amt_val is None:
            raw_amt_str = str(raw_tx.get("amount", "0")).replace(",", "")
            raw_amt = float(raw_amt_str)
        else:
            raw_amt = float(raw_amt_val)

        abs_amt = abs(float(str(raw_tx.get("amount", abs(raw_amt))).replace(",", "")))
        
        # Details
        details = raw_tx.get("details", {}) or {}
        counterparty = details.get("counterparty", {}) or {}
        merchant_candidate = counterparty.get("name") or desc
        merchant_name = TallyEngine._clean_merchant_name(merchant_candidate)
        desc_upper = desc.upper()

        # If parser already assigned a specialized tx_type (e.g. from BofA, WF Bank, DCU, Chase)
        if "tx_type" in raw_tx and isinstance(raw_tx["tx_type"], TransactionType):
            tx_type = raw_tx["tx_type"]
            if tx_type == TransactionType.BANK_CARD_PAYOFF:
                category = "Bank Card Payoff Transfer"
            elif tx_type == TransactionType.DIRECT_TRANSFER_SPEND:
                category = TallyEngine._infer_category(merchant_name, desc_upper, details)
            elif tx_type == TransactionType.INCOME_DEPOSIT:
                category = "Income & Deposits"
            elif tx_type == TransactionType.INTERNAL_TRANSFER:
                category = "Internal Account Transfer"
            elif tx_type == TransactionType.FEE_INTEREST:
                category = "Bank & Finance Fees"
            else:
                category = TallyEngine._infer_category(merchant_name, desc_upper, details)
        else:
            # Standard credit card detection
            is_payment = any(re.search(pat, desc_upper) for pat in PAYMENT_PATTERNS)
            is_fee = any(re.search(pat, desc_upper) for pat in FEE_PATTERNS)
            is_return = any(re.search(pat, desc_upper) for pat in RETURN_PATTERNS)
            
            if is_payment:
                tx_type = TransactionType.CARD_PAYMENT
                category = "Card Payments & Payoffs"
            elif is_fee:
                tx_type = TransactionType.FEE_INTEREST
                category = "Fees & Finance Charges"
            elif raw_amt < 0 or is_return:
                tx_type = TransactionType.RETURN
                category = TallyEngine._infer_category(merchant_name, desc_upper, details)
            else:
                tx_type = TransactionType.MERCHANT_SPEND
                category = TallyEngine._infer_category(merchant_name, desc_upper, details)

        # Resolve Owner & Member Name
        member_name = raw_tx.get("member_name") or details.get("member_name") or details.get("Member Name")
        source_file = details.get("source_file", "")
        owner = raw_tx.get("owner") or OwnershipResolver.resolve_owner(
            account_id=acc_id,
            source_file=source_file,
            description=desc,
            member_name=member_name or "",
            details=details
        )

        # Resolve User Notes / Reasons
        user_note, entity_tag = UserNotesManager.resolve_note_and_entity(
            tx_id=tx_id,
            description=desc,
            merchant_name=merchant_name,
            details=details
        )
        if user_note:
            details["user_note"] = user_note
        if entity_tag:
            details["entity_tag"] = entity_tag

        return Transaction(
            id=tx_id,
            account_id=acc_id,
            institution=inst,
            date=date_str,
            amount=abs_amt,
            raw_amount=raw_amt,
            description=desc,
            merchant_name=merchant_name,
            category=category,
            tx_type=tx_type,
            owner=owner,
            member_name=member_name,
            status=raw_tx.get("status", "posted"),
            details=details
        )

    @staticmethod
    def _clean_merchant_name(raw_name: str) -> str:
        name = raw_name.strip()
        name = re.sub(r"#\d+", "", name)
        name = re.sub(r"\*\S+", "", name)
        name = re.sub(r" STORE | WAREHOUSE | MONTHLY SUB | GAS ", "", name, flags=re.IGNORECASE)
        name = re.sub(r"\s+", " ", name).strip()
        return name if name else raw_name.strip()

    @staticmethod
    def _infer_category(merchant_name: str, desc_upper: str, details: Dict[str, Any]) -> str:
        teller_cat = details.get("category", "")
        if teller_cat and teller_cat.lower() not in ("other", "general", "uncategorized", "transaction"):
            return teller_cat.title()

        text_to_check = f"{merchant_name.upper()} {desc_upper}"
        for pattern, category in CATEGORY_RULES:
            if re.search(pattern, text_to_check, re.IGNORECASE):
                return category

        return "General Merchandise & Other"

    @staticmethod
    def generate_summary(
        transactions: List[Transaction],
        period_label: str = "Consolidated"
    ) -> TallySummary:
        """Calculates totals, spend by merchant, category, returns, card payments, bank direct spends, and person breakdown."""
        gross_spend = 0.0
        total_returns = 0.0
        total_payments = 0.0
        total_fees = 0.0
        total_bank_direct = 0.0
        total_bank_deposits = 0.0

        merchant_aggregates: Dict[str, Dict[str, Any]] = {}
        category_aggregates: Dict[str, Dict[str, Any]] = {}
        returns_list: List[ReturnSummary] = []
        payments_list: List[CardPaymentSummary] = []
        bank_direct_list: List[BankDirectSpendSummary] = []

        inst_breakdown: Dict[str, Dict[str, float]] = {}
        person_breakdown: Dict[str, Dict[str, float]] = {}

        for tx in transactions:
            inst_key = tx.institution.value
            if inst_key not in inst_breakdown:
                inst_breakdown[inst_key] = {
                    "spend": 0.0,
                    "returns": 0.0,
                    "payments": 0.0,
                    "fees": 0.0,
                    "bank_direct_spends": 0.0,
                    "deposits": 0.0
                }

            p_key = tx.owner or "Joint (Both)"
            if p_key not in person_breakdown:
                person_breakdown[p_key] = {
                    "spend": 0.0,
                    "returns": 0.0,
                    "net_spend": 0.0,
                    "payments": 0.0,
                    "bank_direct_spends": 0.0,
                    "deposits": 0.0,
                    "total_outflow": 0.0,
                    "tx_count": 0
                }
            person_breakdown[p_key]["tx_count"] += 1

            if tx.tx_type == TransactionType.MERCHANT_SPEND:
                gross_spend += tx.amount
                inst_breakdown[inst_key]["spend"] += tx.amount
                person_breakdown[p_key]["spend"] += tx.amount

                # Merchant agg
                m_name = tx.merchant_name
                if m_name not in merchant_aggregates:
                    merchant_aggregates[m_name] = {"category": tx.category, "total": 0.0, "count": 0}
                merchant_aggregates[m_name]["total"] += tx.amount
                merchant_aggregates[m_name]["count"] += 1

                # Category agg
                c_name = tx.category
                if c_name not in category_aggregates:
                    category_aggregates[c_name] = {"total": 0.0, "count": 0}
                category_aggregates[c_name]["total"] += tx.amount
                category_aggregates[c_name]["count"] += 1

            elif tx.tx_type == TransactionType.RETURN:
                total_returns += tx.amount
                inst_breakdown[inst_key]["returns"] += tx.amount
                person_breakdown[p_key]["returns"] += tx.amount
                returns_list.append(ReturnSummary(
                    date=tx.date,
                    merchant_name=tx.merchant_name,
                    institution=tx.institution,
                    amount=tx.amount,
                    description=tx.description
                ))

            elif tx.tx_type == TransactionType.CARD_PAYMENT:
                total_payments += tx.amount
                inst_breakdown[inst_key]["payments"] += tx.amount
                person_breakdown[p_key]["payments"] += tx.amount
                payments_list.append(CardPaymentSummary(
                    date=tx.date,
                    institution=tx.institution,
                    amount=tx.amount,
                    description=tx.description
                ))

            elif tx.tx_type == TransactionType.DIRECT_TRANSFER_SPEND:
                total_bank_direct += tx.amount
                inst_breakdown[inst_key]["bank_direct_spends"] += tx.amount
                person_breakdown[p_key]["bank_direct_spends"] += tx.amount
                transfer_kind = "Zelle" if "zelle" in tx.description.lower() else ("Bill Pay" if "bill" in tx.description.lower() else "ACH Debit")
                bank_direct_list.append(BankDirectSpendSummary(
                    date=tx.date,
                    institution=tx.institution,
                    account_name=tx.details.get("subtype", "checking").title(),
                    recipient=tx.merchant_name,
                    category=tx.category,
                    amount=tx.amount,
                    transfer_type=transfer_kind,
                    description=tx.description
                ))

            elif tx.tx_type == TransactionType.INCOME_DEPOSIT:
                total_bank_deposits += tx.amount
                inst_breakdown[inst_key]["deposits"] += tx.amount
                person_breakdown[p_key]["deposits"] += tx.amount

            elif tx.tx_type == TransactionType.FEE_INTEREST:
                total_fees += tx.amount
                inst_breakdown[inst_key]["fees"] += tx.amount

        net_spend = gross_spend - total_returns

        for p_key, vals in person_breakdown.items():
            vals["net_spend"] = round(vals["spend"] - vals["returns"], 2)
            vals["total_outflow"] = round(vals["net_spend"] + vals["bank_direct_spends"], 2)

        merchant_summaries = [
            MerchantSpendSummary(
                merchant_name=m,
                category=vals["category"],
                total_spend=round(vals["total"], 2),
                transaction_count=vals["count"]
            )
            for m, vals in merchant_aggregates.items()
        ]
        merchant_summaries.sort(key=lambda x: x.total_spend, reverse=True)

        category_summaries = [
            CategorySpendSummary(
                category=c,
                total_spend=round(vals["total"], 2),
                transaction_count=vals["count"],
                percentage_of_spend=round((vals["total"] / gross_spend * 100), 1) if gross_spend > 0 else 0.0
            )
            for c, vals in category_aggregates.items()
        ]
        category_summaries.sort(key=lambda x: x.total_spend, reverse=True)

        returns_list.sort(key=lambda x: x.date, reverse=True)
        payments_list.sort(key=lambda x: x.date, reverse=True)
        bank_direct_list.sort(key=lambda x: x.date, reverse=True)

        return TallySummary(
            period=period_label,
            total_transactions=len(transactions),
            gross_merchant_spend=round(gross_spend, 2),
            total_returns=round(total_returns, 2),
            net_merchant_spend=round(net_spend, 2),
            total_card_payments=round(total_payments, 2),
            total_fees_interest=round(total_fees, 2),
            total_bank_direct_spends=round(total_bank_direct, 2),
            total_bank_deposits=round(total_bank_deposits, 2),
            merchant_breakdown=merchant_summaries,
            category_breakdown=category_summaries,
            returns=returns_list,
            card_payments=payments_list,
            bank_direct_spends=bank_direct_list,
            institution_breakdown=inst_breakdown,
            person_breakdown=person_breakdown
        )

    @staticmethod
    def render_markdown_report(summary: TallySummary) -> str:
        """Renders the executive summary markdown report."""
        lines = [
            f"# Consolidated Expense & Tally Report ({summary.period})",
            "",
            "## 📊 Executive Summary",
            "| Financial Metric | Amount (USD) | Description |",
            "| :--- | :--- | :--- |",
            f"| **Gross Merchant Spend** | **${summary.gross_merchant_spend:,.2f}** | Total purchases before returns |",
            f"| **Total Returns / Refunds** | **-${summary.total_returns:,.2f}** | Merchant refunds and credits |",
            f"| **Net Merchant Spend** | **${summary.net_merchant_spend:,.2f}** | **True card out-of-pocket spending** |",
            f"| **Direct Bank Transfer Spends** | **${summary.total_bank_direct_spends:,.2f}** | Spends via Zelle, ACH, Wire, Bill Pay |",
            f"| **Card Payments to Providers** | **${summary.total_card_payments:,.2f}** | Payoffs made to credit cards (liquidity transfer) |",
            f"| **Bank & Card Fees / Interest** | **${summary.total_fees_interest:,.2f}** | Annual fees and interest charges |",
            f"| **Total Bank Income & Deposits** | **${summary.total_bank_deposits:,.2f}** | Paychecks, deposits, and incoming transfers |",
            "",
            "## 👥 Family Spend Breakdown by Person",
            "| Person / Account Ownership | Card Net Spend | Direct Bank Spends | Total Net Outflow | Deposits / Income |",
            "| :--- | :--- | :--- | :--- | :--- |"
        ]

        for person, vals in summary.person_breakdown.items():
            lines.append(
                f"| **{person}** | ${vals['net_spend']:,.2f} | ${vals['bank_direct_spends']:,.2f} | "
                f"**${vals['total_outflow']:,.2f}** | ${vals['deposits']:,.2f} |"
            )

        lines.extend([
            "",
            "## 💳 Breakdown by Financial Institution",
            "| Institution | Gross Spend | Returns | Net Spend | Card Payoffs | Bank Direct Spends | Deposits |",
            "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |"
        ])

        for inst, vals in summary.institution_breakdown.items():
            net = vals["spend"] - vals["returns"]
            lines.append(
                f"| **{inst}** | ${vals['spend']:,.2f} | -${vals['returns']:,.2f} | "
                f"${net:,.2f} | ${vals['payments']:,.2f} | ${vals.get('bank_direct_spends', 0.0):,.2f} | "
                f"${vals.get('deposits', 0.0):,.2f} |"
            )

        if summary.bank_direct_spends:
            lines.append("")
            lines.append("## 🏦 Bank Direct Spends (Zelle, ACH, Bill Pay)")
            lines.append("| Date | Institution | Account | Recipient / Payee | Category | Amount | Type | Description |")
            lines.append("| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |")
            for b in summary.bank_direct_spends[:15]:
                lines.append(f"| {b.date} | {b.institution.value} | {b.account_name} | {b.recipient} | {b.category} | **${b.amount:,.2f}** | {b.transfer_type} | {b.description} |")

        return "\n".join(lines)

    @staticmethod
    def export_to_files(summary: TallySummary, export_dir: Path) -> Dict[str, str]:
        """Exports the summary into CSV and Excel multi-sheet workbooks."""
        export_dir.mkdir(parents=True, exist_ok=True)
        period_slug = summary.period.lower().replace(" ", "_").replace("/", "_")
        
        md_file = export_dir / f"tally_report_{period_slug}.md"
        csv_spend_file = export_dir / f"merchant_spend_{period_slug}.csv"
        csv_returns_file = export_dir / f"returns_refunds_{period_slug}.csv"
        csv_payments_file = export_dir / f"card_payments_{period_slug}.csv"
        xlsx_file = export_dir / f"consolidated_tally_{period_slug}.xlsx"

        md_content = TallyEngine.render_markdown_report(summary)
        md_file.write_text(md_content)

        df_spend = pd.DataFrame([m.model_dump() for m in summary.merchant_breakdown])
        if not df_spend.empty:
            df_spend.to_csv(csv_spend_file, index=False)
        else:
            pd.DataFrame(columns=["merchant_name", "category", "total_spend", "transaction_count"]).to_csv(csv_spend_file, index=False)

        df_returns = pd.DataFrame([r.model_dump() for r in summary.returns])
        if not df_returns.empty:
            df_returns.to_csv(csv_returns_file, index=False)
        else:
            pd.DataFrame(columns=["date", "merchant_name", "institution", "amount", "description"]).to_csv(csv_returns_file, index=False)

        df_payments = pd.DataFrame([p.model_dump() for p in summary.card_payments])
        if not df_payments.empty:
            df_payments.to_csv(csv_payments_file, index=False)
        else:
            pd.DataFrame(columns=["date", "institution", "amount", "description"]).to_csv(csv_payments_file, index=False)

        with pd.ExcelWriter(xlsx_file, engine="openpyxl") as writer:
            summary_rows = [
                {"Metric": "Gross Merchant Spend", "Amount": summary.gross_merchant_spend},
                {"Metric": "Total Returns / Refunds", "Amount": -summary.total_returns},
                {"Metric": "Net Merchant Spend", "Amount": summary.net_merchant_spend},
                {"Metric": "Card Payments to Providers", "Amount": summary.total_card_payments},
                {"Metric": "Bank Direct Spends", "Amount": summary.total_bank_direct_spends},
                {"Metric": "Bank Deposits", "Amount": summary.total_bank_deposits},
                {"Metric": "Fees & Interest", "Amount": summary.total_fees_interest},
            ]
            pd.DataFrame(summary_rows).to_excel(writer, sheet_name="Summary", index=False)

            if not df_spend.empty:
                df_spend.to_excel(writer, sheet_name="Merchant Spend", index=False)
            
            df_cat = pd.DataFrame([c.model_dump() for c in summary.category_breakdown])
            if not df_cat.empty:
                df_cat.to_excel(writer, sheet_name="Category Spend", index=False)

            if not df_returns.empty:
                df_returns.to_excel(writer, sheet_name="Returns & Refunds", index=False)

            if not df_payments.empty:
                df_payments.to_excel(writer, sheet_name="Card Payments", index=False)

            if summary.bank_direct_spends:
                df_bank = pd.DataFrame([b.model_dump() for b in summary.bank_direct_spends])
                df_bank.to_excel(writer, sheet_name="Bank Direct Spends", index=False)

        return {
            "markdown": str(md_file),
            "excel": str(xlsx_file),
            "csv_spend": str(csv_spend_file),
            "csv_returns": str(csv_returns_file),
            "csv_payments": str(csv_payments_file),
        }

    @staticmethod
    def generate_master_excel_workbook(
        all_transactions: List[Transaction],
        output_file: Path
    ) -> Path:
        """Generates the Complete 17-Tab Master Consolidated Financial Tally Workbook with:
        1. Executive Summary & Cash Flow
        2. Income vs Spend Tally (with ✅ Tallied green rows)
        3. Spend by Person & Joint (Monthly pivot & family share)
        4. Salaries & Payroll (Cisco direct deposits split across Chase, BofA, DCU)
        5. Rental - RTP (Rent vs HOA, Taxes, Insurance, NOI)
        6. Rental - Austin (Rent vs Mortgage, HOA, Mgmt, Repairs, NOI)
        7. Primary Home (39337) (Truist Mortgage, Alameda Property Tax, Utilities, Insurance)
        8. Rental Schedule E Tax Pack (IRS Form 1040 lines for CPA/TurboTax)
        9. Taxes & Compliance (Quarterly IRS & CA FTB estimated taxes)
        10. Kids & 529 Plans (ScholarShare Tanishka/Sriyan, Kumon, Swimming, Chess)
        11. India Remittances (Remitly, Vianex, ICICI, USD/INR conversion)
        12. Recurring Bills & Subscriptions (Telecom, Utilities, Insurance, Price spike audit)
        13. Payment Reconciliation (Card payoffs matched to checking debits in Green)
        14. Bank Direct Spends (Zelle, ACH, Wire, Bill Pay with User Notes)
        15. Monthly by Card Provider
        16. Monthly by Category & Merchant
        17. All Transactions (Master searchable ledger with User Notes / Reason)
        """
        output_file.parent.mkdir(parents=True, exist_ok=True)

        df = pd.DataFrame([{
            "Year": t.date[:4] if t.date and len(t.date) >= 4 else "",
            "Date": t.date,
            "Month": t.date[:7],
            "Institution": t.institution.value,
            "Owner": t.owner,
            "Type": t.tx_type.value,
            "Merchant": t.merchant_name,
            "Category": t.category,
            "Amount ($)": t.amount if t.tx_type.value != "return" else -t.amount,
            "Member Name": t.member_name or "",
            "User Notes / Reason": t.details.get("user_note", ""),
            "Original Description": t.description,
            "Source File": t.details.get("source_file", "")
        } for t in all_transactions])

        def _extract_year(val: Any, fallback: str = "All Years") -> str:
            s = str(val or "").strip()
            m = re.search(r"(20\d{2})", s)
            return m.group(1) if m else fallback

        def _with_year_col(frame: pd.DataFrame, source_cols: Optional[List[str]] = None, fallback: str = "All Years") -> pd.DataFrame:
            """Prepends a dedicated 'Year' column derived from the first matching date/period column."""
            if frame is None or frame.empty:
                return pd.DataFrame(columns=["Year"])
            out = frame.copy()
            if "Year" in out.columns:
                cols = ["Year"] + [c for c in out.columns if c != "Year"]
                return out[cols]
            candidates = source_cols or [
                "Date", "Month", "Period", "Period (Month)",
                "Card Date", "Bank Date", "Last Loaded Month",
                "Latest Transaction Date", "Processed At", "Statement ID",
                "Source Statement File",
            ]
            year_vals = None
            for col in candidates:
                if col in out.columns:
                    derived = out[col].apply(lambda v: _extract_year(v, fallback=""))
                    if (derived != "").any():
                        year_vals = derived.replace("", fallback)
                        break
            if year_vals is None:
                year_vals = fallback
            out.insert(0, "Year", year_vals)
            return out

        sum_all = TallyEngine.generate_summary(all_transactions, period_label="All Time")
        sum_2026 = TallyEngine.generate_summary([t for t in all_transactions if t.date.startswith("2026")], period_label="Year 2026")
        sum_2025 = TallyEngine.generate_summary([t for t in all_transactions if t.date.startswith("2025")], period_label="Year 2025")

        # Portfolios and Reconciliation
        card_txs = [t for t in all_transactions if "card" in t.institution.value.lower() or t.institution in (CardInstitution.CITI, CardInstitution.AMEX, CardInstitution.DISCOVER, CardInstitution.WELLS_FARGO_CREDIT)]
        bank_txs = [t for t in all_transactions if t.details.get("is_bank_account") or t.institution in (CardInstitution.BANK_OF_AMERICA, CardInstitution.WELLS_FARGO_BANK, CardInstitution.DCU, CardInstitution.CHASE)]
        recon_summary = ReconciliationEngine.reconcile(card_txs, bank_txs, period_label="All Time")

        waterfall_rows = PortfolioEngine.get_income_vs_spend_waterfall(all_transactions)
        salary_rows = PortfolioEngine.get_salaries_and_payroll(all_transactions)
        rtp_data = PortfolioEngine.get_rental_rtp_ledger(all_transactions)
        austin_data = PortfolioEngine.get_rental_austin_ledger(all_transactions)
        home_39337_rows = PortfolioEngine.get_primary_home_39337_ledger(all_transactions)
        schedule_e_rows = PortfolioEngine.get_schedule_e_tax_pack(all_transactions, year="All")
        taxes_rows = PortfolioEngine.get_taxes_and_compliance_ledger(all_transactions)
        kids_rows = PortfolioEngine.get_kids_and_529_ledger(all_transactions)
        india_rows = PortfolioEngine.get_india_remittances_ledger(all_transactions)
        recurring_bills_rows = PortfolioEngine.get_recurring_bills_radar(all_transactions)

        with pd.ExcelWriter(output_file, engine="openpyxl") as writer:
            # 1. Executive Summary & Cash Flow
            kpi_rows = [
                {"Year": "All Years", "Period": "All Time (2024-2026)", "Gross Spend ($)": sum_all.gross_merchant_spend, "Returns / Refunds ($)": -sum_all.total_returns, "Net Card Spend ($)": sum_all.net_merchant_spend, "Bank Direct Spends ($)": sum_all.total_bank_direct_spends, "Total Bank Deposits ($)": sum_all.total_bank_deposits, "Card Payments ($)": sum_all.total_card_payments, "Fees ($)": sum_all.total_fees_interest},
                {"Year": "2026", "Period": "Year 2026 (YTD)", "Gross Spend ($)": sum_2026.gross_merchant_spend, "Returns / Refunds ($)": -sum_2026.total_returns, "Net Card Spend ($)": sum_2026.net_merchant_spend, "Bank Direct Spends ($)": sum_2026.total_bank_direct_spends, "Total Bank Deposits ($)": sum_2026.total_bank_deposits, "Card Payments ($)": sum_2026.total_card_payments, "Fees ($)": sum_2026.total_fees_interest},
                {"Year": "2025", "Period": "Year 2025", "Gross Spend ($)": sum_2025.gross_merchant_spend, "Returns / Refunds ($)": -sum_2025.total_returns, "Net Card Spend ($)": sum_2025.net_merchant_spend, "Bank Direct Spends ($)": sum_2025.total_bank_direct_spends, "Total Bank Deposits ($)": sum_2025.total_bank_deposits, "Card Payments ($)": sum_2025.total_card_payments, "Fees ($)": sum_2025.total_fees_interest},
            ]
            _with_year_col(pd.DataFrame(kpi_rows)).to_excel(writer, sheet_name="Executive Summary", index=False)

            # 2. Income vs Spend Tally (Monthly Waterfall)
            _with_year_col(pd.DataFrame(waterfall_rows)).to_excel(writer, sheet_name="Income vs Spend Tally", index=False)

            # 3. Spend by Person & Joint (Vertical layout: one row per Year / Month / Owner)
            df_outflows = df[df["Type"].isin(["merchant_spend", "direct_transfer_spend"])].copy()
            if not df_outflows.empty:
                vertical_person = (
                    df_outflows.groupby(["Year", "Month", "Owner"], as_index=False)
                    .agg(**{
                        "Spend ($)": ("Amount ($)", "sum"),
                        "Transaction Count": ("Amount ($)", "count"),
                    })
                )
                monthly_totals = vertical_person.groupby("Month")["Spend ($)"].transform("sum")
                vertical_person["Share of Monthly Spend (%)"] = (
                    (vertical_person["Spend ($)"] / monthly_totals * 100).where(monthly_totals > 0, 0.0)
                ).round(1)
                vertical_person["Spend ($)"] = vertical_person["Spend ($)"].round(2)
                vertical_person = vertical_person[
                    ["Year", "Month", "Owner", "Spend ($)", "Share of Monthly Spend (%)", "Transaction Count"]
                ].sort_values(["Month", "Spend ($)"], ascending=[False, False])
                vertical_person.to_excel(writer, sheet_name="Spend by Person & Joint", index=False)

            # 4. Salaries & Payroll
            _with_year_col(pd.DataFrame(salary_rows)).to_excel(writer, sheet_name="Salaries & Payroll", index=False)

            # 5. Rental - RTP
            _with_year_col(pd.DataFrame(rtp_data["rows"])).to_excel(writer, sheet_name="Rental - RTP", index=False)

            # 6. Rental - Austin
            _with_year_col(pd.DataFrame(austin_data["rows"])).to_excel(writer, sheet_name="Rental - Austin", index=False)

            # 7. Primary Home (39337)
            _with_year_col(pd.DataFrame(home_39337_rows)).to_excel(writer, sheet_name="Primary Home (39337)", index=False)

            # 8. Rental Schedule E Tax Pack
            _with_year_col(pd.DataFrame(schedule_e_rows)).to_excel(writer, sheet_name="Rental Schedule E Tax Pack", index=False)

            # 9. Taxes & Compliance
            _with_year_col(pd.DataFrame(taxes_rows)).to_excel(writer, sheet_name="Taxes & Compliance", index=False)

            # 10. Kids & 529 Plans
            _with_year_col(pd.DataFrame(kids_rows)).to_excel(writer, sheet_name="Kids & 529 Plans", index=False)

            # 11. India Remittances
            _with_year_col(pd.DataFrame(india_rows)).to_excel(writer, sheet_name="India Remittances", index=False)

            # 12. Recurring Bills & Subscriptions
            _with_year_col(pd.DataFrame(recurring_bills_rows)).to_excel(writer, sheet_name="Recurring Bills & Subs", index=False)

            # 13. Payment Reconciliation
            recon_rows = []
            for r in recon_summary.records:
                status_label = "✅ Matched & Reconciled" if r.reconciliation_status == ReconciliationStatus.MATCHED else ("⚠️ Unmatched Card Payment" if r.reconciliation_status == ReconciliationStatus.UNMATCHED_CARD else "⚠️ Unmatched Bank Transfer")
                recon_rows.append({
                    "Reconciliation Status": status_label,
                    "Card Date": r.card_date or "—",
                    "Card Institution": r.card_institution or "—",
                    "Card Payoff Amount ($)": r.card_amount if r.card_amount is not None else 0.0,
                    "Bank Date": r.bank_date or "—",
                    "Bank Institution": r.bank_institution or "—",
                    "Bank Debit Amount ($)": r.bank_amount if r.bank_amount is not None else 0.0,
                    "Date Diff (Days)": r.date_difference_days if r.date_difference_days is not None else "—",
                    "Card Description": r.card_description or "—",
                    "Bank Description": r.bank_description or "—"
                })
            _with_year_col(pd.DataFrame(recon_rows)).to_excel(writer, sheet_name="Payment Reconciliation", index=False)

            # 14. Bank Direct Spends
            bank_direct_rows = []
            for b in sum_all.bank_direct_spends:
                u_note, _ = UserNotesManager.resolve_note_and_entity("", b.description, b.recipient)
                bank_direct_rows.append({
                    "Date": b.date,
                    "Institution": b.institution.value,
                    "Account": b.account_name,
                    "Recipient / Payee": b.recipient,
                    "Category": b.category,
                    "Amount ($)": b.amount,
                    "Transfer Type": b.transfer_type,
                    "User Notes / Reason": u_note,
                    "Description": b.description
                })
            _with_year_col(pd.DataFrame(bank_direct_rows)).to_excel(writer, sheet_name="Bank Direct Spends", index=False)

            # 15. Monthly by Card Provider
            months = sorted(list({t.date[:7] for t in all_transactions}))
            monthly_provider_rows = []
            for m in months:
                m_txs = [t for t in all_transactions if t.date.startswith(m)]
                m_sum = TallyEngine.generate_summary(m_txs, period_label=m)
                row = {
                    "Year": m[:4],
                    "Month": m,
                    "Total Transactions": m_sum.total_transactions,
                }
                for inst_name in ["Citi Card", "American Express", "Discover", "Wells Fargo Credit"]:
                    row[f"{inst_name} Spend ($)"] = m_sum.institution_breakdown.get(inst_name, {}).get("spend", 0.0)
                row["Total Gross Spend ($)"] = m_sum.gross_merchant_spend
                row["Total Returns ($)"] = -m_sum.total_returns
                row["Net Merchant Spend ($)"] = m_sum.net_merchant_spend
                row["Card Payoff Payments ($)"] = m_sum.total_card_payments
                monthly_provider_rows.append(row)
            _with_year_col(pd.DataFrame(monthly_provider_rows)).to_excel(writer, sheet_name="Monthly by Card Provider", index=False)

            # 16. Monthly by Category (filterable by Year)
            df_spend = df[df["Type"] == "merchant_spend"].copy()
            if not df_spend.empty:
                df_spend["CalMonth"] = df_spend["Month"].str[5:7]
                month_name_map = {
                    "01": "Jan", "02": "Feb", "03": "Mar", "04": "Apr",
                    "05": "May", "06": "Jun", "07": "Jul", "08": "Aug",
                    "09": "Sep", "10": "Oct", "11": "Nov", "12": "Dec",
                }
                pvt_category = df_spend.pivot_table(
                    index=["Year", "Category"],
                    columns="CalMonth",
                    values="Amount ($)",
                    aggfunc="sum",
                    fill_value=0.0
                ).reset_index()
                cat_m_cols = sorted([c for c in pvt_category.columns if c not in ("Year", "Category")])
                pvt_category["Total Year Spend ($)"] = pvt_category[cat_m_cols].sum(axis=1).round(2)
                ordered_cat_cols = ["Year", "Category", "Total Year Spend ($)"] + cat_m_cols
                pvt_category = pvt_category[ordered_cat_cols].sort_values(
                    ["Year", "Total Year Spend ($)"], ascending=[False, False]
                )
                pvt_category = pvt_category.rename(columns=month_name_map)
                pvt_category.to_excel(writer, sheet_name="Monthly by Category", index=False)
            else:
                pd.DataFrame(columns=["Year", "Category", "Total Year Spend ($)"]).to_excel(writer, sheet_name="Monthly by Category", index=False)

            # 17. All Transactions (Master searchable ledger)
            df_all_txs = _with_year_col(df.sort_values("Date", ascending=False).copy())
            df_all_txs.to_excel(writer, sheet_name="All Transactions", index=False)

            # 18. Account Statement Recency (Last Loaded Month for each account)
            recency_rows = PortfolioEngine.get_account_statement_recency(all_transactions)
            if recency_rows:
                df_recency = pd.DataFrame([{
                    "Account / Card": r["Account / Card"],
                    "Owner": r["Owner"],
                    "Institution": r["Institution"],
                    "Account Number": r["Account Number"],
                    "Last Loaded Month": r["Last Loaded Month"],
                    "Last Loaded Period": r["Last Loaded Period"],
                    "Latest Transaction Date": r["Latest Transaction Date"],
                    "Last Statement File": r["Last Statement File"],
                    "Total Months Covered": r["Total Months Covered"],
                    "History Coverage Span": r["History Span"],
                    "Total Transactions": r["Total Transactions"],
                    "Status": r["Status"]
                } for r in recency_rows])
                _with_year_col(df_recency).to_excel(writer, sheet_name="Account Statement Recency", index=False)

            # 19. Statement-wise Debits & Credits (Monthly physical reconciliation ledger)
            recon_rows = PortfolioEngine.get_statement_wise_reconciliation_ledger(all_transactions)
            if recon_rows:
                df_recon = pd.DataFrame([{
                    "Period (Month)": r["Period"],
                    "Person / Owner": r["Owner"],
                    "Institution": r["Institution"],
                    "Account Name / Number": r["Account"],
                    "Statement / Source File": r["Statement File"],
                    "Transaction Count": r["Tx Count"],
                    "Total Credits ($)": r["Total Credits ($)"],
                    "Total Debits ($)": r["Total Debits ($)"],
                    "Net Statement Change ($)": r["Net Statement Change ($)"],
                    "Validation Status": r["Validation Status"]
                } for r in recon_rows])
                _with_year_col(df_recon).to_excel(writer, sheet_name="Statement Debits & Credits", index=False)

            # 20. Statement Audits & Checksums
            from app.storage import Storage
            audits_list = Storage().get_statement_audits()
            if audits_list:
                df_audits = pd.DataFrame([{
                    "Statement ID": a["statement_id"],
                    "Source Statement File": a["filename"],
                    "Institution": a["institution"],
                    "Account Number / Subtype": a["account_number"],
                    "Owner Attribution": a["owner"],
                    "Period": a["period"],
                    "Transaction Count": a["tx_count"],
                    "Sum of Credits ($)": a["total_credits"],
                    "Sum of Debits ($)": a["total_debits"],
                    "Net Amount ($)": a["net_amount"],
                    "Audit Status": a["audit_status"],
                    "Audit Checksum": a["checksum"],
                    "Processed At": a["processed_at"]
                } for a in audits_list])
                _with_year_col(df_audits).to_excel(writer, sheet_name="Statement Audits & Checksums", index=False)

            # 21+. Calendar-Year Transaction Register sheets (chronological, color-coded by month)
            unmatched_payment_keys = set()
            for r in recon_summary.records:
                if r.reconciliation_status == ReconciliationStatus.UNMATCHED_CARD and r.card_date and r.card_amount is not None:
                    unmatched_payment_keys.add((r.card_date, round(abs(r.card_amount), 2)))
                elif r.reconciliation_status == ReconciliationStatus.UNMATCHED_BANK and r.bank_date and r.bank_amount is not None:
                    unmatched_payment_keys.add((r.bank_date, round(abs(r.bank_amount), 2)))

            short_account_map = {
                "Bank of America": "BofA",
                "Citi Card": "Citi",
                "American Express": "Amex",
                "Chase Bank": "Chase",
                "Wells Fargo Credit": "Wells Fargo",
                "Wells Fargo Bank": "Wells Fargo Bank",
                "DCU": "DCU",
                "Discover": "Discover",
                "Other": "Other",
            }

            def _friendly_tx_type(t: Transaction) -> str:
                cat_u = (t.category or "").upper()
                desc_u = (t.description or "").upper()
                if any(k in cat_u for k in ("INVEST", "529", "DIVIDEND")) or "SCHOLARSHARE" in desc_u:
                    return "Investment"
                if t.tx_type in (TransactionType.INCOME_DEPOSIT, TransactionType.RETURN):
                    return "Income/Refund"
                if t.tx_type in (TransactionType.CARD_PAYMENT, TransactionType.BANK_CARD_PAYOFF, TransactionType.INTERNAL_TRANSFER):
                    return "CC Payment/Transfer"
                if t.tx_type == TransactionType.FEE_INTEREST:
                    return "Fee/Interest"
                return "Expense"

            years_present = sorted({t.date[:4] for t in all_transactions if t.date and len(t.date) >= 4 and t.date[:4].isdigit()}, reverse=True)
            register_sheet_names = []
            for yr in years_present:
                yr_txs = sorted([t for t in all_transactions if t.date.startswith(yr)], key=lambda x: (x.date, x.institution.value, x.description))
                reg_rows = []
                for t in yr_txs:
                    is_unmatched = (
                        t.tx_type in (TransactionType.CARD_PAYMENT, TransactionType.BANK_CARD_PAYOFF)
                        and (t.date, round(abs(t.amount), 2)) in unmatched_payment_keys
                    )
                    status_val = "Pending" if (is_unmatched or t.status != "posted" or t.category == "Uncategorized") else "Matched"
                    reg_rows.append({
                        "Year": yr,
                        "Date": t.date,
                        "Month": t.date[:7],
                        "Account/Card": short_account_map.get(t.institution.value, t.institution.value),
                        "Merchant / Description": t.merchant_name or t.description,
                        "Category": t.category,
                        "Transaction Type": _friendly_tx_type(t),
                        "Amount": round(abs(t.amount), 2) if t.tx_type != TransactionType.RETURN else -round(abs(t.amount), 2),
                        "Reconciled Status": status_val,
                        "Notes": t.details.get("user_note", "") or t.description,
                    })
                s_name = f"Register {yr}"
                pd.DataFrame(reg_rows).to_excel(writer, sheet_name=s_name, index=False)
                register_sheet_names.append(s_name)

        # Apply Green Color Coding to "Payment Reconciliation", "Income vs Spend Tally", "Salaries & Payroll", "Account Statement Recency", and "Statement Debits & Credits" sheets
        wb = openpyxl.load_workbook(output_file)
        green_fill = PatternFill(start_color="D4EDDA", end_color="D4EDDA", fill_type="solid")
        green_font = Font(color="155724", bold=True)
        border_side = Side(style="thin", color="C3E6CB")
        green_border = Border(top=border_side, bottom=border_side, left=border_side, right=border_side)

        for sheet_name in ["Payment Reconciliation", "Income vs Spend Tally", "Salaries & Payroll", "Account Statement Recency", "Statement Debits & Credits", "Statement Audits & Checksums"]:
            if sheet_name in wb.sheetnames:
                ws = wb[sheet_name]
                for row in ws.iter_rows(min_row=2, max_row=ws.max_row, min_col=1, max_col=ws.max_column):
                    row_texts = [str(c.value) for c in row if c.value is not None]
                    if any(k in t for t in row_texts for k in ["Matched", "Tallied", "Reconciled", "Balanced", "Verified"]):
                        for cell in row:
                            cell.fill = green_fill
                            cell.font = green_font
                            cell.border = green_border

        # Style Calendar-Year Register sheets (deep teal header, pastel color per month, status pills, dropdowns)
        from openpyxl.worksheet.datavalidation import DataValidation

        month_fills = {
            "01": PatternFill(start_color="E8F4F8", end_color="E8F4F8", fill_type="solid"),  # Ice Blue
            "02": PatternFill(start_color="F3EAF8", end_color="F3EAF8", fill_type="solid"),  # Soft Lavender
            "03": PatternFill(start_color="E8F5E9", end_color="E8F5E9", fill_type="solid"),  # Mint Green
            "04": PatternFill(start_color="FFF8E1", end_color="FFF8E1", fill_type="solid"),  # Soft Cream
            "05": PatternFill(start_color="FCE4EC", end_color="FCE4EC", fill_type="solid"),  # Blush Pink
            "06": PatternFill(start_color="E0F7FA", end_color="E0F7FA", fill_type="solid"),  # Pale Aqua
            "07": PatternFill(start_color="FFF3E0", end_color="FFF3E0", fill_type="solid"),  # Soft Peach
            "08": PatternFill(start_color="EDE7F6", end_color="EDE7F6", fill_type="solid"),  # Light Lilac
            "09": PatternFill(start_color="F1F8E9", end_color="F1F8E9", fill_type="solid"),  # Pale Sage
            "10": PatternFill(start_color="FBE9E7", end_color="FBE9E7", fill_type="solid"),  # Soft Coral
            "11": PatternFill(start_color="E3F2FD", end_color="E3F2FD", fill_type="solid"),  # Sky Tint
            "12": PatternFill(start_color="F5F5F5", end_color="F5F5F5", fill_type="solid"),  # Light Mist
        }
        header_fill = PatternFill(start_color="006B75", end_color="006B75", fill_type="solid")
        header_font = Font(color="FFFFFF", bold=True, size=11)
        matched_fill = PatternFill(start_color="57BB8A", end_color="57BB8A", fill_type="solid")
        matched_font = Font(color="0B4F2C", bold=True)
        pending_fill = PatternFill(start_color="FFD666", end_color="FFD666", fill_type="solid")
        pending_font = Font(color="7A4F01", bold=True)
        thin_gray = Side(style="thin", color="D9E2E6")
        month_sep = Side(style="medium", color="006B75")

        col_widths = {
            "A": 8,   # Year
            "B": 13,  # Date
            "C": 10,  # Month
            "D": 18,  # Account/Card
            "E": 34,  # Merchant / Description
            "F": 26,  # Category
            "G": 20,  # Transaction Type
            "H": 14,  # Amount
            "I": 18,  # Reconciled Status
            "J": 48,  # Notes
        }

        for s_name in register_sheet_names:
            if s_name not in wb.sheetnames:
                continue
            ws = wb[s_name]
            ws.freeze_panes = "A2"
            ws.auto_filter.ref = f"A1:J{ws.max_row}"
            ws.row_dimensions[1].height = 26

            for cell in ws[1]:
                cell.fill = header_fill
                cell.font = header_font
                cell.alignment = Alignment(vertical="center", horizontal="left")

            for col_letter, width in col_widths.items():
                ws.column_dimensions[col_letter].width = width

            prev_month = None
            for row_idx in range(2, ws.max_row + 1):
                month_val = str(ws.cell(row=row_idx, column=3).value or "")
                mm = month_val[5:7] if len(month_val) >= 7 else ""
                row_fill = month_fills.get(mm)
                is_new_month = (prev_month is not None and month_val != prev_month)
                prev_month = month_val

                top_border = month_sep if is_new_month else thin_gray
                row_border = Border(top=top_border, bottom=thin_gray, left=thin_gray, right=thin_gray)

                for col_idx in range(1, 11):
                    cell = ws.cell(row=row_idx, column=col_idx)
                    if row_fill:
                        cell.fill = row_fill
                    cell.border = row_border
                    cell.alignment = Alignment(vertical="center")

                # Amount formatting
                amt_cell = ws.cell(row=row_idx, column=8)
                amt_cell.number_format = "$#,##0.00;-$#,##0.00;$0.00"
                amt_cell.alignment = Alignment(vertical="center", horizontal="right")

                # Reconciled Status pill styling
                st_cell = ws.cell(row=row_idx, column=9)
                st_cell.alignment = Alignment(vertical="center", horizontal="center")
                if str(st_cell.value) == "Matched":
                    st_cell.fill = matched_fill
                    st_cell.font = matched_font
                elif str(st_cell.value) == "Pending":
                    st_cell.fill = pending_fill
                    st_cell.font = pending_font

            if ws.max_row >= 2:
                dv_acct = DataValidation(
                    type="list",
                    formula1='"BofA,Citi,Amex,Chase,Wells Fargo,Wells Fargo Bank,DCU,Discover,Other"',
                    allow_blank=True,
                )
                dv_type = DataValidation(
                    type="list",
                    formula1='"Expense,Income/Refund,CC Payment/Transfer,Investment,Fee/Interest"',
                    allow_blank=True,
                )
                dv_status = DataValidation(type="list", formula1='"Matched,Pending"', allow_blank=True)
                ws.add_data_validation(dv_acct)
                ws.add_data_validation(dv_type)
                ws.add_data_validation(dv_status)
                dv_acct.add(f"D2:D{ws.max_row}")
                dv_type.add(f"G2:G{ws.max_row}")
                dv_status.add(f"I2:I{ws.max_row}")

        wb.save(output_file)
        return output_file
