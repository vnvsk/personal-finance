"""Chase Bank statement parser for Checking and Savings account PDFs."""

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


class ChasePDFParser:
    @staticmethod
    def detect_chase_pdf(file_path: Path) -> bool:
        """Detects if a PDF file is a Chase Bank statement."""
        name = file_path.name.lower()
        if re.search(r"^\d{8}-statements-", name, re.IGNORECASE):
            return True
        if "chase" in name:
            return True
        try:
            with pdfplumber.open(file_path) as pdf:
                if pdf.pages:
                    first_page_text = (pdf.pages[0].extract_text() or "").lower()
                    if "jpmorgan chase" in first_page_text or "chase.com" in first_page_text or "chase private client" in first_page_text:
                        return True
        except Exception:
            pass
        return False

    @staticmethod
    def parse(file_path: Path) -> List[Dict[str, Any]]:
        """Parses Chase Bank PDF statement into normalized transaction dicts."""
        stmt_year = "2026"
        fn_match = re.search(r"^(\d{4})(\d{2})(\d{2})", file_path.name)
        if fn_match:
            stmt_year = fn_match.group(1)

        transactions = []
        occ_map = {}

        # Default account context based on filename
        if "9500" in file_path.name:
            current_acct_num = "9500"
            current_subtype = "checking"
            current_member = "Swathi Kilaru"
        else:
            current_acct_num = "0150"
            current_subtype = "checking"
            current_member = "Naga Valluripalli"

        try:
            with pdfplumber.open(file_path) as pdf:
                for page in pdf.pages:
                    text = page.extract_text() or ""
                    lines = text.splitlines()
                    in_tx_detail = False

                    for line in lines:
                        line_str = line.strip()
                        if not line_str:
                            continue

                        line_upper = line_str.upper()

                        # Detect sub-account section changes within consolidated statements
                        if "000000159199500" in line_upper or ("9500" in line_upper and "CHECKING" in line_upper):
                            current_acct_num = "9500"
                            current_subtype = "checking"
                            current_member = "Swathi Kilaru"
                        elif "000002956607618" in line_upper or ("7618" in line_upper and "SAVINGS" in line_upper):
                            current_acct_num = "7618"
                            current_subtype = "savings"
                            current_member = "Swathi Kilaru"
                        elif "000003738316695" in line_upper or ("6695" in line_upper and "SAVINGS" in line_upper) or "TANISHKA" in line_upper:
                            current_acct_num = "6695"
                            current_subtype = "savings"
                            current_member = "Tanishka Valluripalli"
                        elif "000003738316703" in line_upper or ("6703" in line_upper and "SAVINGS" in line_upper) or "SRIYAN" in line_upper:
                            current_acct_num = "6703"
                            current_subtype = "savings"
                            current_member = "Sriyan Valluripalli"
                        elif "0150" in file_path.name and ("CHECKING" in line_upper or "0150" in line_upper):
                            current_acct_num = "0150"
                            current_subtype = "checking"
                            current_member = "Naga Valluripalli"

                        if "TRANSACTION DETAIL" in line_upper:
                            in_tx_detail = True
                            continue
                        if any(k in line_upper for k in ("IN CASE OF ERRORS", "MEMBERSHIP", "SPECIAL RULE", "ANNUAL PERCENTAGE", "GOOD NEWS!", "CONSOLIDATED BALANCE", "SAVINGS SUMMARY", "CHECKING SUMMARY")):
                            in_tx_detail = False
                            continue

                        if not in_tx_detail:
                            continue

                        # Match date format MM/DD
                        date_match = re.match(r"^(\d{2}/\d{2})\s+(.+)$", line_str)
                        if not date_match:
                            continue

                        mm_dd = date_match.group(1)
                        remainder = date_match.group(2).strip()

                        if any(k in remainder.upper() for k in ("BEGINNING BALANCE", "ENDING BALANCE", "TOTAL DEPOSITS", "TOTAL WITHDRAWALS", "CHECKING SUMMARY", "SAVINGS SUMMARY")):
                            continue

                        mm, dd = mm_dd.split("/")
                        date_val = f"{stmt_year}-{mm}-{dd}"

                        tokens = remainder.split()
                        if not tokens:
                            continue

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
                        desc_val = " ".join(desc_tokens).strip()

                        clean_desc = re.sub(r"\s+", " ", desc_val.upper()).strip()
                        desc_hash = hashlib.sha256(clean_desc.encode("utf-8")).hexdigest()[:10]
                        amt_key = f"{raw_amt:.2f}"
                        occ_key = ("chase", current_acct_num, date_val, amt_key, desc_hash)
                        occ_idx = occ_map.get(occ_key, 0)
                        occ_map[occ_key] = occ_idx + 1

                        tx_id = f"tx_chase_{current_acct_num}_{date_val}_{abs(raw_amt):.2f}_{desc_hash}_{occ_idx}"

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
                            elif any(re.search(pat, clean_desc, re.IGNORECASE) for pat in INCOME_PATTERNS) or "INTEREST PAYMENT" in clean_desc or "ZUORA" in clean_desc:
                                tx_type = TransactionType.INCOME_DEPOSIT
                            else:
                                tx_type = TransactionType.INCOME_DEPOSIT

                        transactions.append({
                            "id": tx_id,
                            "account_id": f"acc_chase_{current_subtype}_{current_acct_num}",
                            "institution": CardInstitution.CHASE,
                            "date": date_val,
                            "amount": str(abs(raw_amt)),
                            "raw_amount": raw_amt,
                            "description": desc_val,
                            "tx_type": tx_type,
                            "status": "posted",
                            "member_name": current_member,
                            "details": {
                                "source_file": file_path.name,
                                "account_number": current_acct_num,
                                "subtype": current_subtype,
                                "institution": CardInstitution.CHASE.value,
                                "member_name": current_member,
                                "is_bank_account": True
                            }
                        })
        except Exception as e:
            print(f"Error parsing Chase PDF {file_path}: {e}")

        return transactions
