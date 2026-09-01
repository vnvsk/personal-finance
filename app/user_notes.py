"""User notes and spend reason manager for personal finance transactions."""

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

NOTES_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "user_notes.json"

DEFAULT_KEYWORD_RULES: List[Tuple[str, str, str]] = [
    (r"SCHOLARSHARE", "529 College Savings Plan (Tanishka & Sriyan)", "Kids & Education"),
    (r"TRUIST|BB&T", "39337 Ide Ct Primary Residence Mortgage", "Primary Home (39337)"),
    (r"DONOHUE|SLENDERLEAF|MARBLE FALLS", "Austin (145 Slenderleaf Dr) Tenant Rent", "Rental - Austin"),
    (r"TRINITY TEXAS", "Austin (145 Slenderleaf Dr) Tenant Rent (Trinity Texas)", "Rental - Austin"),
    (r"LAKEVIEW", "Austin Rental Property Mortgage", "Rental - Austin"),
    (r"MORRIS PLACE|TALIS", "RTP 1044 HOA Dues", "Rental - RTP"),
    (r"ACWD|ALAMEDACWD", "ACWD Water Utility (39337)", "Primary Home (39337)"),
    (r"ALAMEDA.*TAX|ALAMEDA CO", "39337 Alameda County Property Tax", "Primary Home (39337)"),
    (r"TRAVIS.*TAX|TRAVIS CO", "Austin Travis County Property Tax", "Rental - Austin"),
    (r"WAKE.*TAX|WAKE CO|WAKE COUNTY", "RTP Wake County Property Tax", "Rental - RTP"),
    (r"INDIA CASH|INDIAN MARKET|INDIA METRO|NEW INDIA BAZAR|INDIAN SPICES|INSTAMART", "Indian / Asian Grocery Store", "Groceries"),
    (r"AIR INDIA|INDIAN EAGLE", "Flight / Airline Booking", "Travel & Vacation"),
    (r"REMITLY|VIANEX|XOOM", "India Family Remittance / Investment", "India Remittances"),
    (r"SHAUNA", "Austin Rental Property Management", "Rental - Austin"),
    (r"KUMON", "Kids Kumon Math & Reading", "Kids & Education"),
    (r"CHESS", "Kids Chess Coaching", "Kids & Education"),
    (r"SWIMMING|AQUATICS|BAY CLUB", "Kids Swimming Lessons", "Kids & Education"),
    (r"FREMONT REC", "Fremont Recreation Kids Camp/Classes", "Kids & Education"),
    (r"REPUBLIC", "Trash & Recycling Utility (39337)", "Utilities & Bills"),
    (r"PG&E|PGE|PGANDE|PACIFIC GAS", "Electricity & Gas Utility (39337)", "Utilities & Bills"),
    (r"COMCAST|XFINITY", "High-Speed Internet & Mobile", "Utilities & Telecom"),
    (r"TELLO", "Mobile Plan", "Utilities & Telecom"),
    (r"USATAXPYMT|IRS DES:USATAXPYMT", "Federal IRS Estimated Tax Payment", "Taxes & Compliance"),
    (r"FRANCHISE TAX BO|CA FTB", "California FTB Estimated Tax Payment", "Taxes & Compliance"),
    (r"CISCO SYSTEMS", "Cisco Payroll Direct Deposit (Naga)", "Salaries & Payroll"),
    (r"ZUORA", "Zuora Payroll Direct Deposit (Swathi)", "Salaries & Payroll"),
    (r"ZENDESK", "Zendesk Payroll Direct Deposit (Swathi)", "Salaries & Payroll"),
    (r"DIRECTED IRA", "Self-Directed IRA Account Fee", "Investments & Retirement"),
    (r"PROTECTIVE.*INS|PROTECTIVE LIFE", "Protective Term Life Insurance", "Insurance"),
    (r"PROGRESSIVE", "Progressive Auto / Property Insurance", "Insurance"),
    (r"AAA.*INS", "AAA Auto/Home Insurance", "Insurance"),
    (r"CHASE AUTO", "Tesla Monthly Lease Payment (Chase Auto)", "Transportation & Gas"),
    (r"TESLA", "Tesla Vehicle / Connectivity / Supercharging", "Transportation & Gas"),
    (r"BESTMINNEHAHA|BESTMARYDALE|BESTPAUL|BESTMARY|MINNEHAHA|MARYDALE", "Multi-Unit Real Estate Investment Quarterly Dividend", "Investments & Dividends"),
]


class UserNotesManager:
    @classmethod
    def load_notes_config(cls) -> Dict[str, Any]:
        if NOTES_CONFIG_PATH.exists():
            try:
                return json.loads(NOTES_CONFIG_PATH.read_text())
            except Exception:
                pass
        
        default_cfg = {
            "explicit_tx_notes": {
                # Seeded from ManualRecon1.xlsx
                "tx_citi_2025-02-14_3153.13": "Living Room Sofas (Costco)",
                "tx_citi_2025-02-20_136.00": "Tasmania Vacation Home Reservation",
                "tx_wf_2025-02-10_163.69": "Austin Rental Garage Repair",
                "tx_bofa_2025-02-05_40000.00": "Taylor Townhome Deposit 1 (Cinqro BofA -> Siva BofA)",
                "tx_bofa_2025-02-06_39350.00": "Taylor Townhome Deposit Payment to Title Escrow",
            },
            "custom_keyword_rules": [
                {"pattern": "COSTCO.*SOFA", "note": "Furniture & Living Room", "entity": "Household"},
                {"pattern": "TASMANIA", "note": "Tasmania Family Vacation", "entity": "Travel"},
                {"pattern": "AUSTIN GARAGE", "note": "Austin Rental Repair", "entity": "Rental - Austin"}
            ]
        }
        NOTES_CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
        NOTES_CONFIG_PATH.write_text(json.dumps(default_cfg, indent=2))
        return default_cfg

    @classmethod
    def save_notes_config(cls, cfg: Dict[str, Any]) -> None:
        NOTES_CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
        NOTES_CONFIG_PATH.write_text(json.dumps(cfg, indent=2))

    @classmethod
    def set_note_for_tx(cls, tx_id: str, note: str) -> None:
        cfg = cls.load_notes_config()
        if "explicit_tx_notes" not in cfg:
            cfg["explicit_tx_notes"] = {}
        cfg["explicit_tx_notes"][tx_id] = note
        cls.save_notes_config(cfg)

    @classmethod
    def add_keyword_rule(cls, pattern: str, note: str, entity: str = "") -> None:
        cfg = cls.load_notes_config()
        if "custom_keyword_rules" not in cfg:
            cfg["custom_keyword_rules"] = []
        cfg["custom_keyword_rules"].append({"pattern": pattern, "note": note, "entity": entity})
        cls.save_notes_config(cfg)

    @classmethod
    def resolve_note_and_entity(
        cls,
        tx_id: str,
        description: str,
        merchant_name: str = "",
        details: Optional[Dict[str, Any]] = None
    ) -> Tuple[str, str]:
        """Resolves user notes/reasons and entity tag for a transaction."""
        cfg = cls.load_notes_config()
        
        # 1. Check explicit tx_id note
        explicit = cfg.get("explicit_tx_notes", {})
        if tx_id in explicit:
            return explicit[tx_id], "Annotated"

        # 2. Check custom keyword rules
        text_to_check = f"{merchant_name} {description}".upper()
        for rule in cfg.get("custom_keyword_rules", []):
            pat = rule.get("pattern", "")
            if pat and re.search(pat, text_to_check, re.IGNORECASE):
                return rule.get("note", ""), rule.get("entity", "")

        # 3. Check default keyword rules
        for pattern, note, entity in DEFAULT_KEYWORD_RULES:
            if re.search(pattern, text_to_check, re.IGNORECASE):
                return note, entity

        return "", ""
