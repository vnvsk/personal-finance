"""Family account ownership and spend segregation engine (Person 1, Person 2, Joint)."""

import json
import re
from enum import Enum
from pathlib import Path
from typing import Any, Dict, Optional, Tuple


class AccountOwner(str, Enum):
    PERSON_1 = "Person 1"
    PERSON_2 = "Person 2"
    JOINT = "Joint (Both)"


CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "ownership_config.json"

DEFAULT_CONFIG: Dict[str, Any] = {
    "person_1_label": "Person 1 (Naga)",
    "person_2_label": "Person 2 (Swathi)",
    "joint_label": "Joint (Both)",
    "person_1_keywords": ["NAGA", "SIVA", "VALLURIPALLI,SIVA", "N V SIVA"],
    "person_2_keywords": ["SWATHI", "KILARU"],
    "file_mapping": {
        "Amex1.csv": "Person 1",
        "Amex2.csv": "Person 1",
        "Amex4.csv": "Person 1",
        "Citi_2025.CSV": "Person 1",
        "Citi_2026.CSV": "Person 1",
        "Discover-AllAvailable-20260830.csv": "Person 2",
        "WF_2025.csv": "Joint (Both)",
        "WF_2026.csv": "Joint (Both)",
        "Bofa8035_2025.csv": "Person 1",
        "Bofa8035_2026.csv": "Person 1",
        "WellsFargo_PMA_2025.csv": "Joint (Both)",
        "WellsFargo_PMA_2026.csv": "Joint (Both)",
    },
    "account_mapping": {
        "acc_chase_checking_9500": "Person 2",
        "acc_chase_savings_7618": "Person 2",
        "acc_chase_savings_6695": "Person 2",
        "acc_chase_savings_6703": "Person 2",
        "acc_chase_checking_0150": "Person 1",
        "acc_chase_checking": "Person 1",
        "acc_chase_savings": "Person 1",
        "acc_bofa_checking_8053": "Person 1",
        "acc_bofa_checking_8035": "Person 1",
        "acc_bofa_checking": "Person 1",
        "acc_bofa_savings": "Person 1",
        "acc_dcu_checking": "Person 1",
        "acc_dcu_savings": "Person 1",
        "acc_discover": "Person 2",
        "acc_amex": "Person 1",
        "acc_wells_fargo_credit": "Joint (Both)",
        "acc_wellsfargobank_checking": "Joint (Both)",
        "acc_wellsfargobank_savings": "Joint (Both)",
    }
}


class OwnershipResolver:
    @classmethod
    def load_config(cls) -> Dict[str, Any]:
        if CONFIG_PATH.exists():
            try:
                return json.loads(CONFIG_PATH.read_text())
            except Exception:
                pass
        CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
        CONFIG_PATH.write_text(json.dumps(DEFAULT_CONFIG, indent=2))
        return DEFAULT_CONFIG

    @classmethod
    def save_config(cls, cfg: Dict[str, Any]) -> None:
        CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
        CONFIG_PATH.write_text(json.dumps(cfg, indent=2))

    @classmethod
    def get_labels(cls) -> Tuple[str, str, str]:
        cfg = cls.load_config()
        p1 = cfg.get("person_1_label", "Person 1 (Naga)")
        p2 = cfg.get("person_2_label", "Person 2 (Swathi)")
        joint = cfg.get("joint_label", "Joint (Both)")
        return p1, p2, joint

    @classmethod
    def resolve_owner(
        cls,
        account_id: str = "",
        source_file: str = "",
        description: str = "",
        member_name: str = "",
        details: Optional[Dict[str, Any]] = None
    ) -> str:
        """Resolves the owner (Person 1, Person 2, or Joint) for a transaction."""
        cfg = cls.load_config()
        p1_label = cfg.get("person_1_label", "Person 1 (Naga)")
        p2_label = cfg.get("person_2_label", "Person 2 (Swathi)")
        joint_label = cfg.get("joint_label", "Joint (Both)")

        p1_kws = [k.upper() for k in cfg.get("person_1_keywords", ["NAGA", "SIVA"])]
        p2_kws = [k.upper() for k in cfg.get("person_2_keywords", ["SWATHI", "KILARU"])]

        # 1. Check explicit member_name (e.g. authorized user cards on statement)
        if member_name:
            m_upper = member_name.upper()
            if any(k in m_upper for k in p2_kws) or "TANISHKA" in m_upper or "SRIYAN" in m_upper:
                return p2_label
            if any(k in m_upper for k in p1_kws):
                return p1_label

        src_lower = source_file.lower()
        acc_lower = account_id.lower()

        # 2. Chase Swathi & Kids Accounts (9500 Checking, 7618 Savings, 6695 Tanishka, 6703 Sriyan)
        if any(k in src_lower or k in acc_lower for k in ["9500", "7618", "6695", "6703"]):
            return p2_label

        # 3. Chase Naga Account (0150 Checking)
        if "0150" in src_lower or "0150" in acc_lower:
            return p1_label

        # 4. Discover Card is owned by Swathi (Person 2)
        if "discover" in src_lower or "discover" in acc_lower:
            return p2_label

        # 5. Wells Fargo Credit Card & PMA Account (1253) are Joint (Both)
        if any(k in src_lower for k in ["wf_2025", "wf_2026", "wellsfargo_pma"]) or \
           any(k in acc_lower for k in ["wells_fargo_credit", "wf_credit", "wellsfargobank"]) or \
           "1253" in account_id:
            return joint_label

        # 6. American Express is owned by Naga (Person 1)
        if "amex" in src_lower or "amex" in acc_lower:
            return p1_label

        # 7. Bank of America (8053 / 8035) & DCU are strictly owned by Naga (Person 1)
        if "bofa" in src_lower or "bofa" in acc_lower or "8053" in acc_lower or "8035" in acc_lower:
            return p1_label
        if "dcu" in src_lower or "dcu" in acc_lower or "stmt_" in src_lower:
            return p1_label

        # 6. Check transaction description memos for other accounts
        desc_upper = description.upper()
        if any(f"INDN:{k}" in desc_upper or f" {k} " in f" {desc_upper} " for k in p2_kws):
            return p2_label
        if any(f"INDN:{k}" in desc_upper for k in p1_kws):
            return p1_label

        # 3. Check source_file mapping
        if source_file:
            for fn, owner_type in cfg.get("file_mapping", {}).items():
                if fn.lower() == source_file.lower() or fn.lower() in source_file.lower():
                    if "person 1" in owner_type.lower():
                        return p1_label
                    if "person 2" in owner_type.lower():
                        return p2_label
                    return joint_label

            # Chase statement PDF pattern -> Person 1
            if "statements-0150" in source_file:
                return p1_label

        # 4. Check account_id mapping
        if account_id:
            for acc_pat, owner_type in cfg.get("account_mapping", {}).items():
                if acc_pat.lower() in account_id.lower():
                    if "person 1" in owner_type.lower():
                        return p1_label
                    if "person 2" in owner_type.lower():
                        return p2_label
                    return joint_label

        # 5. Default fallback
        return joint_label
