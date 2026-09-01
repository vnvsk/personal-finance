"""DCU (Digital Federal Credit Union) PDF statement parser."""

import hashlib
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pdfplumber

from app.models import CardInstitution, TransactionType
from app.parsers.bofa_parser import (
    CARD_PAYOFF_PATTERNS,
    DIRECT_TRANSFER_PATTERNS,
    INCOME_PATTERNS,
    INTERNAL_TRANSFER_PATTERNS,
    _clean_amount,
)

MONTH_MAP = {
    "JAN": "01", "FEB": "02", "MAR": "03", "APR": "04",
    "MAY": "05", "JUN": "06", "JUL": "07", "AUG": "08",
    "SEP": "09", "OCT": "10", "NOV": "11", "DEC": "12"
}


class DCUPDFParser:
    @staticmethod
    def detect_dcu_pdf(file_path: Path) -> bool:
        """Detects if a PDF file is a DCU statement."""
        name = file_path.name.lower()
        if re.search(r"stmt_\d{8}\.pdf", name, re.IGNORECASE):
            return True
        if "dcu" in name:
            return True
        try:
            with pdfplumber.open(file_path) as pdf:
                if pdf.pages:
                    first_page_text = (pdf.pages[0].extract_text() or "").lower()
                    if "dcu" in first_page_text or "digital federal" in first_page_text:
                        return True
        except Exception:
            pass
        return False

    @staticmethod
    def parse(file_path: Path) -> List[Dict[str, Any]]:
        """Parses DCU PDF statement into normalized transaction dicts."""
        stmt_year = "2026"
        fn_match = re.search(r"stmt_(\d{4})(\d{2})(\d{2})", file_path.name, re.IGNORECASE)
        if fn_match:
            stmt_year = fn_match.group(1)

        transactions = []
        occ_map = {}
        current_subtype = "checking"
        in_summary_block = False

        try:
            with pdfplumber.open(file_path) as pdf:
                for page in pdf.pages:
                    text = page.extract_text() or ""
                    lines = text.splitlines()
                    i = 0
                    while i < len(lines):
                        line = lines[i].strip()
                        i += 1
                        if not line:
                            continue

                        line_upper = line.upper()
                        if any(k in line_upper for k in (
                            "WITHDRAWALS, FEES AND OTHER DEBITS", 
                            "TOTAL FEES AND OTHER",
                            "CHECKS CLEARED",
                            "DEPOSITS, DIVIDENDS AND OTHER CREDITS",
                            "TOTAL DIVIDENDS",
                            "IN CASE OF ERRORS",
                            "NEW BALANCE"
                        )):
                            in_summary_block = True
                            continue

                        if "CHECKING ACCT" in line_upper or "FREE CHECKING" in line_upper:
                            current_subtype = "checking"
                            in_summary_block = False
                            continue
                        elif "SAVINGS ACCT" in line_upper or "PRIMARY SAVINGS" in line_upper:
                            current_subtype = "savings"
                            in_summary_block = False
                            continue

                        if in_summary_block:
                            continue

                        # Check for date: JUL02, 07/02, JUL 02, 07/02/2026
                        date_match = re.match(r"^([A-Z]{3}|\d{1,2})[\s/]?(\d{1,2})(?:/\d{2,4})?\s+(.+)", line)
                        if not date_match:
                            continue

                        raw_m = date_match.group(1).upper()
                        raw_d = date_match.group(2)
                        remainder = date_match.group(3).strip()

                        # Skip summary lines
                        if any(k in remainder.upper() for k in ("NEW BALANCE", "PREVIOUS BALANCE", "TOTAL FEES", "TOTAL WITHDRAWALS", "TOTAL DIVIDENDS", "DIVIDENDS PAID", "ANNUAL PERCENTAGE")):
                            continue

                        # Normalize date
                        mm = MONTH_MAP.get(raw_m, f"{int(raw_m):02d}" if (raw_m.isdigit() and 1 <= int(raw_m) <= 12) else None)
                        if not mm or not (1 <= int(mm) <= 12):
                            continue
                        if not raw_d.isdigit() or not (1 <= int(raw_d) <= 31):
                            continue
                        dd = f"{int(raw_d):02d}"
                        date_val = f"{stmt_year}-{mm}-{dd}"

                        # Extract amounts from remainder
                        tokens = remainder.split()
                        num_tokens = []
                        desc_tokens = []
                        for tok in tokens:
                            c_tok = tok.replace(",", "").replace("$", "")
                            if re.match(r"^-?\d+\.\d{2}$", c_tok):
                                num_tokens.append(float(c_tok))
                            else:
                                desc_tokens.append(tok)

                        if not num_tokens:
                            continue

                        raw_amt = num_tokens[0]
                        first_desc = " ".join(desc_tokens)

                        # Check next line for description continuation
                        full_desc = first_desc
                        if i < len(lines):
                            next_line = lines[i].strip()
                            if not re.match(r"^([A-Z]{3}|\d{1,2})[\s/]?(\d{1,2})", next_line) and not any(k in next_line.upper() for k in ("ACCT#", "WITHDRAWALS", "DEPOSITS", "BALANCE", "ANNUAL PERCENTAGE", "WITHDRAWALS, FEES")):
                                full_desc = f"{first_desc} {next_line}".strip()
                                i += 1

                        clean_desc = re.sub(r"\s+", " ", full_desc.upper()).strip()
                        desc_hash = hashlib.sha256(clean_desc.encode("utf-8")).hexdigest()[:10]
                        amt_key = f"{raw_amt:.2f}"
                        occ_key = ("dcu", date_val, amt_key, desc_hash)
                        occ_idx = occ_map.get(occ_key, 0)
                        occ_map[occ_key] = occ_idx + 1

                        tx_id = f"tx_dcu_{current_subtype}_{date_val}_{abs(raw_amt):.2f}_{desc_hash}_{occ_idx}"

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
                            elif any(re.search(pat, clean_desc, re.IGNORECASE) for pat in INCOME_PATTERNS) or "DIVIDEND" in clean_desc:
                                tx_type = TransactionType.INCOME_DEPOSIT
                            else:
                                tx_type = TransactionType.INCOME_DEPOSIT

                        transactions.append({
                            "id": tx_id,
                            "account_id": f"acc_dcu_{current_subtype}",
                            "institution": CardInstitution.DCU,
                            "date": date_val,
                            "amount": str(abs(raw_amt)),
                            "raw_amount": raw_amt,
                            "description": full_desc,
                            "tx_type": tx_type,
                            "status": "posted",
                            "details": {
                                "source_file": file_path.name,
                                "account_number": current_subtype,
                                "subtype": current_subtype,
                                "institution": CardInstitution.DCU.value,
                                "is_bank_account": True
                            }
                        })
        except Exception as e:
            print(f"Error parsing DCU PDF {file_path}: {e}")

        return transactions
