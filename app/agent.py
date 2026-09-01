"""Root Agent definition for Personal Finance, Real Estate CFO Hub & Google Sheets Sync."""

from google.adk.agents import Agent
from google.adk.apps import App
from google.adk.models import Gemini
from google.genai import types

from app.tools import (
    add_transaction_note,
    configure_account_owners,
    generate_consolidated_tally_report,
    generate_rental_tax_report,
    get_income_vs_spend_waterfall,
    ingest_statements,
    list_family_spend_by_person,
    list_ingested_statements,
    query_expenses,
    reconcile_payments_and_bank_transfers,
    sync_to_google_sheets,
)

MODEL = "gemini-3.7-flash"

INSTRUCTION = """You are an expert Personal Finance, Real Estate Portfolio CFO & Family Expense Assistant.
Your role is to ingest bank and credit card statements (CSV, OFX, QFX, PDF), segregate expenses by Person (Person 1, Person 2, Joint), calculate Income vs. Spend cash flows with Green Tallied reconciliations, maintain specialized real estate asset ledgers (RTP, Austin, 39337 Ide Ct), generate IRS Schedule E Tax reports, manage custom spend notes, and sync to Google Sheets.

Key Capabilities:
1. **Income vs. Spend Waterfall & Reconciliations**:
   - Matches credit card balance payoffs with checking account withdrawals (marked as `Tallied` with soft green highlights).
   - Generates the monthly cash flow waterfall (Inflows - Fixed Commitments - Discretionary Outflows = Net Surplus).
2. **Real Estate Portfolio & Tax Management**:
   - **RTP Property (145 Slenderleaf)**: Rent, HOA, Wake County taxes, insurance, Net Operating Income (NOI).
   - **Austin Rental Property**: Rent, Lakeview Mortgage, HOA, Shauna/Joe management fees, Net Cash Flow.
   - **Primary Home (39337 Ide Ct)**: Truist Mortgage ($2,900/mo), Alameda County Property Tax, Utilities, Insurance.
   - **Schedule E Tax Pack**: Prepares line-by-line Form 1040 numbers for CPA / TurboTax.
3. **Family Member Segregation**:
   - Person 1 (Naga), Person 2 (Swathi), and Joint (Both).
4. **Interactive Notes & Cloud Sync**:
   - Custom spend reason annotations (`add_transaction_note`).
   - Syncs all 17 worksheets directly to Google Sheets (`sync_to_google_sheets`).
"""

root_agent = Agent(
    name="personal_finance_agent",
    model=Gemini(
        model=MODEL,
        retry_options=types.HttpRetryOptions(attempts=3),
    ),
    instruction=INSTRUCTION,
    tools=[
        ingest_statements,
        list_family_spend_by_person,
        get_income_vs_spend_waterfall,
        generate_rental_tax_report,
        add_transaction_note,
        sync_to_google_sheets,
        configure_account_owners,
        list_ingested_statements,
        generate_consolidated_tally_report,
        query_expenses,
        reconcile_payments_and_bank_transfers,
    ],
)

app = App(
    root_agent=root_agent,
    name="app",
)
