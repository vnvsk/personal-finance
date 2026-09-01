"""Bank of America statement parser for Checking and Savings accounts."""

import csv
import hashlib
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.models import CardInstitution, TransactionType


def _parse_bofa_date(val: str) -> Optional[str]:
    val = val.strip().strip("'\"").strip()
    if not val:
        return None
    for fmt in ("%m/%d/%Y", "%m/%d/%y", "%Y-%m-%d"):
        try:
            return datetime.strptime(val, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None


def _clean_amount(val: str) -> float:
    if not val:
        return 0.0
    val_clean = re.sub(r"[^0-9.-]", "", val.strip().replace(",", ""))
    try:
        return float(val_clean)
    except ValueError:
        return 0.0


# Regex patterns for classifying bank transaction types
CARD_PAYOFF_PATTERNS = [
    r"\bCITI\b|\bCITICARD\b|\bCITI CARD\b",
    r"\bAMEX\b|\bAMERICAN EXPRESS\b",
    r"\bDISCOVER\b|\bDISCOVER CARD\b|\bDISCOVER E-PAYMENT\b",
    r"\bWELLS FARGO\b|\bWF CREDIT\b|\bWELLS FARGO CARD\b|\bWELLS FARGO ONLINE ACH\b",
    r"\bCHASE\b|\bCHASE CARD\b|\bCHASE EPAY\b",
    r"\bCAPITAL ONE\b",
    r"\bCREDIT CARD\b|\bAUTOPAY\b|\bEPAYMENT\b|\bCARD ONLINE PMT\b",
]

DIRECT_TRANSFER_PATTERNS = [
    r"\bZELLE\b",
    r"\bBILL PAY\b|\bBILLPAY\b",
    r"\bWIRE\b",
    r"\bACH\b|\bWITHDRAWAL\b|\bDEBIT\b",
    r"\bCHECK\b",
    r"\bVENMO\b|\bPAYPAL\b",
]

INCOME_PATTERNS = [
    r"\bPAYROLL\b|\bDIRECT DEP\b|\bSALARY\b|\bDIR DEP\b",
    r"\bREFUND\b|\bDEPOSIT\b",
    r"\bINTEREST\b|\bDIVIDEND\b",
]

INTERNAL_TRANSFER_PATTERNS = [
    r"\bTRANSFER TO\b|\bTRANSFER FROM\b",
    r"\bONLINE BANKING TRANSFER\b",
    r"\bOVERDRAFT PROTECTION\b",
]


class BofAParser:
    @staticmethod
    def detect_bofa_csv(file_path: Path) -> Tuple[bool, str]:
        """Detects if file is a Bank of America checking/savings CSV."""
        try:
            content = file_path.read_text(encoding="utf-8-sig", errors="replace")[:3000].lower()
            if "bank of america" in content or "bofa" in content:
                subtype = "savings" if "saving" in content else "checking"
                return True, subtype
            if ("bank of america" in content or "bofa" in content or "bofa" in file_path.name.lower()):
                subtype = "savings" if "saving" in content or "saving" in file_path.name.lower() else "checking"
                return True, subtype
        except Exception:
            pass
        return False, "checking"

    @staticmethod
    def parse(file_path: Path) -> List[Dict[str, Any]]:
        """Parses Bank of America checking or savings CSV."""
        content = file_path.read_text(encoding="utf-8-sig", errors="replace")
        lines = [line.strip() for line in content.splitlines() if line.strip()]

        # Identify header line
        header_idx = -1
        date_col = -1
        desc_col = -1
        amount_col = -1
        bal_col = -1
        subtype = "checking"

        for idx, line in enumerate(lines[:30]):
            line_lower = line.lower()
            if "saving" in line_lower:
                subtype = "savings"
            if "date" in line_lower and ("description" in line_lower or "amount" in line_lower):
                header_idx = idx
                try:
                    cells = [c.strip().lower() for c in list(csv.reader([line]))[0]]
                    for c_idx, c in enumerate(cells):
                        if "date" in c and date_col == -1:
                            date_col = c_idx
                        elif "desc" in c or "payee" in c:
                            desc_col = c_idx
                        elif "amount" in c:
                            amount_col = c_idx
                        elif "bal" in c:
                            bal_col = c_idx
                except Exception:
                    pass
                break

        if header_idx == -1:
            header_idx = 0
            date_col = 0
            desc_col = 1
            amount_col = 2

        transactions = []
        occ_map = {}

        for line_num, line in enumerate(lines[header_idx + 1:], start=header_idx + 2):
            if not line:
                continue
            try:
                row = list(csv.reader([line]))[0]
            except Exception:
                continue

            if not row or len(row) < 2:
                continue

            # Skip summary lines
            if any(term in row[0].lower() for term in ("total", "beginning balance", "ending balance", "summary")):
                continue

            date_val = _parse_bofa_date(row[date_col]) if date_col < len(row) else None
            if not date_val:
                continue

            desc_val = row[desc_col].strip() if desc_col < len(row) else "Bank Transaction"
            raw_amt = _clean_amount(row[amount_col]) if amount_col < len(row) else 0.0

            # In BofA CSV: Negative is Debit/Withdrawal (-100.00), Positive is Credit/Deposit (+2500.00)
            clean_desc = re.sub(r"\s+", " ", desc_val.upper()).strip()
            desc_hash = hashlib.sha256(clean_desc.encode("utf-8")).hexdigest()[:10]
            amt_key = f"{raw_amt:.2f}"
            occ_key = ("bofa", date_val, amt_key, desc_hash)
            occ_idx = occ_map.get(occ_key, 0)
            occ_map[occ_key] = occ_idx + 1

            tx_id = f"tx_bofa_{date_val}_{abs(raw_amt):.2f}_{desc_hash}_{occ_idx}"

            # Classify transaction type
            tx_type = TransactionType.DIRECT_TRANSFER_SPEND
            if raw_amt < 0:
                # Withdrawal / Debit
                if any(re.search(pat, clean_desc, re.IGNORECASE) for pat in CARD_PAYOFF_PATTERNS):
                    tx_type = TransactionType.BANK_CARD_PAYOFF
                elif any(re.search(pat, clean_desc, re.IGNORECASE) for pat in INTERNAL_TRANSFER_PATTERNS):
                    tx_type = TransactionType.INTERNAL_TRANSFER
                elif any(re.search(pat, clean_desc, re.IGNORECASE) for pat in DIRECT_TRANSFER_PATTERNS):
                    tx_type = TransactionType.DIRECT_TRANSFER_SPEND
                else:
                    tx_type = TransactionType.DIRECT_TRANSFER_SPEND
            else:
                # Deposit / Credit
                if any(re.search(pat, clean_desc, re.IGNORECASE) for pat in INTERNAL_TRANSFER_PATTERNS):
                    tx_type = TransactionType.INTERNAL_TRANSFER
                elif any(re.search(pat, clean_desc, re.IGNORECASE) for pat in INCOME_PATTERNS):
                    tx_type = TransactionType.INCOME_DEPOSIT
                else:
                    tx_type = TransactionType.INCOME_DEPOSIT

            acct_num = "8053" if "8053" in file_path.name or "8035" in file_path.name else "checking"
            transactions.append({
                "id": tx_id,
                "account_id": f"acc_bofa_{subtype}_8053" if acct_num == "8053" else f"acc_bofa_{subtype}",
                "institution": CardInstitution.BANK_OF_AMERICA,
                "date": date_val,
                "amount": str(abs(raw_amt)),
                "raw_amount": raw_amt,
                "description": desc_val,
                "tx_type": tx_type,
                "status": "posted",
                "details": {
                    "source_file": file_path.name,
                    "account_number": "8053",
                    "subtype": subtype,
                    "institution": CardInstitution.BANK_OF_AMERICA.value,
                    "is_bank_account": True
                }
            })

        return transactions
