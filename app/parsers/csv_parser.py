"""Smart CSV statement parser with format auto-detection for Citi, Amex, Discover, and Wells Fargo."""

import csv
import hashlib
import io
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.models import CardInstitution


def _parse_date(val: str) -> Optional[str]:
    """Normalizes various date formats to YYYY-MM-DD."""
    val = val.strip().strip("'\"").strip()
    if not val:
        return None
    for fmt in ("%m/%d/%Y", "%m/%d/%y", "%Y-%m-%d", "%d/%m/%Y", "%m-%d-%Y", "%b %d, %Y", "%d-%b-%Y"):
        try:
            return datetime.strptime(val, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None


def _clean_amount(val: Any) -> float:
    """Converts currency strings (e.g. $1,234.56, -$50.00, (50.00)) to float."""
    if val is None:
        return 0.0
    s = str(val).strip().replace("$", "").replace(",", "").strip()
    if not s:
        return 0.0
    # Handle accounting parenthesis for negative: (50.00) -> -50.00
    if s.startswith("(") and s.endswith(")"):
        s = "-" + s[1:-1].strip()
    try:
        return float(s)
    except ValueError:
        return 0.0


class CSVStatementParser:
    @staticmethod
    def detect_institution_and_headers(file_path: Path) -> Tuple[CardInstitution, List[str], int]:
        """Reads header rows to determine CardInstitution, columns, and header line index."""
        content = file_path.read_text(encoding="utf-8-sig", errors="replace")
        lines = [line.strip() for line in content.splitlines() if line.strip()]
        
        filename_lower = file_path.name.lower()
        
        # Check filename first
        detected_inst = CardInstitution.OTHER
        if "citi" in filename_lower:
            detected_inst = CardInstitution.CITI
        elif "amex" in filename_lower or "american_express" in filename_lower:
            detected_inst = CardInstitution.AMEX
        elif "discover" in filename_lower:
            detected_inst = CardInstitution.DISCOVER
        elif "wells" in filename_lower or "wf" in filename_lower:
            detected_inst = CardInstitution.WELLS_FARGO

        # Find header line
        header_idx = 0
        headers = []
        for i, line in enumerate(lines[:10]):
            try:
                row = list(csv.reader([line]))[0]
            except Exception:
                continue
            row_lower = [col.strip().lower() for col in row]
            
            # Check for Amex signature
            if any("appears on your statement as" in c or "extended details" in c for c in row_lower):
                return CardInstitution.AMEX, row, i
            # Check for Discover signature (classic or transaction_download.csv)
            if "trans. date" in row_lower or "post date" in row_lower:
                return CardInstitution.DISCOVER, row, i
            if "transaction date" in row_lower and "posted date" in row_lower and "card no." in row_lower:
                return CardInstitution.DISCOVER, row, i
            # Check for Wells Fargo Credit Card Year-End report signature
            if "master category" in row_lower and "payment method" in row_lower and "payee" in row_lower:
                return CardInstitution.WELLS_FARGO, row, i
            # Check for Citi signature
            if "debit" in row_lower and "credit" in row_lower and any("date" in c for c in row_lower):
                if detected_inst == CardInstitution.OTHER:
                    detected_inst = CardInstitution.CITI
                return detected_inst, row, i
            # Check for general date & description headers
            if any("date" in c for c in row_lower) and any("desc" in c or "memo" in c or "merchant" in c for c in row_lower):
                return detected_inst, row, i
            # Check for Wells Fargo headerless pattern: Date, Amount, *, *, Description
            if len(row) >= 5 and _parse_date(row[0]) is not None:
                if detected_inst == CardInstitution.OTHER:
                    detected_inst = CardInstitution.WELLS_FARGO
                return detected_inst, ["Date", "Amount", "Flag1", "Flag2", "Description"], 0

        # Default fallback
        if lines:
            try:
                first_row = list(csv.reader([lines[0]]))[0]
                return detected_inst, first_row, 0
            except Exception:
                pass
        return detected_inst, [], 0

    @staticmethod
    def parse(file_path: Path, forced_institution: Optional[CardInstitution] = None) -> List[Dict[str, Any]]:
        """Parses a CSV statement file into a standardized list of raw transaction dicts."""
        content = file_path.read_text(encoding="utf-8-sig", errors="replace")
        if not content.strip():
            return []

        inst, headers, header_idx = CSVStatementParser.detect_institution_and_headers(file_path)
        if forced_institution:
            inst = forced_institution

        # Use full CSV reader so multiline quoted fields (e.g. Amex Extended Details) are parsed cleanly
        all_rows = [row for row in csv.reader(io.StringIO(content)) if row and any(c.strip() for c in row)]
        if not all_rows:
            return []

        # Map column positions
        headers_lower = [h.strip().lower() for h in headers]
        is_wf_year_end = (
            inst == CardInstitution.WELLS_FARGO
            and "master category" in headers_lower
            and "payment method" in headers_lower
        )
        
        date_col = -1
        desc_col = -1
        amount_col = -1
        debit_col = -1
        credit_col = -1
        category_col = -1

        for idx, h in enumerate(headers_lower):
            if "date" in h and ("trans" in h or "post" in h or date_col == -1):
                date_col = idx
            elif h in ("description", "desc", "merchant", "memo", "narrative"):
                desc_col = idx
            elif desc_col == -1 and any(k in h for k in ("description", "desc", "merchant", "narrative", "memo")):
                desc_col = idx
            elif h == "amount":
                amount_col = idx
            elif "debit" in h:
                debit_col = idx
            elif "credit" in h:
                credit_col = idx
            elif "category" in h:
                category_col = idx

        # Detect if first row is already a transaction (headerless file)
        first_row_cells = all_rows[0] if all_rows else []
        is_first_row_data = bool(first_row_cells and _parse_date(first_row_cells[0]) is not None)
        
        is_wf_headerless = (
            inst == CardInstitution.WELLS_FARGO and
            len(first_row_cells) >= 5 and
            is_first_row_data
        )

        transactions = []
        start_line = 0 if is_first_row_data else (header_idx + 1)
        occ_map = {}

        for row in all_rows[start_line:]:
            if not row or len(row) < 2:
                continue

            # Skip subheaders or summary lines
            if any(term in row[0].lower() for term in ("total", "opening balance", "closing balance", "summary")):
                continue

            date_val = None
            desc_val = ""
            amount_val = 0.0
            cat_val = ""

            if is_wf_headerless and len(row) >= 5:
                date_val = _parse_date(row[0])
                raw_amt = _clean_amount(row[1])
                # In WF credit card exports, debits are negative (-120.00) or positive
                # Standardize: purchases positive, payments negative
                amount_val = -raw_amt if raw_amt < 0 else raw_amt
                desc_val = row[4].strip()
            else:
                # Extract date
                if date_col >= 0 and date_col < len(row):
                    date_val = _parse_date(row[date_col])
                else:
                    for col in row:
                        parsed = _parse_date(col)
                        if parsed:
                            date_val = parsed
                            break

                if not date_val:
                    continue

                # Extract description
                if desc_col >= 0 and desc_col < len(row):
                    desc_val = row[desc_col].strip()
                else:
                    for idx, col in enumerate(row):
                        if idx != date_col and _parse_date(col) is None and _clean_amount(col) == 0.0:
                            desc_val = col.strip()
                            break

                # Extract amount
                if debit_col >= 0 and credit_col >= 0:
                    debit_amt = _clean_amount(row[debit_col]) if debit_col < len(row) else 0.0
                    credit_amt = _clean_amount(row[credit_col]) if credit_col < len(row) else 0.0
                    if debit_amt != 0.0:
                        amount_val = abs(debit_amt)  # Purchase / Debit (positive)
                    elif credit_amt != 0.0:
                        amount_val = -abs(credit_amt)  # Payment / Refund / Credit (negative)
                elif amount_col >= 0 and amount_col < len(row):
                    raw_amt = _clean_amount(row[amount_col])
                    if inst == CardInstitution.WELLS_FARGO and not is_wf_year_end:
                        # In standard Wells Fargo credit card exports, negative is charge, positive is payment/credit
                        # Year-End CSV reports use positive for charges and negative for credits/returns.
                        amount_val = abs(raw_amt) if raw_amt < 0 else -abs(raw_amt)
                    else:
                        amount_val = raw_amt
                else:
                    for idx, col in enumerate(row):
                        if idx != date_col:
                            amt = _clean_amount(col)
                            if amt != 0.0:
                                amount_val = amt
                                break

                # Extract category if present
                if category_col >= 0 and category_col < len(row):
                    cat_val = row[category_col].strip()

            if not desc_val:
                desc_val = "Transaction"

            clean_desc = re.sub(r"\s+", " ", desc_val.upper()).strip()
            desc_hash = hashlib.sha256(clean_desc.encode("utf-8")).hexdigest()[:10]
            amt_key = f"{amount_val:.2f}"
            occ_key = (inst.name.lower(), str(date_val), amt_key, desc_hash)
            occ_idx = occ_map.get(occ_key, 0)
            occ_map[occ_key] = occ_idx + 1

            tx_id = f"tx_{inst.name.lower()}_{date_val}_{abs(amount_val):.2f}_{desc_hash}_{occ_idx}"

            transactions.append({
                "id": tx_id,
                "account_id": f"acc_{inst.name.lower()}_statement",
                "institution": inst,
                "date": date_val,
                "amount": str(amount_val),
                "raw_amount": amount_val,
                "description": desc_val,
                "status": "posted",
                "details": {
                    "source_file": file_path.name,
                    "account_number": "card",
                    "category": cat_val,
                    "institution": inst.value
                }
            })

        return transactions
