"""Payment Reconciliation Engine: Reconciles Credit Card Payoffs with Bank Checking Account Debits."""

import re
from datetime import datetime
from typing import Dict, List, Optional, Set, Tuple

from app.models import (
    CardInstitution,
    ReconciliationRecord,
    ReconciliationStatus,
    ReconciliationSummary,
    Transaction,
    TransactionType,
)


class ReconciliationEngine:
    @staticmethod
    def _parse_date(d_str: str) -> Optional[datetime]:
        try:
            return datetime.strptime(d_str, "%Y-%m-%d")
        except Exception:
            return None

    @staticmethod
    def _institution_keyword_matches(card_inst: CardInstitution, bank_desc: str) -> bool:
        """Checks if bank withdrawal description references the card provider."""
        desc_lower = bank_desc.lower()
        inst_val = card_inst.value.lower()

        if "citi" in inst_val and "citi" in desc_lower:
            return True
        if "amex" in inst_val or "american express" in inst_val:
            if "amex" in desc_lower or "american express" in desc_lower or "epayment" in desc_lower:
                return True
        if "discover" in inst_val and "discover" in desc_lower:
            return True
        if "wells" in inst_val and ("wells" in desc_lower or "wf" in desc_lower):
            return True
        if any(k in desc_lower for k in ("autopay", "credit card", "epayment", "direct debit", "card pmt")):
            return True
        return False

    @classmethod
    def reconcile(
        cls,
        card_transactions: List[Transaction],
        bank_transactions: List[Transaction],
        period_label: str = "All Time"
    ) -> ReconciliationSummary:
        """Reconciles credit card payoffs with checking/savings account debits."""
        # 1. Filter card payments
        card_payments = [
            t for t in card_transactions
            if t.tx_type == TransactionType.CARD_PAYMENT
        ]

        # 2. Filter bank card payoffs / debits
        bank_payoffs = [
            t for t in bank_transactions
            if t.tx_type == TransactionType.BANK_CARD_PAYOFF or (
                t.raw_amount < 0 and any(k in t.description.lower() for k in ("citi", "amex", "discover", "wells fargo", "autopay", "epayment", "credit card"))
            )
        ]

        matched_records: List[ReconciliationRecord] = []
        matched_bank_ids: Set[str] = set()
        matched_card_ids: Set[str] = set()

        # Sort card payments by date
        sorted_card_pmts = sorted(card_payments, key=lambda x: x.date)

        for cp in sorted_card_pmts:
            cp_date = cls._parse_date(cp.date)
            best_bank_match: Optional[Transaction] = None
            best_diff_days = 999
            best_score = 0.0

            for bp in bank_payoffs:
                if bp.id in matched_bank_ids:
                    continue

                # Check exact dollar amount (tolerance $0.01)
                bank_debit_amt = abs(bp.raw_amount)
                if abs(cp.amount - bank_debit_amt) > 0.01:
                    continue

                bp_date = cls._parse_date(bp.date)
                if not cp_date or not bp_date:
                    diff_days = 0
                else:
                    diff_days = abs((cp_date - bp_date).days)

                # Matching window: within 4 calendar days
                if diff_days > 4:
                    continue

                kw_match = cls._institution_keyword_matches(cp.institution, bp.description)
                score = 1.0 if kw_match else 0.8
                score -= (diff_days * 0.05)

                if score > best_score or (score == best_score and diff_days < best_diff_days):
                    best_score = score
                    best_diff_days = diff_days
                    best_bank_match = bp

            if best_bank_match is not None and best_score >= 0.6:
                matched_bank_ids.add(best_bank_match.id)
                matched_card_ids.add(cp.id)

                matched_records.append(ReconciliationRecord(
                    card_tx_id=cp.id,
                    card_institution=cp.institution.value,
                    card_date=cp.date,
                    card_amount=cp.amount,
                    card_description=cp.description,
                    bank_tx_id=best_bank_match.id,
                    bank_institution=best_bank_match.institution.value,
                    bank_date=best_bank_match.date,
                    bank_amount=abs(best_bank_match.raw_amount),
                    bank_description=best_bank_match.description,
                    amount_difference=0.0,
                    date_difference_days=best_diff_days,
                    reconciliation_status=ReconciliationStatus.MATCHED,
                    match_confidence=round(best_score, 2)
                ))

        # 3. Collect unmatched card payments
        for cp in card_payments:
            if cp.id not in matched_card_ids:
                matched_records.append(ReconciliationRecord(
                    card_tx_id=cp.id,
                    card_institution=cp.institution.value,
                    card_date=cp.date,
                    card_amount=cp.amount,
                    card_description=cp.description,
                    bank_tx_id=None,
                    bank_institution=None,
                    bank_date=None,
                    bank_amount=None,
                    bank_description=None,
                    amount_difference=cp.amount,
                    date_difference_days=None,
                    reconciliation_status=ReconciliationStatus.UNMATCHED_CARD,
                    match_confidence=0.0
                ))

        # 4. Collect unmatched bank card payoffs
        for bp in bank_payoffs:
            if bp.id not in matched_bank_ids:
                matched_records.append(ReconciliationRecord(
                    card_tx_id=None,
                    card_institution=None,
                    card_date=None,
                    card_amount=None,
                    card_description=None,
                    bank_tx_id=bp.id,
                    bank_institution=bp.institution.value,
                    bank_date=bp.date,
                    bank_amount=abs(bp.raw_amount),
                    bank_description=bp.description,
                    amount_difference=abs(bp.raw_amount),
                    date_difference_days=None,
                    reconciliation_status=ReconciliationStatus.UNMATCHED_BANK,
                    match_confidence=0.0
                ))

        # Calculate totals
        matched_recs = [r for r in matched_records if r.reconciliation_status == ReconciliationStatus.MATCHED]
        unmatched_card_recs = [r for r in matched_records if r.reconciliation_status == ReconciliationStatus.UNMATCHED_CARD]
        unmatched_bank_recs = [r for r in matched_records if r.reconciliation_status == ReconciliationStatus.UNMATCHED_BANK]

        total_matched_amt = sum(r.card_amount for r in matched_recs if r.card_amount)
        total_unmatched_card_amt = sum(r.card_amount for r in unmatched_card_recs if r.card_amount)
        total_unmatched_bank_amt = sum(r.bank_amount for r in unmatched_bank_recs if r.bank_amount)

        return ReconciliationSummary(
            period=period_label,
            total_card_payments=len(card_payments),
            total_bank_payoffs=len(bank_payoffs),
            matched_count=len(matched_recs),
            unmatched_card_count=len(unmatched_card_recs),
            unmatched_bank_count=len(unmatched_bank_recs),
            total_matched_amount=total_matched_amt,
            total_unmatched_card_amount=total_unmatched_card_amt,
            total_unmatched_bank_amount=total_unmatched_bank_amt,
            records=matched_records
        )
