"""DCU (Digital Federal Credit Union) CSV transaction export parser."""

import csv
import hashlib
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Tuple

from app.models import CardInstitution, TransactionType
from app.parsers.bofa_parser import (
    CARD_PAYOFF_PATTERNS,
    INTERNAL_TRANSFER_PATTERNS,
    _clean_amount,
)


class DCUCSVParser:
    @staticmethod
    def detect_dcu_csv(file_path: Path) -> Tuple[bool, str]:
        """Detects if a CSV file is a DCU Checking or Savings export."""
        try:
            with file_path.open("r", encoding="utf-8-sig", errors="replace", newline="") as f:
                first_line = f.readline().strip().lower()
            if (
                "date" in first_line
                and "transaction type" in first_line
                and "current balance" in first_line
                and "description" in first_line
            ):
                name_l = file_path.name.lower()
                subtype = "savings" if "saving" in name_l else "checking"
                return True, subtype
        except Exception:
            pass
        return False, "checking"

    @staticmethod
    def parse(file_path: Path) -> List[Dict[str, Any]]:
        """Parses a DCU CSV export into normalized transaction dicts."""
        _, subtype = DCUCSVParser.detect_dcu_csv(file_path)
        transactions: List[Dict[str, Any]] = []
        occ_map: Dict[Any, int] = {}

        with file_path.open("r", encoding="utf-8-sig", errors="replace", newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                if not row:
                    continue
                date_str = (row.get("DATE") or row.get("date") or "").strip()
                if not date_str:
                    continue
                try:
                    date_val = datetime.strptime(date_str, "%m/%d/%Y").strftime("%Y-%m-%d")
                except ValueError:
                    continue

                desc_val = re.sub(r"\s+", " ", (row.get("DESCRIPTION") or row.get("description") or "")).strip()
                raw_amt = _clean_amount(row.get("AMOUNT") or row.get("amount") or "0")
                if raw_amt == 0.0:
                    continue

                tx_type_col = (row.get("TRANSACTION TYPE") or "").strip().upper()
                if tx_type_col == "DEBIT" and raw_amt > 0:
                    raw_amt = -raw_amt
                elif tx_type_col == "CREDIT" and raw_amt < 0:
                    raw_amt = abs(raw_amt)

                clean_desc = desc_val.upper()
                desc_hash = hashlib.sha256(clean_desc.encode("utf-8")).hexdigest()[:10]
                occ_key = ("dcu", date_val, f"{raw_amt:.2f}", desc_hash)
                occ_idx = occ_map.get(occ_key, 0)
                occ_map[occ_key] = occ_idx + 1
                tx_id = f"tx_dcu_{subtype}_{date_val}_{abs(raw_amt):.2f}_{desc_hash}_{occ_idx}"

                if raw_amt < 0:
                    if any(re.search(pat, clean_desc, re.IGNORECASE) for pat in CARD_PAYOFF_PATTERNS):
                        tx_type = TransactionType.BANK_CARD_PAYOFF
                    elif any(re.search(pat, clean_desc, re.IGNORECASE) for pat in INTERNAL_TRANSFER_PATTERNS) or "TRANSFER" in clean_desc:
                        tx_type = TransactionType.INTERNAL_TRANSFER
                    else:
                        tx_type = TransactionType.DIRECT_TRANSFER_SPEND
                else:
                    if any(re.search(pat, clean_desc, re.IGNORECASE) for pat in INTERNAL_TRANSFER_PATTERNS) or "TRANSFER" in clean_desc:
                        tx_type = TransactionType.INTERNAL_TRANSFER
                    else:
                        tx_type = TransactionType.INCOME_DEPOSIT

                transactions.append({
                    "id": tx_id,
                    "account_id": f"acc_dcu_{subtype}",
                    "institution": CardInstitution.DCU,
                    "date": date_val,
                    "amount": str(abs(raw_amt)),
                    "raw_amount": raw_amt,
                    "description": desc_val,
                    "tx_type": tx_type,
                    "status": "posted",
                    "details": {
                        "source_file": file_path.name,
                        "account_number": subtype,
                        "subtype": subtype,
                        "institution": CardInstitution.DCU.value,
                        "is_bank_account": True,
                    },
                })

        return transactions
