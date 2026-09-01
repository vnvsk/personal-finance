# Personal Finance Agent: Multi-Card Statement Ingestion & Tally Consolidation

An AI Agent built with Google Agent Development Kit (ADK) and scaffolded via `agents-cli`. It ingests monthly bank statements (**CSV**, **OFX**, **QFX**) for **Citi Card**, **American Express**, **Discover**, and **Wells Fargo Credit**, classifies transactions, and generates consolidated expense tallies.

---

## 🌟 Key Features

1. **100% Private, Direct Statement Drop Ingestion**:
   - Zero third-party aggregator dependency (no Plaid, no Teller, no monthly fees).
   - Auto-detects and parses **CSV**, **OFX**, and **QFX** files downloaded directly from Citi, Amex, Discover, and Wells Fargo.
   - Simply drop statement files into `statements/inbox/` (or run against `statements/samples/`).
2. **Clear Cash Flow & Transaction Differentiation**:
   - **Merchant Spend (Gross Purchases)**: Categorized vendor transactions.
   - **Returns & Refunds**: Isolated merchant credits to accurately compute:
     $$\text{Net Merchant Spend} = \text{Gross Spend} - \text{Returns}$$
   - **Card Payments to Providers**: Segregated credit card payoff transfers (autopay, bank transfers) so debt payments are never double-counted as expenses.
   - **Fees & Interest**: Transparent tracking of card fees and APR interest.
3. **Comprehensive Tally Reports & Multi-Format Exports**:
   - Formatted Markdown summary tables with executive KPI cards.
   - Multi-sheet Excel workbook (`.xlsx`) with dedicated sheets for Summary, Merchant Spend, Category Spend, Returns, and Card Payments.
   - Tally-ready CSV files for import into accounting ledgers.
4. **Local SQLite Persistence & Caching**:
   - Local database at `data/personal_finance.db` with deterministic deduplication and transaction indexing.

---

## 📁 Project Structure

```
personal-finance/
├── app/
│   ├── agent.py               # Main ADK agent and system prompt
│   ├── tools.py               # Tools for statement ingestion, tallying, query, and status
│   ├── models.py              # Pydantic data models (Transaction, Account, TallySummary)
│   ├── parsers/               # Statement parsers & manager
│   │   ├── csv_parser.py      # Smart CSV parser for Citi, Amex, Discover, Wells Fargo
│   │   ├── ofx_parser.py      # Universal OFX / QFX statement parser
│   │   └── statement_manager.py # Directory scanner & deduplication coordinator
│   ├── tally_engine.py        # Categorization, spend/return logic & export engine
│   ├── storage.py             # SQLite persistence and deduplication
│   ├── fast_api_app.py        # FastAPI Backend server
│   └── app_utils/             # Serving and A2A utilities
├── statements/
│   ├── inbox/                 # Drop your downloaded bank statement files here
│   └── samples/               # Built-in sample statements for Citi, Amex, Discover, Wells Fargo
├── data/                      # Local SQLite database storage
├── exports/                   # Exported Excel, CSV, and Markdown tally reports
├── tests/                     # Unit and integration test suite
├── GEMINI.md                  # Development guidelines
└── pyproject.toml             # Dependencies (ADK, pandas, openpyxl, etc.)
```

---

## 🚀 Quick Start

### 1. Installation & Environment Setup

```bash
# Navigate to the project directory
cd /Users/nvalluri/Documents/Projects/Personal/personal-finance

# Install dependencies using uv
uv sync
```

### 2. Ingest Statements

You can test immediately with the included sample statements:
```bash
uvx google-agents-cli run "Ingest statements from statements/samples and generate a consolidated tally report"
```

Or drop your real monthly bank statement exports (`.csv`, `.ofx`, `.qfx`) into `statements/inbox/` and run:
```bash
uvx google-agents-cli run "Ingest my statements and generate a consolidated tally report for this month"
```

### 3. Launch Interactive Playground

```bash
uvx google-agents-cli playground
```

---

## 🛠️ Available Agent Tools

- `ingest_statements(folder_path="statements")`: Scans and ingests all statement files, auto-detects card issuers, and indexes transactions.
- `list_ingested_statements`: Displays a summary of all stored credit card accounts and statement activity.
- `generate_consolidated_tally_report(period="2026-08")`: Generates the complete executive summary, merchant spend, returns ledger, and exports files to `exports/`.
- `query_expenses`: Ad-hoc search across merchants, categories, or transaction types (`merchant_spend`, `return`, `card_payment`).

---

## 🧪 Running Tests

```bash
uv run pytest tests/test_statement_parsers.py tests/test_tally_engine.py tests/unit/test_tools.py
```
