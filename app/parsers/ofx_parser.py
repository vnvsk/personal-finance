"""OFX and QFX bank statement parser for Citi, Amex, Discover, and Wells Fargo."""

import hashlib
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
from app.models import CardInstitution


class OFXStatementParser:
    @staticmethod
    def parse(file_path: Path, forced_institution: Optional[CardInstitution] = None) -> List[Dict[str, Any]]:
        """Parses an OFX or QFX statement file into standardized transaction dicts."""
        content = file_path.read_text(encoding="utf-8-sig", errors="replace")
        
        # Detect institution from file content or filename
        detected_inst = forced_institution or OFXStatementParser._detect_institution(content, file_path.name)
        
        # Extract <STMTTRN> blocks
        trn_blocks = re.findall(r"<STMTTRN>(.*?)</STMTTRN>", content, re.DOTALL | re.IGNORECASE)
        # Some legacy SGML OFX files do not have closing tags </STMTTRN>
        if not trn_blocks:
            raw_splits = re.split(r"<STMTTRN>", content, flags=re.IGNORECASE)
            trn_blocks = raw_splits[1:] if len(raw_splits) > 1 else []

        transactions = []
        for block in trn_blocks:
            trntype = OFXStatementParser._extract_tag(block, "TRNTYPE")
            dtposted = OFXStatementParser._extract_tag(block, "DTPOSTED")
            trnamt = OFXStatementParser._extract_tag(block, "TRNAMT")
            fitid = OFXStatementParser._extract_tag(block, "FITID")
            name = OFXStatementParser._extract_tag(block, "NAME")
            memo = OFXStatementParser._extract_tag(block, "MEMO")

            if not dtposted or not trnamt:
                continue

            date_formatted = OFXStatementParser._format_ofx_date(dtposted)
            if not date_formatted:
                continue

            try:
                amt_float = float(re.sub(r"[^\d.-]", "", trnamt))
            except ValueError:
                continue

            desc = name or memo or "Transaction"
            if name and memo and memo.lower() not in name.lower():
                desc = f"{name} - {memo}"

            # Standardize sign:
            # In standard OFX credit card statements, purchases are negative TRNAMT (-45.20) and payments/credits are positive (+500.00).
            # Convert so: Purchases/Debits are positive amounts, and Credits/Payments/Refunds are negative amounts.
            amount_std = -amt_float

            clean_desc = re.sub(r"\s+", " ", desc.upper()).strip()
            desc_hash = hashlib.sha256(clean_desc.encode("utf-8")).hexdigest()[:10]
            tx_id = fitid or f"ofx_{detected_inst.name.lower()}_{date_formatted}_{abs(amt_float):.2f}_{desc_hash}"

            transactions.append({
                "id": tx_id,
                "account_id": f"acc_{detected_inst.name.lower()}_ofx",
                "institution": detected_inst,
                "date": date_formatted,
                "amount": str(amount_std),
                "description": desc.strip(),
                "status": "posted",
                "details": {
                    "source_file": file_path.name,
                    "fitid": fitid,
                    "trntype": trntype,
                    "institution": detected_inst.value
                }
            })

        return transactions

    @staticmethod
    def _extract_tag(block: str, tag: str) -> str:
        # Matches <TAG>Value</TAG> or <TAG>Value
        pattern = rf"<{tag}>([^<\r\n]+)"
        match = re.search(pattern, block, re.IGNORECASE)
        return match.group(1).strip() if match else ""

    @staticmethod
    def _format_ofx_date(dt_str: str) -> Optional[str]:
        # Formats: 20260803120000 or 20260803
        clean = re.sub(r"[^\d]", "", dt_str)
        if len(clean) >= 8:
            yyyy = clean[:4]
            mm = clean[4:6]
            dd = clean[6:8]
            return f"{yyyy}-{mm}-{dd}"
        return None

    @staticmethod
    def _detect_institution(content: str, filename: str) -> CardInstitution:
        text = f"{filename} {content}".lower()
        if "citi" in text:
            return CardInstitution.CITI
        if "amex" in text or "american express" in text:
            return CardInstitution.AMEX
        if "discover" in text:
            return CardInstitution.DISCOVER
        if "wells" in text or "wf" in text:
            return CardInstitution.WELLS_FARGO
        return CardInstitution.OTHER
