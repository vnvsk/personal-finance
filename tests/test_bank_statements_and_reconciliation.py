"""Unit tests for Bank Statement Parsers (BofA, WF Bank, DCU PDF) and Payment Reconciliation."""

import tempfile
from pathlib import Path
import openpyxl
import pytest

from app.models import CardInstitution, ReconciliationStatus, TransactionType
from app.parsers.bofa_parser import BofAParser
from app.parsers.dcu_pdf_parser import DCUPDFParser
from app.parsers.statement_manager import StatementManager
from app.parsers.wf_bank_parser import WFBankParser
from app.reconciliation_engine import ReconciliationEngine
from app.storage import Storage
from app.tally_engine import TallyEngine


def test_bofa_parser():
    sample_file = Path(__file__).resolve().parent.parent / "statements" / "samples" / "bofa_checking_sample_2026_08.csv"
    assert sample_file.exists()

    is_bofa, subtype = BofAParser.detect_bofa_csv(sample_file)
    assert is_bofa is True

    txs = BofAParser.parse(sample_file)
    assert len(txs) == 9

    # Verify classifications
    citi_payoffs = [t for t in txs if t["tx_type"] == TransactionType.BANK_CARD_PAYOFF]
    assert len(citi_payoffs) >= 3  # $473.91, $374.93, $2231.79

    direct_spends = [t for t in txs if t["tx_type"] == TransactionType.DIRECT_TRANSFER_SPEND]
    assert any("Electrician" in t["description"] or "LANDLORD" in t["description"] for t in direct_spends)

    income = [t for t in txs if t["tx_type"] == TransactionType.INCOME_DEPOSIT]
    assert any("PAYROLL" in t["description"] for t in income)


def test_wf_bank_parser():
    sample_file = Path(__file__).resolve().parent.parent / "statements" / "samples" / "wf_checking_sample_2026_08.csv"
    assert sample_file.exists()

    is_wf, subtype = WFBankParser.detect_wf_bank_csv(sample_file)
    assert is_wf is True

    txs = WFBankParser.parse(sample_file)
    assert len(txs) == 4
    assert any(t["tx_type"] == TransactionType.BANK_CARD_PAYOFF for t in txs)


def test_dcu_pdf_parser():
    sample_pdf = Path(__file__).resolve().parent.parent / "statements" / "samples" / "stmt_20260731.pdf"
    assert sample_pdf.exists()

    is_dcu = DCUPDFParser.detect_dcu_pdf(sample_pdf)
    assert is_dcu is True

    txs = DCUPDFParser.parse(sample_pdf)
    assert len(txs) >= 5

    # Check Cisco payroll in DCU July statement ($300.00)
    cisco_deposits = [t for t in txs if "300.0" in str(t["amount"]) or "300.00" in str(t["amount"])]
    assert len(cisco_deposits) == 3
    assert all(t["tx_type"] == TransactionType.INCOME_DEPOSIT for t in cisco_deposits)


def test_chase_pdf_parser():
    from app.parsers.chase_pdf_parser import ChasePDFParser
    sample_pdf = Path(__file__).resolve().parent.parent / "statements" / "samples" / "20260731-statements-0150-.pdf"
    assert sample_pdf.exists()

    is_chase = ChasePDFParser.detect_chase_pdf(sample_pdf)
    assert is_chase is True

    txs = ChasePDFParser.parse(sample_pdf)
    assert len(txs) == 8

    # Verify payroll deposits
    payroll = [t for t in txs if "Cisco" in t["description"]]
    assert len(payroll) == 3
    assert all(t["tx_type"] == TransactionType.INCOME_DEPOSIT for t in payroll)

    # Verify mortgage debit
    mortgage = [t for t in txs if "Truist" in t["description"]]
    assert len(mortgage) == 1
    assert mortgage[0]["amount"] == "2900.0" or mortgage[0]["amount"] == "2900.00"
    assert mortgage[0]["tx_type"] == TransactionType.DIRECT_TRANSFER_SPEND


def test_payment_reconciliation_and_green_excel():
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test_recon.db"
        storage = Storage(db_path=db_path)
        mgr = StatementManager(storage=storage)

        samples_dir = Path(__file__).resolve().parent.parent / "statements" / "samples"
        res = mgr.ingest_directory(samples_dir, archive_processed=False)
        assert res["success"] is True

        all_txs = storage.get_transactions()
        card_txs = [t for t in all_txs if t.institution in (CardInstitution.CITI, CardInstitution.AMEX, CardInstitution.DISCOVER, CardInstitution.WELLS_FARGO_CREDIT)]
        bank_txs = [t for t in all_txs if t.details.get("is_bank_account")]

        recon = ReconciliationEngine.reconcile(card_txs, bank_txs, period_label="August 2026")
        assert recon.matched_count >= 1

        matched_recs = [r for r in recon.records if r.reconciliation_status == ReconciliationStatus.MATCHED]
        assert len(matched_recs) >= 1

        # Test Master Excel Generation and Green Highlight
        excel_path = Path(tmpdir) / "test_master.xlsx"
        TallyEngine.generate_master_excel_workbook(all_txs, excel_path)
        assert excel_path.exists()

        wb = openpyxl.load_workbook(excel_path)
        assert "Payment Reconciliation" in wb.sheetnames
        assert "Bank Direct Spends" in wb.sheetnames

        ws = wb["Payment Reconciliation"]
        # Verify green cell formatting on matched row
        found_green_row = False
        for row in ws.iter_rows(min_row=2, max_row=ws.max_row):
            if row[0].value and "Matched" in str(row[0].value):
                fill_color = row[0].fill.start_color.rgb
                if fill_color and ("D4EDDA" in fill_color.upper() or "D4EDDA" in str(fill_color)):
                    found_green_row = True
                    break
        assert found_green_row is True
