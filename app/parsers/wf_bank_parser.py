"""Wells Fargo Bank statement parser for Checking and Savings accounts."""

import csv
import hashlib
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.models import CardInstitution, TransactionType
from app.parsers.bofa_parser import (
    CARD_PAYOFF_PATTERNS,
    DIRECT_TRANSFER_PATTERNS,
    INCOME_PATTERNS,
    INTERNAL_TRANSFER_PATTERNS,
    _clean_amount,
    _parse_bofa_date,
)


class WFBankParser:
    @staticmethod
    def detect_wf_bank_csv(file_path: Path) -> Tuple[bool, str]:
        """Detects if file is a Wells Fargo checking or savings CSV."""
        try:
            content = file_path.read_text(encoding="utf-8-sig", errors="replace")[:3000].lower()
            name = file_path.name.lower()
            if any(k in name for k in ("wellsfargo", "wells fargo", "wf", "wells")) and any(k in name for k in ("checking", "savings", "chk", "sav", "pma")):
                subtype = "savings" if "sav" in name else "checking"
                return True, subtype
            if "wells fargo" in content:
                if "checking" in content or "saving" in content or "deposit" in content:
                    subtype = "savings" if "saving" in content else "checking"
                    return True, subtype
        except Exception:
            pass
        return False, "checking"

    @staticmethod
    def parse(file_path: Path, forced_subtype: Optional[str] = None) -> List[Dict[str, Any]]:
        """Parses Wells Fargo checking or savings CSV."""
        content = file_path.read_text(encoding="utf-8-sig", errors="replace")
        lines = [line.strip() for line in content.splitlines() if line.strip()]

        subtype = forced_subtype or ("savings" if "sav" in file_path.name.lower() else "checking")

        header_idx = -1
        date_col = 0
        amount_col = 1
        desc_col = 4

        # Check if first line has header names
        if lines:
            try:
                cells = [c.strip().lower().strip('"') for c in list(csv.reader([lines[0]]))[0]]
                if any(k in cells for k in ("date", "amount", "description")):
                    header_idx = 0
                    for c_idx, c in enumerate(cells):
                        if "date" in c:
                            date_col = c_idx
                        elif "amount" in c:
                            amount_col = c_idx
                        elif "desc" in c:
                            desc_col = c_idx
            except Exception:
                pass

        start_line = 1 if header_idx == 0 else 0
        transactions = []
        occ_map = {}

        for line in lines[start_line:]:
            if not line:
                continue
            try:
                row = list(csv.reader([line]))[0]
            except Exception:
                continue

            if not row or len(row) < 2:
                continue

            date_val = _parse_bofa_date(row[date_col]) if date_col < len(row) else None
            if not date_val:
                continue

            raw_amt = _clean_amount(row[amount_col]) if amount_col < len(row) else 0.0
            desc_val = row[desc_col].strip() if desc_col < len(row) else (row[-1].strip() if len(row) > 2 else "WF Transaction")

            # Wells Fargo checking: Negative is Debit/Withdrawal (-50.00), Positive is Credit (+1000.00)
            clean_desc = re.sub(r"\s+", " ", desc_val.upper()).strip()
            desc_hash = hashlib.sha256(clean_desc.encode("utf-8")).hexdigest()[:10]
            amt_key = f"{raw_amt:.2f}"
            occ_key = ("wf_bank", date_val, amt_key, desc_hash)
            occ_idx = occ_map.get(occ_key, 0)
            occ_map[occ_key] = occ_idx + 1

            tx_id = f"tx_wfbank_{date_val}_{abs(raw_amt):.2f}_{desc_hash}_{occ_idx}"

            # Classify transaction
            tx_type = TransactionType.DIRECT_TRANSFER_SPEND
            if raw_amt < 0:
                if any(re.search(pat, clean_desc, re.IGNORECASE) for pat in CARD_PAYOFF_PATTERNS):
                    tx_type = TransactionType.BANK_CARD_PAYOFF
                elif any(re.search(pat, clean_desc, re.IGNORECASE) for pat in INTERNAL_TRANSFER_PATTERNS):
                    tx_type = TransactionType.INTERNAL_TRANSFER
                else:
                    tx_type = TransactionType.DIRECT_TRANSFER_SPEND
            else:
                if any(re.search(pat, clean_desc, re.IGNORECASE) for pat in INTERNAL_TRANSFER_PATTERNS):
                    tx_type = TransactionType.INTERNAL_TRANSFER
                elif any(re.search(pat, clean_desc, re.IGNORECASE) for pat in INCOME_PATTERNS):
                    tx_type = TransactionType.INCOME_DEPOSIT
                else:
                    tx_type = TransactionType.INCOME_DEPOSIT

            transactions.append({
                "id": tx_id,
                "account_id": f"acc_wellsfargobank_{subtype}",
                "institution": CardInstitution.WELLS_FARGO_BANK,
                "date": date_val,
                "amount": str(abs(raw_amt)),
                "raw_amount": raw_amt,
                "description": desc_val,
                "tx_type": tx_type,
                "status": "posted",
                "details": {
                    "source_file": file_path.name,
                    "subtype": subtype,
                    "institution": CardInstitution.WELLS_FARGO_BANK.value,
                    "is_bank_account": True
                }
            })

        return transactions
