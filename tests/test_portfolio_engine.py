"""Unit tests for PortfolioEngine, UserNotesManager, and 17-sheet master workbook."""

import tempfile
from pathlib import Path
import openpyxl
import pytest

from app.models import Account, CardInstitution, Transaction, TransactionType
from app.portfolio_engine import PortfolioEngine
from app.tally_engine import TallyEngine
from app.user_notes import UserNotesManager


def create_sample_tx(
    tx_id: str,
    date: str,
    amount: float,
    desc: str,
    inst: CardInstitution = CardInstitution.WELLS_FARGO_BANK,
    tx_type: TransactionType = TransactionType.DIRECT_TRANSFER_SPEND
) -> Transaction:
    return Transaction(
        id=tx_id,
        account_id=f"acc_{inst.name.lower()}",
        institution=inst,
        date=date,
        amount=amount,
        raw_amount=-amount if tx_type != TransactionType.INCOME_DEPOSIT else amount,
        description=desc,
        merchant_name=desc.split()[0],
        category="General",
        tx_type=tx_type,
        owner="Joint (Both)",
        details={"source_file": "sample.csv"}
    )


def test_portfolio_engine_calculations():
    txs = [
        create_sample_tx("t1", "2026-08-01", 3500.0, "CISCO SYSTEMS DIRECT DEP", CardInstitution.CHASE, TransactionType.INCOME_DEPOSIT),
        create_sample_tx("t2", "2026-08-02", 2150.00, "RTP RENT 1044 DEPOSIT", CardInstitution.WELLS_FARGO_BANK, TransactionType.INCOME_DEPOSIT),
        create_sample_tx("t3", "2026-08-03", 212.65, "BILL PAY MORRIS PLACE HOA", CardInstitution.WELLS_FARGO_BANK, TransactionType.DIRECT_TRANSFER_SPEND),
        create_sample_tx("t4", "2026-08-05", 2399.99, "ZELLE FROM DONOHUE RENT 145 SLENDERLEAF", CardInstitution.WELLS_FARGO_BANK, TransactionType.INCOME_DEPOSIT),
        create_sample_tx("t5", "2026-08-06", 2500.0, "LAKEVIEW MORTGAGE AUSTIN", CardInstitution.WELLS_FARGO_BANK, TransactionType.DIRECT_TRANSFER_SPEND),
        create_sample_tx("t6", "2026-08-10", 2900.0, "TRUIST MORTG OLB MTGPMT", CardInstitution.WELLS_FARGO_BANK, TransactionType.DIRECT_TRANSFER_SPEND),
        create_sample_tx("t7", "2026-08-12", 260.0, "SCHOLARSHARE TANISHKA 529", CardInstitution.BANK_OF_AMERICA, TransactionType.DIRECT_TRANSFER_SPEND),
        create_sample_tx("t8", "2026-08-15", 3000.0, "REMITLY INDIA TRANSFER", CardInstitution.WELLS_FARGO_BANK, TransactionType.DIRECT_TRANSFER_SPEND),
    ]

    # 1. Salaries
    sals = PortfolioEngine.get_salaries_and_payroll(txs)
    assert len(sals) == 1
    assert sals[0]["Net Deposit ($)"] == 3500.0

    # 2. RTP Rental (1044)
    rtp = PortfolioEngine.get_rental_rtp_ledger(txs)
    assert rtp["total_income"] == 2150.00
    assert rtp["total_expense"] == 212.65
    assert rtp["net_noi"] == 1937.35
    assert rtp["rows"][0]["User Notes"] == "RTP 1044"

    # 3. Austin Rental (145 Slenderleaf)
    aus = PortfolioEngine.get_rental_austin_ledger(txs)
    assert aus["total_income"] == 2399.99
    assert aus["total_expense"] == 2500.0
    assert aus["rows"][0]["User Notes"] == "Austin (145 Slenderleaf Dr)"

    # 4. Primary Home
    home = PortfolioEngine.get_primary_home_39337_ledger(txs)
    assert len(home) == 1
    assert home[0]["Amount ($)"] == 2900.0

    # 5. Schedule E
    sched_e = PortfolioEngine.get_schedule_e_tax_pack(txs, year="2026")
    assert len(sched_e) > 0

    # 6. Kids & 529
    kids = PortfolioEngine.get_kids_and_529_ledger(txs)
    assert len(kids) == 1
    assert kids[0]["Amount ($)"] == 260.0

    # 7. India Remittance
    india = PortfolioEngine.get_india_remittances_ledger(txs)
    assert len(india) == 1
    assert india[0]["Amount (USD)"] == 3000.0

    # 8. Waterfall
    waterfall = PortfolioEngine.get_income_vs_spend_waterfall(txs)
    assert len(waterfall) == 1
    assert waterfall[0]["Month"] == "2026-08"
    assert waterfall[0]["Payroll ($)"] == 3500.0
    assert waterfall[0]["Cisco Payroll for Naga ($)"] == 3500.0
    assert waterfall[0]["Z Payroll for Swathi ($)"] == 0.0
    assert waterfall[0]["Rental Incomes ($)"] == 4549.99
    assert waterfall[0]["RTP Rent ($)"] == 2150.00
    assert waterfall[0]["Austin Rent ($)"] == 2399.99
    assert waterfall[0]["Tally Status"] == "✅ Tallied"


def test_user_notes_manager():
    UserNotesManager.set_note_for_tx("tx_test_99", "Custom Dinner with Friends")
    note, _ = UserNotesManager.resolve_note_and_entity("tx_test_99", "SAMPLE RESTAURANT")
    assert note == "Custom Dinner with Friends"

    # Default rule
    note_def, ent_def = UserNotesManager.resolve_note_and_entity("tx_other", "TRUIST MORTGAGE PAYMENT")
    assert "39337" in note_def


def test_17_sheet_master_workbook_generation():
    with tempfile.TemporaryDirectory() as tmpdir:
        excel_path = Path(tmpdir) / "master_test.xlsx"
        txs = [
            create_sample_tx("t1", "2026-08-01", 3500.0, "CISCO SYSTEMS DIRECT DEP", CardInstitution.CHASE, TransactionType.INCOME_DEPOSIT),
            create_sample_tx("t2", "2026-08-02", 2150.00, "RTP RENT 1044 DEPOSIT", CardInstitution.WELLS_FARGO_BANK, TransactionType.INCOME_DEPOSIT),
            create_sample_tx("t3", "2026-08-03", 212.65, "BILL PAY MORRIS PLACE HOA", CardInstitution.WELLS_FARGO_BANK, TransactionType.DIRECT_TRANSFER_SPEND),
            create_sample_tx("t4", "2026-08-05", 2399.99, "ZELLE FROM DONOHUE RENT 145 SLENDERLEAF", CardInstitution.WELLS_FARGO_BANK, TransactionType.INCOME_DEPOSIT),
            create_sample_tx("t5", "2026-08-06", 2500.0, "LAKEVIEW MORTGAGE AUSTIN", CardInstitution.WELLS_FARGO_BANK, TransactionType.DIRECT_TRANSFER_SPEND),
            create_sample_tx("t6", "2026-08-10", 2900.0, "TRUIST MORTG OLB MTGPMT", CardInstitution.WELLS_FARGO_BANK, TransactionType.DIRECT_TRANSFER_SPEND),
        ]
        TallyEngine.generate_master_excel_workbook(txs, excel_path)

        assert excel_path.exists()
        wb = openpyxl.load_workbook(excel_path)
        expected_sheets = [
            "Executive Summary",
            "Income vs Spend Tally",
            "Spend by Person & Joint",
            "Salaries & Payroll",
            "Rental - RTP",
            "Rental - Austin",
            "Primary Home (39337)",
            "Rental Schedule E Tax Pack",
            "Taxes & Compliance",
            "Kids & 529 Plans",
            "India Remittances",
            "Recurring Bills & Subs",
            "Payment Reconciliation",
            "Bank Direct Spends",
            "Monthly by Card Provider",
            "Monthly by Category",
            "All Transactions"
        ]
        for s in expected_sheets:
            assert s in wb.sheetnames, f"Missing expected sheet: {s}"
