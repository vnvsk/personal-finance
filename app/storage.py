"""SQLite persistence layer for accounts, transactions, statement audits, deduplication, and family ownership."""

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.models import Account, CardInstitution, Transaction, TransactionType

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "finance.db"


class Storage:
    def __init__(self, db_path: Optional[Path] = None):
        self.db_path = db_path or DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _get_conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self):
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS accounts (
                    account_id TEXT PRIMARY KEY,
                    institution TEXT NOT NULL,
                    institution_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    last_four TEXT NOT NULL,
                    subtype TEXT NOT NULL,
                    currency TEXT NOT NULL,
                    balance_current REAL,
                    balance_available REAL,
                    balance_limit REAL,
                    enrollment_id TEXT
                )
            """)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS transactions (
                    id TEXT PRIMARY KEY,
                    account_id TEXT NOT NULL,
                    statement_id TEXT,
                    institution TEXT NOT NULL,
                    date TEXT NOT NULL,
                    amount REAL NOT NULL,
                    raw_amount REAL NOT NULL,
                    description TEXT NOT NULL,
                    merchant_name TEXT NOT NULL,
                    category TEXT NOT NULL,
                    tx_type TEXT NOT NULL,
                    owner TEXT DEFAULT 'Joint (Both)',
                    member_name TEXT,
                    status TEXT NOT NULL,
                    details TEXT,
                    FOREIGN KEY(account_id) REFERENCES accounts(account_id)
                )
            """)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS processed_files (
                    file_hash TEXT PRIMARY KEY,
                    filename TEXT NOT NULL,
                    institution TEXT NOT NULL,
                    transaction_count INTEGER NOT NULL,
                    first_date TEXT,
                    last_date TEXT,
                    processed_at TEXT NOT NULL
                )
            """)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS statement_audits (
                    statement_id TEXT PRIMARY KEY,
                    filename TEXT NOT NULL,
                    institution TEXT NOT NULL,
                    account_id TEXT NOT NULL,
                    account_number TEXT NOT NULL,
                    owner TEXT NOT NULL,
                    period TEXT NOT NULL,
                    tx_count INTEGER NOT NULL,
                    total_credits REAL NOT NULL,
                    total_debits REAL NOT NULL,
                    net_amount REAL NOT NULL,
                    stmt_beginning_balance REAL,
                    stmt_ending_balance REAL,
                    balance_diff REAL,
                    is_balanced INTEGER NOT NULL,
                    audit_status TEXT NOT NULL,
                    checksum TEXT NOT NULL,
                    processed_at TEXT NOT NULL
                )
            """)

            # Schema Migration Check for older DBs
            cursor.execute("PRAGMA table_info(transactions)")
            cols = [row["name"] for row in cursor.fetchall()]
            if "owner" not in cols:
                cursor.execute("ALTER TABLE transactions ADD COLUMN owner TEXT DEFAULT 'Joint (Both)'")
            if "member_name" not in cols:
                cursor.execute("ALTER TABLE transactions ADD COLUMN member_name TEXT")
            if "statement_id" not in cols:
                cursor.execute("ALTER TABLE transactions ADD COLUMN statement_id TEXT")

            cursor.execute("CREATE INDEX IF NOT EXISTS idx_tx_date ON transactions(date);")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_tx_institution ON transactions(institution);")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_tx_type ON transactions(tx_type);")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_tx_merchant ON transactions(merchant_name);")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_tx_owner ON transactions(owner);")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_tx_statement ON transactions(statement_id);")
            conn.commit()

    def wipe_all_data(self):
        """Cleans out all transactions, accounts, processed files, and audits for a fresh reload."""
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM transactions")
            cursor.execute("DELETE FROM accounts")
            cursor.execute("DELETE FROM processed_files")
            cursor.execute("DELETE FROM statement_audits")
            conn.commit()

    def save_accounts(self, accounts: List[Account]):
        with self._get_conn() as conn:
            cursor = conn.cursor()
            for acc in accounts:
                cursor.execute("""
                    INSERT INTO accounts (
                        account_id, institution, institution_id, name, last_four,
                        subtype, currency, balance_current, balance_available,
                        balance_limit, enrollment_id
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(account_id) DO UPDATE SET
                        institution=excluded.institution,
                        name=excluded.name,
                        last_four=excluded.last_four,
                        balance_current=excluded.balance_current,
                        balance_available=excluded.balance_available,
                        balance_limit=excluded.balance_limit,
                        enrollment_id=excluded.enrollment_id
                """, (
                    acc.account_id,
                    acc.institution.value,
                    acc.institution_id,
                    acc.name,
                    acc.last_four,
                    acc.subtype,
                    acc.currency,
                    acc.balance_current,
                    acc.balance_available,
                    acc.balance_limit,
                    acc.enrollment_id
                ))
            conn.commit()

    def get_accounts(self) -> List[Account]:
        with self._get_conn() as conn:
            cursor = conn.cursor()
            rows = cursor.execute("SELECT * FROM accounts").fetchall()
            accounts = []
            for r in rows:
                accounts.append(Account(
                    account_id=r["account_id"],
                    institution=CardInstitution.from_string(r["institution"]),
                    institution_id=r["institution_id"],
                    name=r["name"],
                    last_four=r["last_four"],
                    subtype=r["subtype"],
                    currency=r["currency"],
                    balance_current=r["balance_current"],
                    balance_available=r["balance_available"],
                    balance_limit=r["balance_limit"],
                    enrollment_id=r["enrollment_id"]
                ))
            return accounts

    def save_transactions(self, transactions: List[Transaction]) -> Tuple[int, int, int]:
        """Saves transactions with strict deduplication and ownership attribution.
        
        Returns:
            Tuple of (inserted_count, duplicates_skipped_count, updated_count)
        """
        inserted = 0
        duplicates_skipped = 0
        updated = 0

        with self._get_conn() as conn:
            cursor = conn.cursor()
            for tx in transactions:
                details_json = json.dumps(tx.details) if tx.details else "{}"
                stmt_id = tx.details.get("statement_id") if tx.details else None

                cursor.execute(
                    "SELECT amount, raw_amount, description, category, tx_type, owner FROM transactions WHERE id = ?",
                    (tx.id,)
                )
                existing = cursor.fetchone()

                if existing is not None:
                    # Check if exact duplicate
                    if (
                        abs(existing["amount"] - tx.amount) < 0.001 and
                        existing["description"] == tx.description and
                        existing["category"] == tx.category and
                        existing["tx_type"] == tx.tx_type.value and
                        existing["owner"] == tx.owner
                    ):
                        duplicates_skipped += 1
                    else:
                        cursor.execute("""
                            UPDATE transactions SET
                                account_id=?, statement_id=?, institution=?, date=?, amount=?, raw_amount=?,
                                description=?, merchant_name=?, category=?, tx_type=?,
                                owner=?, member_name=?, status=?, details=?
                            WHERE id=?
                        """, (
                            tx.account_id,
                            stmt_id,
                            tx.institution.value,
                            tx.date,
                            tx.amount,
                            tx.raw_amount,
                            tx.description,
                            tx.merchant_name,
                            tx.category,
                            tx.tx_type.value,
                            tx.owner,
                            tx.member_name,
                            tx.status,
                            details_json,
                            tx.id
                        ))
                        updated += 1
                else:
                    cursor.execute("""
                        INSERT INTO transactions (
                            id, account_id, statement_id, institution, date, amount, raw_amount,
                            description, merchant_name, category, tx_type,
                            owner, member_name, status, details
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """, (
                        tx.id,
                        tx.account_id,
                        stmt_id,
                        tx.institution.value,
                        tx.date,
                        tx.amount,
                        tx.raw_amount,
                        tx.description,
                        tx.merchant_name,
                        tx.category,
                        tx.tx_type.value,
                        tx.owner,
                        tx.member_name,
                        tx.status,
                        details_json
                    ))
                    inserted += 1
            conn.commit()

        return inserted, duplicates_skipped, updated

    def get_transactions(
        self,
        account_id: Optional[str] = None,
        institution: Optional[Any] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        category: Optional[str] = None,
        merchant: Optional[str] = None,
        tx_type: Optional[Any] = None,
        owner: Optional[str] = None,
        statement_id: Optional[str] = None
    ) -> List[Transaction]:
        query = "SELECT * FROM transactions WHERE 1=1"
        params = []

        if account_id:
            query += " AND account_id = ?"
            params.append(account_id)
        if institution:
            inst_val = institution.value if hasattr(institution, "value") else str(institution)
            if inst_val:
                query += " AND institution LIKE ?"
                params.append(f"%{inst_val}%")
        if start_date:
            query += " AND date >= ?"
            params.append(start_date)
        if end_date:
            query += " AND date <= ?"
            params.append(end_date)
        if category:
            query += " AND category LIKE ?"
            params.append(f"%{category}%")
        if merchant:
            query += " AND (merchant_name LIKE ? OR description LIKE ?)"
            params.extend([f"%{merchant}%", f"%{merchant}%"])
        if tx_type:
            type_val = tx_type.value if hasattr(tx_type, "value") else str(tx_type)
            if type_val:
                query += " AND tx_type = ?"
                params.append(type_val)
        if owner:
            query += " AND owner = ?"
            params.append(owner)
        if statement_id:
            query += " AND statement_id = ?"
            params.append(statement_id)

        query += " ORDER BY date DESC"

        with self._get_conn() as conn:
            cursor = conn.cursor()
            rows = cursor.execute(query, params).fetchall()
            transactions = []
            for r in rows:
                details = json.loads(r["details"]) if r["details"] else {}
                transactions.append(Transaction(
                    id=r["id"],
                    account_id=r["account_id"],
                    institution=CardInstitution.from_string(r["institution"]),
                    date=r["date"],
                    amount=r["amount"],
                    raw_amount=r["raw_amount"],
                    description=r["description"],
                    merchant_name=r["merchant_name"],
                    category=r["category"],
                    tx_type=TransactionType(r["tx_type"]),
                    owner=r["owner"] or "Joint (Both)",
                    member_name=r["member_name"],
                    status=r["status"],
                    details=details
                ))
            return transactions

    def record_processed_file(
        self,
        file_hash: str,
        filename: str,
        institution: str,
        transaction_count: int,
        first_date: Optional[str] = None,
        last_date: Optional[str] = None
    ):
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO processed_files (
                    file_hash, filename, institution, transaction_count,
                    first_date, last_date, processed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(file_hash) DO UPDATE SET
                    filename=excluded.filename,
                    institution=excluded.institution,
                    transaction_count=excluded.transaction_count,
                    first_date=excluded.first_date,
                    last_date=excluded.last_date,
                    processed_at=excluded.processed_at
            """, (
                file_hash,
                filename,
                institution,
                transaction_count,
                first_date,
                last_date,
                datetime.now().isoformat()
            ))
            conn.commit()

    def get_all_processed_files(self) -> List[Dict[str, Any]]:
        """Returns all processed files records."""
        with self._get_conn() as conn:
            cursor = conn.cursor()
            rows = cursor.execute("SELECT * FROM processed_files ORDER BY processed_at DESC").fetchall()
            return [dict(r) for r in rows]

    def get_processed_file(self, file_hash: str) -> Optional[Dict[str, Any]]:
        with self._get_conn() as conn:
            cursor = conn.cursor()
            row = cursor.execute("SELECT * FROM processed_files WHERE file_hash = ?", (file_hash,)).fetchone()
            if row:
                return dict(row)
            return None

    def record_statement_audit(self, audit: Dict[str, Any]):
        """Records mathematical statement-level audit and checksum."""
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO statement_audits (
                    statement_id, filename, institution, account_id, account_number,
                    owner, period, tx_count, total_credits, total_debits, net_amount,
                    stmt_beginning_balance, stmt_ending_balance, balance_diff,
                    is_balanced, audit_status, checksum, processed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(statement_id) DO UPDATE SET
                    filename=excluded.filename,
                    tx_count=excluded.tx_count,
                    total_credits=excluded.total_credits,
                    total_debits=excluded.total_debits,
                    net_amount=excluded.net_amount,
                    stmt_beginning_balance=excluded.stmt_beginning_balance,
                    stmt_ending_balance=excluded.stmt_ending_balance,
                    balance_diff=excluded.balance_diff,
                    is_balanced=excluded.is_balanced,
                    audit_status=excluded.audit_status,
                    checksum=excluded.checksum,
                    processed_at=excluded.processed_at
            """, (
                audit["statement_id"],
                audit["filename"],
                audit["institution"],
                audit["account_id"],
                audit.get("account_number", ""),
                audit.get("owner", "Joint (Both)"),
                audit.get("period", ""),
                audit["tx_count"],
                audit["total_credits"],
                audit["total_debits"],
                audit["net_amount"],
                audit.get("stmt_beginning_balance"),
                audit.get("stmt_ending_balance"),
                audit.get("balance_diff", 0.0),
                1 if audit.get("is_balanced", True) else 0,
                audit.get("audit_status", "✅ Verified"),
                audit.get("checksum", ""),
                datetime.now().isoformat()
            ))
            conn.commit()

    def get_statement_audits(self) -> List[Dict[str, Any]]:
        """Returns all statement audit records."""
        with self._get_conn() as conn:
            cursor = conn.cursor()
            rows = cursor.execute("SELECT * FROM statement_audits ORDER BY period DESC, statement_id ASC").fetchall()
            return [dict(r) for r in rows]

    def purge_sample_transactions(self):
        """Purges any temporary sample transactions."""
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM transactions WHERE id LIKE '%test%' OR id LIKE '%sample%' OR details LIKE '%sample%'")
            cursor.execute("DELETE FROM processed_files WHERE filename LIKE '%sample%'")
            cursor.execute("DELETE FROM statement_audits WHERE statement_id LIKE '%sample%'")
            conn.commit()
