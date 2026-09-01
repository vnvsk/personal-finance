"""Unit tests for TallyEngine classification, calculations, and exports."""

import tempfile
from pathlib import Path
from app.models import Account, CardInstitution, TransactionType
from app.tally_engine import TallyEngine
from app.teller_client import TellerClient


def test_classify_and_normalize_spend():
    acc = Account(
        account_id="acc_citi_01",
        institution=CardInstitution.CITI,
        institution_id="citi",
        name="Citi Double Cash",
        last_four="1234"
    )
    raw = {
        "id": "tx_1",
        "date": "2026-08-10",
        "amount": "85.50",
        "description": "WHOLE FOODS MARKET #1023",
        "status": "posted",
        "details": {"category": "groceries"}
    }
    tx = TallyEngine.classify_and_normalize(raw, acc)
    assert tx.tx_type == TransactionType.MERCHANT_SPEND
    assert tx.amount == 85.50
    assert tx.category == "Groceries"
    assert tx.institution == CardInstitution.CITI


def test_classify_and_normalize_return():
    acc = Account(
        account_id="acc_amex_01",
        institution=CardInstitution.AMEX,
        institution_id="american_express",
        name="Amex Gold",
        last_four="5678"
    )
    raw = {
        "id": "tx_2",
        "date": "2026-08-12",
        "amount": "-45.00",
        "description": "AMAZON.COM REFUND / RETURN",
        "status": "posted",
        "details": {}
    }
    tx = TallyEngine.classify_and_normalize(raw, acc)
    assert tx.tx_type == TransactionType.RETURN
    assert tx.amount == 45.00
    assert tx.institution == CardInstitution.AMEX


def test_classify_and_normalize_card_payment():
    acc = Account(
        account_id="acc_disc_01",
        institution=CardInstitution.DISCOVER,
        institution_id="discover",
        name="Discover it",
        last_four="9999"
    )
    raw = {
        "id": "tx_3",
        "date": "2026-08-15",
        "amount": "-500.00",
        "description": "AUTOPAY PAYMENT - THANK YOU",
        "status": "posted",
        "details": {}
    }
    tx = TallyEngine.classify_and_normalize(raw, acc)
    assert tx.tx_type == TransactionType.CARD_PAYMENT
    assert tx.amount == 500.00
    assert tx.category == "Card Payments & Payoffs"


def test_tally_summary_calculations():
    client = TellerClient(environment="sandbox")
    accounts = client.list_accounts()
    all_txs = []
    for acc in accounts:
        raw_txs = client.get_transactions(acc.account_id)
        for raw in raw_txs:
            all_txs.append(TallyEngine.classify_and_normalize(raw, acc))

    summary = TallyEngine.generate_summary(all_txs, period_label="2026-08")
    
    assert summary.gross_merchant_spend > 0
    assert summary.total_returns > 0
    assert round(summary.net_merchant_spend, 2) == round(summary.gross_merchant_spend - summary.total_returns, 2)
    assert summary.total_card_payments > 0
    assert len(summary.merchant_breakdown) > 0
    assert len(summary.returns) > 0
    assert len(summary.card_payments) > 0


def test_export_to_files():
    client = TellerClient(environment="sandbox")
    accounts = client.list_accounts()
    all_txs = []
    for acc in accounts:
        raw_txs = client.get_transactions(acc.account_id)
        for raw in raw_txs:
            all_txs.append(TallyEngine.classify_and_normalize(raw, acc))

    summary = TallyEngine.generate_summary(all_txs, period_label="2026-08")
    
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        exported = TallyEngine.export_to_files(summary, tmp_path)
        
        assert Path(exported["markdown"]).exists()
        assert Path(exported["excel"]).exists()
        assert Path(exported["csv_spend"]).exists()
        assert Path(exported["csv_returns"]).exists()
        assert Path(exported["csv_payments"]).exists()
