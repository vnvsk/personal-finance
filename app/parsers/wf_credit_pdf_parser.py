"""Wells Fargo Credit Card PDF statement parser."""

import hashlib
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import pdfplumber

from app.models import CardInstitution


class WFCreditPDFParser:
    @staticmethod
    def detect_wf_credit_pdf(file_path: Path) -> bool:
        """Detects if a PDF file is a Wells Fargo credit card statement."""
        try:
            with pdfplumber.open(file_path) as pdf:
                if not pdf.pages:
                    return False
                first_page = (pdf.pages[0].extract_text() or "").lower()
                if "wells fargo" in first_page and (
                    "account ending in" in first_page or "wells fargo card services" in first_page
                ) and "transactions" in first_page:
                    return True
        except Exception:
            pass
        return False

    @staticmethod
    def parse(file_path: Path) -> List[Dict[str, Any]]:
        """Parses a Wells Fargo credit card PDF statement into normalized transaction dicts.
        Convention matches CSVStatementParser: purchases/fees/interest positive, payments/credits negative.
        """
        transactions: List[Dict[str, Any]] = []
        occ_map: Dict[Any, int] = {}

        try:
            with pdfplumber.open(file_path) as pdf:
                full_text = "\n".join((p.extract_text() or "") for p in pdf.pages)

                # Extract statement period to resolve MM/DD years accurately
                start_dt: Optional[datetime] = None
                end_dt: Optional[datetime] = None
                pm = re.search(
                    r"Statement Period\s+(\d{2}/\d{2}/\d{4})\s+to\s+(\d{2}/\d{2}/\d{4})",
                    full_text,
                    re.IGNORECASE,
                )
                if pm:
                    start_dt = datetime.strptime(pm.group(1), "%m/%d/%Y")
                    end_dt = datetime.strptime(pm.group(2), "%m/%d/%Y")

                acct_m = re.search(r"Account ending in\s+(\d{4})", full_text, re.IGNORECASE)
                last4 = acct_m.group(1) if acct_m else "7056"

                def resolve_date(mmdd: str) -> Optional[str]:
                    m_i, d_i = int(mmdd[:2]), int(mmdd[3:5])
                    if start_dt and end_dt:
                        if start_dt.year == end_dt.year:
                            yr = end_dt.year
                        else:
                            yr = start_dt.year if m_i >= start_dt.month else end_dt.year
                    else:
                        yr = 2026
                    try:
                        return datetime(yr, m_i, d_i).strftime("%Y-%m-%d")
                    except ValueError:
                        return None

                section: Optional[str] = None
                in_transactions = False

                for raw_line in full_text.splitlines():
                    line = raw_line.strip()
                    if not line:
                        continue
                    u = line.upper()

                    if u == "TRANSACTIONS" or u.startswith("TRANSACTIONS (CONTINUED"):
                        in_transactions = True
                        continue
                    if not in_transactions:
                        continue

                    if "TOTALS YEAR-TO-DATE" in u or "NOTICE: SEE REVERSE SIDE" in u or "DETACH AND MAIL" in u:
                        in_transactions = False
                        section = None
                        continue

                    if u == "PAYMENTS":
                        section = "credit"
                        continue
                    if u == "OTHER CREDITS":
                        section = "credit"
                        continue
                    if u.startswith("PURCHASES, BALANCE TRANSFERS"):
                        section = "charge"
                        continue
                    if u == "FEES CHARGED":
                        section = "charge"
                        continue
                    if u == "INTEREST CHARGED":
                        section = "charge"
                        continue
                    if u.startswith("TOTAL "):
                        continue
                    if section is None:
                        continue

                    # Match transaction line: optional 4-digit card ending, Trans MM/DD, Post MM/DD, optional RefNum, Desc, Amount
                    m = re.match(
                        r"^(?:(\d{4})\s+)?(\d{2}/\d{2})\s+(\d{2}/\d{2})\s+(?:([A-Z0-9]{10,})\s+)?(.+?)\s+([\d,]+\.\d{2})$",
                        line,
                    )
                    if not m:
                        continue

                    trans_mmdd = m.group(2)
                    desc_val = re.sub(r"\s+", " ", m.group(5)).strip()
                    amt_val = float(m.group(6).replace(",", ""))
                    date_val = resolve_date(trans_mmdd)
                    if not date_val or amt_val == 0.0:
                        continue

                    raw_amt = -abs(amt_val) if section == "credit" else abs(amt_val)

                    clean_desc = desc_val.upper()
                    desc_hash = hashlib.sha256(clean_desc.encode("utf-8")).hexdigest()[:10]
                    occ_key = ("wells_fargo", date_val, f"{raw_amt:.2f}", desc_hash)
                    occ_idx = occ_map.get(occ_key, 0)
                    occ_map[occ_key] = occ_idx + 1
                    tx_id = f"tx_wells_fargo_{date_val}_{abs(raw_amt):.2f}_{desc_hash}_{occ_idx}"

                    transactions.append({
                        "id": tx_id,
                        "account_id": "acc_wells_fargo_statement",
                        "institution": CardInstitution.WELLS_FARGO,
                        "date": date_val,
                        "amount": str(raw_amt),
                        "raw_amount": raw_amt,
                        "description": desc_val,
                        "status": "posted",
                        "details": {
                            "source_file": file_path.name,
                            "account_number": last4,
                            "institution": CardInstitution.WELLS_FARGO.value,
                            "subtype": "credit_card",
                        },
                    })
        except Exception as e:
            print(f"Error parsing Wells Fargo Credit PDF {file_path}: {e}")

        return transactions
