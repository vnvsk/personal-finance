"""Data models for personal finance management, credit cards, bank accounts, and payment reconciliation."""

from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class CardInstitution(str, Enum):
    CITI = "Citi Card"
    AMEX = "American Express"
    DISCOVER = "Discover"
    WELLS_FARGO = "Wells Fargo Credit"
    WELLS_FARGO_CREDIT = "Wells Fargo Credit"
    WELLS_FARGO_BANK = "Wells Fargo Bank"
    BANK_OF_AMERICA = "Bank of America"
    DCU = "DCU"
    CHASE = "Chase Bank"
    OTHER = "Other"

    @classmethod
    def from_string(cls, name: str) -> "CardInstitution":
        n = (name or "").lower()
        if "bofa" in n or "bank of america" in n:
            return cls.BANK_OF_AMERICA
        if "dcu" in n or "digital federal" in n:
            return cls.DCU
        if "chase" in n:
            return cls.CHASE
        if "citi" in n:
            return cls.CITI
        if "amex" in n or "american express" in n:
            return cls.AMEX
        if "discover" in n:
            return cls.DISCOVER
        if "wells" in n or "wf" in n:
            if "credit" in n or "card" in n:
                return cls.WELLS_FARGO_CREDIT
            if "checking" in n or "saving" in n or "bank" in n:
                return cls.WELLS_FARGO_BANK
            return cls.WELLS_FARGO_CREDIT
        return cls.OTHER


FinancialInstitution = CardInstitution


class AccountType(str, Enum):
    CREDIT_CARD = "credit_card"
    CHECKING = "checking"
    SAVINGS = "savings"
    OTHER = "other"


class TransactionType(str, Enum):
    MERCHANT_SPEND = "merchant_spend"              # Purchases / Debit at merchant
    RETURN = "return"                               # Refund / Return credit from merchant
    CARD_PAYMENT = "card_payment"                   # Payoff received on credit card
    BANK_CARD_PAYOFF = "bank_card_payoff"           # Debit from bank account paying off a credit card
    DIRECT_TRANSFER_SPEND = "direct_transfer_spend" # Spends done via direct bank transfers (Zelle, ACH, Wire, Bill Pay)
    INCOME_DEPOSIT = "income_deposit"               # Incoming payroll, deposits, ACH credits
    INTERNAL_TRANSFER = "internal_transfer"         # Transfer between own checking & savings accounts
    FEE_INTEREST = "fee_interest"                   # Card fee, APR interest, bank fee, or earned interest


class ReconciliationStatus(str, Enum):
    MATCHED = "matched"
    UNMATCHED_CARD = "unmatched_card"
    UNMATCHED_BANK = "unmatched_bank"


class Account(BaseModel):
    account_id: str
    institution: CardInstitution
    institution_id: str
    name: str
    last_four: str
    subtype: str = "credit_card"  # credit_card | checking | savings
    currency: str = "USD"
    balance_current: Optional[float] = None
    balance_available: Optional[float] = None
    balance_limit: Optional[float] = None
    enrollment_id: Optional[str] = None


class Transaction(BaseModel):
    id: str
    account_id: str
    institution: CardInstitution
    date: str  # YYYY-MM-DD
    amount: float  # Absolute numeric amount for display / aggregation
    raw_amount: float  # Original amount from statement
    description: str
    merchant_name: str
    category: str
    tx_type: TransactionType
    owner: str = "Joint (Both)"  # Person 1 (Naga) | Person 2 (Swathi) | Joint (Both)
    member_name: Optional[str] = None
    status: str = "posted"  # posted | pending
    details: Dict[str, Any] = Field(default_factory=dict)


class MerchantSpendSummary(BaseModel):
    merchant_name: str
    category: str
    total_spend: float
    transaction_count: int


class CategorySpendSummary(BaseModel):
    category: str
    total_spend: float
    transaction_count: int
    percentage_of_spend: float = 0.0


class ReturnSummary(BaseModel):
    date: str
    merchant_name: str
    institution: CardInstitution
    amount: float
    description: str


class CardPaymentSummary(BaseModel):
    date: str
    institution: CardInstitution
    amount: float
    description: str


class BankDirectSpendSummary(BaseModel):
    date: str
    institution: CardInstitution
    account_name: str
    recipient: str
    category: str
    amount: float
    transfer_type: str  # Zelle | ACH Debit | Wire | Bill Pay | Check
    description: str


class ReconciliationRecord(BaseModel):
    card_tx_id: Optional[str] = None
    card_institution: Optional[str] = None
    card_date: Optional[str] = None
    card_amount: Optional[float] = None
    card_description: Optional[str] = None
    
    bank_tx_id: Optional[str] = None
    bank_institution: Optional[str] = None
    bank_date: Optional[str] = None
    bank_amount: Optional[float] = None
    bank_description: Optional[str] = None
    
    amount_difference: float = 0.0
    date_difference_days: Optional[int] = None
    reconciliation_status: ReconciliationStatus = ReconciliationStatus.MATCHED
    match_confidence: float = 1.0


class ReconciliationSummary(BaseModel):
    period: str
    total_card_payments: int
    total_bank_payoffs: int
    matched_count: int
    unmatched_card_count: int
    unmatched_bank_count: int
    total_matched_amount: float
    total_unmatched_card_amount: float
    total_unmatched_bank_amount: float
    records: List[ReconciliationRecord] = Field(default_factory=list)


class TallySummary(BaseModel):
    period: str
    total_transactions: int
    gross_merchant_spend: float
    total_returns: float
    net_merchant_spend: float
    total_card_payments: float
    total_fees_interest: float
    total_bank_direct_spends: float = 0.0
    total_bank_deposits: float = 0.0
    merchant_breakdown: List[MerchantSpendSummary] = Field(default_factory=list)
    category_breakdown: List[CategorySpendSummary] = Field(default_factory=list)
    returns: List[ReturnSummary] = Field(default_factory=list)
    card_payments: List[CardPaymentSummary] = Field(default_factory=list)
    bank_direct_spends: List[BankDirectSpendSummary] = Field(default_factory=list)
    institution_breakdown: Dict[str, Dict[str, float]] = Field(default_factory=dict)
    person_breakdown: Dict[str, Dict[str, float]] = Field(default_factory=dict)
