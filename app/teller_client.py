"""Teller.io API Client with mTLS support and built-in sandbox mock data for Citi, Amex, Discover, and Wells Fargo."""

import os
import ssl
from typing import Any, Dict, List, Optional
import httpx
from dotenv import load_dotenv

from app.models import Account, CardInstitution

load_dotenv()


class TellerClient:
    def __init__(
        self,
        app_id: Optional[str] = None,
        token: Optional[str] = None,
        cert_path: Optional[str] = None,
        key_path: Optional[str] = None,
        environment: Optional[str] = None
    ):
        self.app_id = app_id or os.getenv("TELLER_APP_ID", "")
        self.token = token or os.getenv("TELLER_TOKEN", "")
        self.cert_path = cert_path or os.getenv("TELLER_CERT_PATH", "")
        self.key_path = key_path or os.getenv("TELLER_KEY_PATH", "")
        self.environment = environment or os.getenv("TELLER_ENVIRONMENT", "sandbox")
        self.base_url = os.getenv("TELLER_API_BASE_URL", "https://api.teller.io")

    @property
    def is_live_configured(self) -> bool:
        """Checks if real Teller credentials and mTLS certificates exist."""
        has_token = bool(self.token)
        has_certs = bool(self.cert_path and self.key_path and os.path.exists(self.cert_path) and os.path.exists(self.key_path))
        return has_token or has_certs

    def _get_http_client(self) -> httpx.Client:
        """Creates an httpx client with mTLS certificates if present."""
        kwargs: Dict[str, Any] = {"base_url": self.base_url, "timeout": 30.0}
        
        if self.cert_path and self.key_path and os.path.exists(self.cert_path) and os.path.exists(self.key_path):
            kwargs["cert"] = (self.cert_path, self.key_path)
            
        if self.token:
            kwargs["auth"] = (self.token, "")
            
        return httpx.Client(**kwargs)

    def list_accounts(self) -> List[Account]:
        """Fetches accounts from Teller.io or returns Sandbox mock accounts."""
        if not self.is_live_configured or self.environment == "sandbox":
            return self._get_mock_accounts()

        try:
            with self._get_http_client() as client:
                res = client.get("/accounts")
                res.raise_for_status()
                data = res.json()
                accounts = []
                for item in data:
                    inst = CardInstitution.from_string(item.get("institution", {}).get("name", ""))
                    accounts.append(Account(
                        account_id=item["id"],
                        institution=inst,
                        institution_id=item.get("institution", {}).get("id", ""),
                        name=item.get("name", "Credit Card"),
                        last_four=item.get("last_four", "0000"),
                        subtype=item.get("subtype", "credit_card"),
                        currency=item.get("currency", "USD"),
                        enrollment_id=item.get("enrollment_id")
                    ))
                return accounts
        except Exception as e:
            print(f"Warning: Failed to fetch live Teller accounts ({e}). Falling back to sandbox.")
            return self._get_mock_accounts()

    def get_account_balances(self, account_id: str) -> Dict[str, Optional[float]]:
        if not self.is_live_configured or self.environment == "sandbox":
            mock_accs = {acc.account_id: acc for acc in self._get_mock_accounts()}
            acc = mock_accs.get(account_id)
            if acc:
                return {
                    "ledger": acc.balance_current,
                    "available": acc.balance_available,
                    "limit": acc.balance_limit
                }
            return {"ledger": 0.0, "available": 0.0, "limit": 0.0}

        try:
            with self._get_http_client() as client:
                res = client.get(f"/accounts/{account_id}/balances")
                res.raise_for_status()
                data = res.json()
                return {
                    "ledger": float(data.get("ledger", 0.0)) if data.get("ledger") is not None else None,
                    "available": float(data.get("available", 0.0)) if data.get("available") is not None else None,
                    "limit": float(data.get("limit", 0.0)) if data.get("limit") is not None else None,
                }
        except Exception as e:
            print(f"Warning: Failed to fetch balances for {account_id}: {e}")
            return {"ledger": 0.0, "available": 0.0, "limit": 0.0}

    def get_transactions(
        self,
        account_id: str,
        count: int = 100,
        from_id: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """Fetches raw transactions for an account from Teller.io or returns mock data."""
        if not self.is_live_configured or self.environment == "sandbox":
            return self._get_mock_transactions_for_account(account_id)

        try:
            with self._get_http_client() as client:
                params: Dict[str, Any] = {"count": count}
                if from_id:
                    params["from_id"] = from_id
                res = client.get(f"/accounts/{account_id}/transactions", params=params)
                res.raise_for_status()
                return res.json()
        except Exception as e:
            print(f"Warning: Failed to fetch transactions for {account_id} from Teller: {e}")
            return self._get_mock_transactions_for_account(account_id)

    # --- Built-in Mock Sandbox for Citi, Amex, Discover, and Wells Fargo ---

    def _get_mock_accounts(self) -> List[Account]:
        return [
            Account(
                account_id="acc_citi_doublecash_01",
                institution=CardInstitution.CITI,
                institution_id="citi",
                name="Citi Double Cash Card",
                last_four="4821",
                subtype="credit_card",
                currency="USD",
                balance_current=1450.75,
                balance_available=8549.25,
                balance_limit=10000.00,
                enrollment_id="enr_citi_mock"
            ),
            Account(
                account_id="acc_amex_gold_02",
                institution=CardInstitution.AMEX,
                institution_id="american_express",
                name="American Express Gold Card",
                last_four="3009",
                subtype="credit_card",
                currency="USD",
                balance_current=2340.50,
                balance_available=12659.50,
                balance_limit=15000.00,
                enrollment_id="enr_amex_mock"
            ),
            Account(
                account_id="acc_discover_it_03",
                institution=CardInstitution.DISCOVER,
                institution_id="discover",
                name="Discover it Cash Back",
                last_four="9124",
                subtype="credit_card",
                currency="USD",
                balance_current=680.20,
                balance_available=7319.80,
                balance_limit=8000.00,
                enrollment_id="enr_discover_mock"
            ),
            Account(
                account_id="acc_wf_active_04",
                institution=CardInstitution.WELLS_FARGO,
                institution_id="wells_fargo",
                name="Wells Fargo Active Cash Card",
                last_four="7752",
                subtype="credit_card",
                currency="USD",
                balance_current=890.10,
                balance_available=5109.90,
                balance_limit=6000.00,
                enrollment_id="enr_wf_mock"
            )
        ]

    def _get_mock_transactions_for_account(self, account_id: str) -> List[Dict[str, Any]]:
        # Mock dataset with representative spends, returns, and card payments across cards
        all_mock_txs: Dict[str, List[Dict[str, Any]]] = {
            "acc_citi_doublecash_01": [
                {
                    "id": "txn_citi_01",
                    "account_id": "acc_citi_doublecash_01",
                    "date": "2026-08-03",
                    "amount": "145.20",
                    "description": "WHOLE FOODS MARKET #1023",
                    "status": "posted",
                    "details": {"category": "groceries", "counterparty": {"name": "Whole Foods Market"}}
                },
                {
                    "id": "txn_citi_02",
                    "account_id": "acc_citi_doublecash_01",
                    "date": "2026-08-07",
                    "amount": "89.50",
                    "description": "CHEVRON 009214 GAS",
                    "status": "posted",
                    "details": {"category": "transportation", "counterparty": {"name": "Chevron"}}
                },
                {
                    "id": "txn_citi_03",
                    "account_id": "acc_citi_doublecash_01",
                    "date": "2026-08-12",
                    "amount": "-54.20",
                    "description": "TARGET STORE REFUND/RETURN",
                    "status": "posted",
                    "details": {"category": "general_merchandise", "counterparty": {"name": "Target"}}
                },
                {
                    "id": "txn_citi_04",
                    "account_id": "acc_citi_doublecash_01",
                    "date": "2026-08-15",
                    "amount": "-1200.00",
                    "description": "AUTOPAY PAYMENT - THANK YOU",
                    "status": "posted",
                    "details": {"category": "transfer", "counterparty": {"name": "Citi Autopay"}}
                },
                {
                    "id": "txn_citi_05",
                    "account_id": "acc_citi_doublecash_01",
                    "date": "2026-08-20",
                    "amount": "320.00",
                    "description": "BEST BUY #441 ELECTRONICS",
                    "status": "posted",
                    "details": {"category": "shopping", "counterparty": {"name": "Best Buy"}}
                },
                {
                    "id": "txn_citi_06",
                    "account_id": "acc_citi_doublecash_01",
                    "date": "2026-08-24",
                    "amount": "18.99",
                    "description": "NETFLIX.COM MONTHLY SUB",
                    "status": "posted",
                    "details": {"category": "entertainment", "counterparty": {"name": "Netflix"}}
                },
            ],
            "acc_amex_gold_02": [
                {
                    "id": "txn_amex_01",
                    "account_id": "acc_amex_gold_02",
                    "date": "2026-08-02",
                    "amount": "210.40",
                    "description": "NOBU RESTAURANT DINING",
                    "status": "posted",
                    "details": {"category": "dining", "counterparty": {"name": "Nobu"}}
                },
                {
                    "id": "txn_amex_02",
                    "account_id": "acc_amex_gold_02",
                    "date": "2026-08-05",
                    "amount": "450.00",
                    "description": "DELTA AIR LINES TICKETS",
                    "status": "posted",
                    "details": {"category": "travel", "counterparty": {"name": "Delta Air Lines"}}
                },
                {
                    "id": "txn_amex_03",
                    "account_id": "acc_amex_gold_02",
                    "date": "2026-08-10",
                    "amount": "-150.00",
                    "description": "DELTA AIR LINES REFUND/CREDIT",
                    "status": "posted",
                    "details": {"category": "travel", "counterparty": {"name": "Delta Air Lines"}}
                },
                {
                    "id": "txn_amex_04",
                    "account_id": "acc_amex_gold_02",
                    "date": "2026-08-18",
                    "amount": "-2000.00",
                    "description": "AMERICAN EXPRESS EPAYMENT RECEIVED",
                    "status": "posted",
                    "details": {"category": "transfer", "counterparty": {"name": "American Express"}}
                },
                {
                    "id": "txn_amex_05",
                    "account_id": "acc_amex_gold_02",
                    "date": "2026-08-22",
                    "amount": "175.80",
                    "description": "TRADER JOE 404 GROCERY",
                    "status": "posted",
                    "details": {"category": "groceries", "counterparty": {"name": "Trader Joe"}}
                },
                {
                    "id": "txn_amex_06",
                    "account_id": "acc_amex_gold_02",
                    "date": "2026-08-26",
                    "amount": "250.00",
                    "description": "ANNUAL MEMBERSHIP FEE",
                    "status": "posted",
                    "details": {"category": "fees", "counterparty": {"name": "American Express"}}
                }
            ],
            "acc_discover_it_03": [
                {
                    "id": "txn_disc_01",
                    "account_id": "acc_discover_it_03",
                    "date": "2026-08-04",
                    "amount": "115.30",
                    "description": "AMAZON.COM*MD3012",
                    "status": "posted",
                    "details": {"category": "shopping", "counterparty": {"name": "Amazon"}}
                },
                {
                    "id": "txn_disc_02",
                    "account_id": "acc_discover_it_03",
                    "date": "2026-08-09",
                    "amount": "-35.50",
                    "description": "AMAZON.COM*MD3012 RETURN REFUND",
                    "status": "posted",
                    "details": {"category": "shopping", "counterparty": {"name": "Amazon"}}
                },
                {
                    "id": "txn_disc_03",
                    "account_id": "acc_discover_it_03",
                    "date": "2026-08-16",
                    "amount": "-500.00",
                    "description": "DISCOVER E-PAYMENT THANK YOU",
                    "status": "posted",
                    "details": {"category": "transfer", "counterparty": {"name": "Discover"}}
                },
                {
                    "id": "txn_disc_04",
                    "account_id": "acc_discover_it_03",
                    "date": "2026-08-21",
                    "amount": "64.10",
                    "description": "SHELL OIL 57544321",
                    "status": "posted",
                    "details": {"category": "transportation", "counterparty": {"name": "Shell"}}
                },
                {
                    "id": "txn_disc_05",
                    "account_id": "acc_discover_it_03",
                    "date": "2026-08-25",
                    "amount": "45.00",
                    "description": "STARBUCKS COFFEE #2201",
                    "status": "posted",
                    "details": {"category": "dining", "counterparty": {"name": "Starbucks"}}
                }
            ],
            "acc_wf_active_04": [
                {
                    "id": "txn_wf_01",
                    "account_id": "acc_wf_active_04",
                    "date": "2026-08-06",
                    "amount": "190.25",
                    "description": "COSTCO WHOLESALE WAREHOUSE",
                    "status": "posted",
                    "details": {"category": "groceries", "counterparty": {"name": "Costco"}}
                },
                {
                    "id": "txn_wf_02",
                    "account_id": "acc_wf_active_04",
                    "date": "2026-08-11",
                    "amount": "78.40",
                    "description": "UBER EATS RESTAURANT ORDER",
                    "status": "posted",
                    "details": {"category": "dining", "counterparty": {"name": "Uber Eats"}}
                },
                {
                    "id": "txn_wf_03",
                    "account_id": "acc_wf_active_04",
                    "date": "2026-08-17",
                    "amount": "-750.00",
                    "description": "WELLS FARGO ONLINE PYMT REF #9910",
                    "status": "posted",
                    "details": {"category": "transfer", "counterparty": {"name": "Wells Fargo"}}
                },
                {
                    "id": "txn_wf_04",
                    "account_id": "acc_wf_active_04",
                    "date": "2026-08-23",
                    "amount": "129.99",
                    "description": "HOME DEPOT STORE #0611",
                    "status": "posted",
                    "details": {"category": "home_improvement", "counterparty": {"name": "Home Depot"}}
                }
            ]
        }
        return all_mock_txs.get(account_id, [])
