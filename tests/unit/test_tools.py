"""Unit tests for tools module."""

from app.tools import (
    generate_consolidated_tally_report,
    ingest_statements,
    list_ingested_statements,
    query_expenses,
)


def test_ingest_statements():
    res = ingest_statements("statements/samples")
    assert "Statement Ingestion & Archiving Summary" in res or "No statement files found" in res
    assert "Citi" in res or "American Express" in res or "Discover" in res or "Wells Fargo" in res


def test_list_ingested_statements():
    # Make sure something is ingested
    ingest_statements("statements/samples")
    res = list_ingested_statements()
    assert "Registered Accounts & Statements" in res
    assert "Citi" in res
    assert "American Express" in res
    assert "Discover" in res
    assert "Wells Fargo" in res


def test_generate_consolidated_tally_report():
    ingest_statements("statements/samples")
    report = generate_consolidated_tally_report(period="2026-08")
    assert "Executive Summary" in report
    assert "Gross Merchant Spend" in report
    assert "Total Returns / Refunds" in report
    assert "Net Merchant Spend" in report
    assert "Card Payments to Providers" in report
    assert "Exported Report Files" in report


def test_query_expenses():
    ingest_statements("statements/samples")
    res = query_expenses(merchant="Whole Foods")
    assert "whole foods" in res.lower()

    returns = query_expenses(tx_type="return")
    assert "return" in returns.lower()

