"""Unit tests for Family Spend Segregation (Person 1, Person 2, and Joint)."""

import tempfile
from pathlib import Path
import openpyxl
import pytest

from app.models import Account, CardInstitution, TransactionType
from app.ownership import OwnershipResolver
from app.storage import Storage
from app.tally_engine import TallyEngine


def test_ownership_resolver_rules():
    # 1. Test by Source File
    o1 = OwnershipResolver.resolve_owner(source_file="Amex1.csv")
    assert "Person 1" in o1

    o2 = OwnershipResolver.resolve_owner(source_file="Amex2.csv")
    assert "Person 1" in o2

    o3 = OwnershipResolver.resolve_owner(source_file="Bofa8035_2026.csv")
    assert "Person 1" in o3

    o_wf = OwnershipResolver.resolve_owner(source_file="WellsFargo_PMA_2026.csv")
    assert "Joint" in o_wf

    o_wf_cc = OwnershipResolver.resolve_owner(source_file="WF_2026.csv")
    assert "Joint" in o_wf_cc

    o_disc = OwnershipResolver.resolve_owner(source_file="Discover-AllAvailable-20260830.csv")
    assert "Person 2" in o_disc

    # 2. Test by Member Name
    o_member = OwnershipResolver.resolve_owner(source_file="Amex2.csv", member_name="SWATHI KILARU")
    assert "Person 2" in o_member

    # 3. Test DCU source file
    o_dcu = OwnershipResolver.resolve_owner(source_file="stmt_checking.pdf")
    assert "Person 1" in o_dcu


def test_person_breakdown_in_tally_summary():
    account = Account(
        account_id="acc_test",
        institution=CardInstitution.CITI,
        institution_id="inst_citi",
        name="Citi Test",
        last_four="1234"
    )

    raw_txs = [
        {"id": "tx1", "date": "2026-08-01", "amount": "100.00", "description": "GROCERY NAGA", "member_name": "NAGA VALLURIPALLI"},
        {"id": "tx2", "date": "2026-08-02", "amount": "50.00", "description": "DINING SWATHI", "member_name": "SWATHI KILARU"},
        {"id": "tx3", "date": "2026-08-03", "amount": "200.00", "description": "PG&E UTILITY BILL", "owner": "Joint (Both)"}
    ]

    normalized = [TallyEngine.classify_and_normalize(r, account) for r in raw_txs]
    assert any("Person 1" in t.owner for t in normalized)
    assert any("Person 2" in t.owner for t in normalized)
    assert any("Joint" in t.owner for t in normalized)

    summary = TallyEngine.generate_summary(normalized, period_label="2026-08")
    assert len(summary.person_breakdown) == 3


def test_excel_spend_by_person_worksheet():
    with tempfile.TemporaryDirectory() as tmpdir:
        excel_path = Path(tmpdir) / "test_family.xlsx"
        account = Account(
            account_id="acc_test",
            institution=CardInstitution.CITI,
            institution_id="inst_citi",
            name="Citi Test",
            last_four="1234"
        )
        raw_txs = [
            {"id": "tx1", "date": "2026-08-01", "amount": "120.00", "description": "WHOLE FOODS", "owner": "Person 1 (Naga)"},
            {"id": "tx2", "date": "2026-08-05", "amount": "80.00", "description": "TARGET", "owner": "Person 2 (Swathi)"},
            {"id": "tx3", "date": "2026-08-10", "amount": "300.00", "description": "MORTGAGE", "owner": "Joint (Both)"},
        ]
        txs = [TallyEngine.classify_and_normalize(r, account) for r in raw_txs]
        TallyEngine.generate_master_excel_workbook(txs, excel_path)

        assert excel_path.exists()
        wb = openpyxl.load_workbook(excel_path)
        assert "Spend by Person & Joint" in wb.sheetnames

        ws = wb["Spend by Person & Joint"]
        assert ws.max_row >= 4
