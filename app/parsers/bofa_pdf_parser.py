"""Bank of America Adv Plus Banking PDF statement parser."""

import hashlib
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import pdfplumber

from app.models import CardInstitution, TransactionType
from app.parsers.bofa_parser import (
    CARD_PAYOFF_PATTERNS,
    DIRECT_TRANSFER_PATTERNS,
    INCOME_PATTERNS,
    INTERNAL_TRANSFER_PATTERNS,
    _clean_amount,
)


def _is_footer_or_skip_line(line: str) -> bool:
    u = line.upper().strip()
    if not u:
        return True
    skip_prefixes = (
        "TOTAL DEPOSITS",
        "TOTAL OTHER SUBTRACTIONS",
        "TOTAL ATM",
        "TOTAL CHECKS",
        "TOTAL SERVICE FEES",
        "CONTINUED ON THE NEXT PAGE",
        "PAGE ",
        "BRAILLE AND LARGE PRINT",
        "BANK OF AMERICA N.A.",
        "BANK OF AMERICA, N.A.",
        "©20",
        "SHOP. VIEW INVENTORY",
        "APPLY. GET A DECISION",
        "DRIVE. FINALIZE",
        "START YOUR NEXT CAR",
        "SCAN THIS CODE",
        "WHEN YOU USE THE QRC",
        "VEHICLE FINANCING PROVIDED",
        "AUTOMOBILE SHOPPING CONTENT",
        "WITH BANK OF AMERICA",
        "YOUR ADV PLUS BANKING",
        "NAGA VENKATA SIVA KUMAR",
        "DATE DESCRIPTION AMOUNT",
    )
    return any(u.startswith(p) for p in skip_prefixes)


class BofAPDFParser:
    @staticmethod
    def detect_bofa_pdf(file_path: Path) -> bool:
        """Detects if a PDF file is a Bank of America checking/savings statement."""
        try:
            with pdfplumber.open(file_path) as pdf:
                if not pdf.pages:
                    return False
                first_page = (pdf.pages[0].extract_text() or "").lower()
                if "bank of america" in first_page and (
                    "adv plus banking" in first_page
                    or "deposits and other additions" in first_page
                    or "account summary" in first_page
                ):
                    return True
        except Exception:
            pass
        return False

    @staticmethod
    def parse(file_path: Path) -> List[Dict[str, Any]]:
        """Parses a Bank of America PDF statement into normalized transaction dicts."""
        transactions: List[Dict[str, Any]] = []
        occ_map: Dict[Any, int] = {}

        try:
            with pdfplumber.open(file_path) as pdf:
                if not pdf.pages:
                    return []

                p1_text = pdf.pages[0].extract_text() or ""
                subtype = "savings" if "saving" in p1_text.lower() else "checking"

                # Extract account number last 4
                # Note: Existing CSV records in finance.db standardize BofA 8035/8053 under "8053"
                acct_match = re.search(r"Account number:\s*([\d\s]+)", p1_text, re.IGNORECASE)
                raw_last4 = ""
                if acct_match:
                    digits = re.sub(r"\D", "", acct_match.group(1))
                    if len(digits) >= 4:
                        raw_last4 = digits[-4:]
                acct_num = "8053" if raw_last4 in ("8035", "8053", "") else raw_last4
                account_id = f"acc_bofa_{subtype}_{acct_num}"

                current_section: Optional[str] = None
                pending_tx: Optional[Dict[str, Any]] = None

                def flush_pending():
                    nonlocal pending_tx
                    if not pending_tx:
                        return
                    date_val = pending_tx["date"]
                    raw_amt = pending_tx["raw_amount"]
                    desc_val = re.sub(r"\s+", " ", pending_tx["desc"]).strip()
                    clean_desc = desc_val.upper()

                    desc_hash = hashlib.sha256(clean_desc.encode("utf-8")).hexdigest()[:10]
                    occ_key = ("bofa", date_val, f"{raw_amt:.2f}", desc_hash)
                    occ_idx = occ_map.get(occ_key, 0)
                    occ_map[occ_key] = occ_idx + 1
                    tx_id = f"tx_bofa_{date_val}_{abs(raw_amt):.2f}_{desc_hash}_{occ_idx}"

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
                        else:
                            tx_type = TransactionType.INCOME_DEPOSIT

                    transactions.append({
                        "id": tx_id,
                        "account_id": account_id,
                        "institution": CardInstitution.BANK_OF_AMERICA,
                        "date": date_val,
                        "amount": str(abs(raw_amt)),
                        "raw_amount": raw_amt,
                        "description": desc_val,
                        "tx_type": tx_type,
                        "status": "posted",
                        "details": {
                            "source_file": file_path.name,
                            "account_number": acct_num,
                            "subtype": subtype,
                            "institution": CardInstitution.BANK_OF_AMERICA.value,
                            "is_bank_account": True,
                        },
                    })
                    pending_tx = None

                for page in pdf.pages[1:]:
                    text = page.extract_text() or ""
                    for raw_line in text.splitlines():
                        line = raw_line.strip()
                        if not line:
                            continue
                        u = line.upper()

                        # Section transitions
                        if u == "DEPOSITS AND OTHER ADDITIONS":
                            flush_pending()
                            current_section = "deposits"
                            continue
                        if u in ("WITHDRAWALS AND OTHER SUBTRACTIONS", "OTHER SUBTRACTIONS", "ATM AND DEBIT CARD SUBTRACTIONS", "CHECKS", "SERVICE FEES"):
                            flush_pending()
                            current_section = "withdrawals"
                            continue
                        if u.startswith("WITHDRAWALS AND OTHER SUBTRACTIONS - CONTINUED") or u.startswith("OTHER SUBTRACTIONS - CONTINUED") or u.startswith("DEPOSITS AND OTHER ADDITIONS - CONTINUED"):
                            continue

                        if u.startswith("TOTAL ") or u.startswith("CONTINUED ON THE NEXT PAGE") or u.startswith("BRAILLE AND LARGE PRINT") or u.startswith("SHOP. VIEW INVENTORY") or u.startswith("PAGE "):
                            flush_pending()
                            if u.startswith("TOTAL "):
                                current_section = None
                            continue

                        if current_section is None:
                            continue

                        if _is_footer_or_skip_line(line):
                            continue

                        # Match start of a transaction: MM/DD/YY description amount
                        m = re.match(r"^(\d{2}/\d{2}/\d{2})\s+(.+?)\s+(-?[\d,]+\.\d{2})$", line)
                        if m:
                            flush_pending()
                            date_str, desc_part, amt_str = m.group(1), m.group(2), m.group(3)
                            try:
                                date_val = datetime.strptime(date_str, "%m/%d/%y").strftime("%Y-%m-%d")
                            except ValueError:
                                continue
                            amt = _clean_amount(amt_str)
                            if current_section == "withdrawals" and amt > 0:
                                amt = -amt
                            pending_tx = {
                                "date": date_val,
                                "desc": desc_part,
                                "raw_amount": amt,
                            }
                        elif pending_tx is not None:
                            # Continuation line of description
                            pending_tx["desc"] += " " + line

                flush_pending()
        except Exception as e:
            print(f"Error parsing BofA PDF {file_path}: {e}")

        return transactions
