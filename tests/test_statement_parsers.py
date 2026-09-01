"""Unit tests for CSV and OFX statement parsers and StatementManager."""

import tempfile
from pathlib import Path
from app.models import CardInstitution
from app.parsers.csv_parser import CSVStatementParser
from app.parsers.ofx_parser import OFXStatementParser
from app.parsers.statement_manager import StatementManager
from app.storage import Storage


def test_parse_citi_csv():
    sample_file = Path(__file__).resolve().parent.parent / "statements" / "samples" / "citi_sample_2026_08.csv"
    assert sample_file.exists()
    
    inst, headers, _ = CSVStatementParser.detect_institution_and_headers(sample_file)
    assert inst == CardInstitution.CITI
    
    txs = CSVStatementParser.parse(sample_file)
    assert len(txs) == 6
    
    # Check debits (purchases)
    purchases = [t for t in txs if float(t["amount"]) > 0]
    assert len(purchases) == 4
    
    # Check credits (refunds/payments)
    credits = [t for t in txs if float(t["amount"]) < 0]
    assert len(credits) == 2


def test_parse_amex_csv():
    sample_file = Path(__file__).resolve().parent.parent / "statements" / "samples" / "amex_sample_2026_08.csv"
    assert sample_file.exists()
    
    inst, headers, _ = CSVStatementParser.detect_institution_and_headers(sample_file)
    assert inst == CardInstitution.AMEX
    
    txs = CSVStatementParser.parse(sample_file)
    assert len(txs) == 6
    
    # Verify amounts
    nobu = next(t for t in txs if "NOBU" in t["description"])
    assert float(nobu["amount"]) == 210.40
    
    refund = next(t for t in txs if "REFUND" in t["description"])
    assert float(refund["amount"]) == -150.00


def test_parse_discover_csv():
    sample_file = Path(__file__).resolve().parent.parent / "statements" / "samples" / "discover_sample_2026_08.csv"
    assert sample_file.exists()
    
    inst, headers, _ = CSVStatementParser.detect_institution_and_headers(sample_file)
    assert inst == CardInstitution.DISCOVER
    
    txs = CSVStatementParser.parse(sample_file)
    assert len(txs) == 5
    
    amazon = next(t for t in txs if "AMAZON.COM*MD3012 RETURN" in t["description"])
    assert float(amazon["amount"]) == -35.50


def test_parse_wellsfargo_csv():
    sample_file = Path(__file__).resolve().parent.parent / "statements" / "samples" / "wellsfargo_sample_2026_08.csv"
    assert sample_file.exists()
    
    inst, headers, _ = CSVStatementParser.detect_institution_and_headers(sample_file)
    assert inst == CardInstitution.WELLS_FARGO
    
    txs = CSVStatementParser.parse(sample_file)
    assert len(txs) == 4
    
    costco = next(t for t in txs if "COSTCO" in t["description"])
    assert float(costco["amount"]) == 190.25


def test_parse_citi_ofx():
    sample_file = Path(__file__).resolve().parent.parent / "statements" / "samples" / "citi_sample_2026_08.ofx"
    assert sample_file.exists()
    
    txs = OFXStatementParser.parse(sample_file)
    assert len(txs) == 4
    
    # Check whole foods debit -> positive amount in standardized schema
    wf = next(t for t in txs if "WHOLE FOODS" in t["description"])
    assert float(wf["amount"]) == 145.20


def test_statement_manager_ingestion_and_deduplication():
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test_db.db"
        storage = Storage(db_path=db_path)
        mgr = StatementManager(storage=storage)
        
        samples_dir = Path(__file__).resolve().parent.parent / "statements" / "samples"
        res1 = mgr.ingest_directory(samples_dir)
        
        assert res1["success"] is True
        assert res1["files_processed"] >= 4
        assert res1["transactions_inserted"] > 0
        
        # Ingest again: should skip duplicates without adding new transactions
        res2 = mgr.ingest_directory(samples_dir)
        assert res2["transactions_inserted"] == 0
        assert res2["duplicates_skipped"] == res1["transactions_inserted"]
