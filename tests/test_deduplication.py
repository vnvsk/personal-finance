"""Unit tests for statement file and transaction deduplication."""

import shutil
import tempfile
from pathlib import Path
import pytest

from app.models import CardInstitution, TransactionType
from app.parsers.statement_manager import StatementManager
from app.storage import Storage


@pytest.fixture
def temp_storage():
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test_dedup.db"
        storage = Storage(db_path=db_path)
        yield storage


def test_reimporting_same_statement_skips_duplicates(temp_storage):
    mgr = StatementManager(storage=temp_storage)
    samples_dir = Path(__file__).resolve().parent.parent / "statements" / "samples"
    assert samples_dir.exists()

    # First ingestion
    res1 = mgr.ingest_directory(samples_dir)
    assert res1["success"] is True
    inserted1 = res1["transactions_inserted"]
    assert inserted1 > 0
    assert res1["duplicates_skipped"] == 0

    total_in_db1 = len(temp_storage.get_transactions())
    assert total_in_db1 == inserted1

    # Second ingestion (re-importing exact same files)
    res2 = mgr.ingest_directory(samples_dir)
    assert res2["success"] is True
    assert res2["transactions_inserted"] == 0
    assert res2["duplicates_skipped"] == inserted1
    assert res2["files_previously_ingested"] == res1["files_processed"]

    # Verify database count has not grown
    total_in_db2 = len(temp_storage.get_transactions())
    assert total_in_db2 == total_in_db1


def test_duplicate_file_different_name(temp_storage):
    mgr = StatementManager(storage=temp_storage)
    samples_dir = Path(__file__).resolve().parent.parent / "statements" / "samples"
    citi_sample = samples_dir / "citi_sample_2026_08.csv"

    with tempfile.TemporaryDirectory() as tmp_inbox:
        inbox_dir = Path(tmp_inbox)
        # Copy original
        shutil.copy(citi_sample, inbox_dir / "citi_august.csv")
        
        res1 = mgr.ingest_directory(inbox_dir)
        inserted1 = res1["transactions_inserted"]
        assert inserted1 > 0

        # Now drop a duplicate file with a different filename (e.g. Citi_August (1).csv)
        shutil.copy(citi_sample, inbox_dir / "citi_august_copy.csv")
        res2 = mgr.ingest_directory(inbox_dir)

        # The copy should have 0 new inserts and all duplicates skipped
        assert res2["transactions_inserted"] == 0
        assert res2["duplicates_skipped"] > 0
        assert len(temp_storage.get_transactions()) == inserted1


def test_processed_files_registry(temp_storage):
    mgr = StatementManager(storage=temp_storage)
    samples_dir = Path(__file__).resolve().parent.parent / "statements" / "samples"

    mgr.ingest_directory(samples_dir)
    processed = temp_storage.get_all_processed_files()
    assert len(processed) > 0
    for pf in processed:
        assert "file_hash" in pf
        assert "filename" in pf
        assert pf["transaction_count"] > 0


def test_inbox_files_moved_to_archive(temp_storage):
    mgr = StatementManager(storage=temp_storage)
    samples_dir = Path(__file__).resolve().parent.parent / "statements" / "samples"
    citi_sample = samples_dir / "citi_sample_2026_08.csv"

    with tempfile.TemporaryDirectory() as tmp_root:
        inbox_dir = Path(tmp_root) / "inbox"
        archive_dir = Path(tmp_root) / "archive"
        inbox_dir.mkdir(parents=True)

        test_file = inbox_dir / "test_statement.csv"
        shutil.copy(citi_sample, test_file)
        assert test_file.exists()

        res = mgr.ingest_directory(inbox_dir, archive_dir=archive_dir)
        assert res["success"] is True
        assert res["files_archived"] == 1
        assert not test_file.exists()
        assert (archive_dir / "test_statement.csv").exists()
