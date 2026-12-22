import sqlite3
from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import recurrence
import savings
import payments


WEB_DATABASE_PATH = Path(__file__).with_name("balance_manager_v2.db")
WEB_SCHEMA_VERSION = 10
JAPAN_TIME = timezone(timedelta(hours=9))


def ledger_today():
    return datetime.now(JAPAN_TIME).date().isoformat()


def _web_schema_version(connection):
    return connection.execute("PRAGMA user_version").fetchone()[0]


def _create_web_transactions(connection, table="transactions"):
    connection.execute(f"""
        CREATE TABLE {table} (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            type TEXT NOT NULL CHECK (type IN ('income', 'expense', 'for_others', 'transfer', 'adjustment')),
            amount INTEGER NOT NULL CHECK (typeof(amount) = 'integer' AND (amount >= 0 OR type='adjustment')),
            adjustment_before INTEGER,
            description TEXT NOT NULL,
            date TEXT NOT NULL,
            account_id INTEGER REFERENCES accounts(id) ON DELETE RESTRICT,
            destination_account_id INTEGER REFERENCES accounts(id) ON DELETE RESTRICT,
            deleted_at TEXT,
            CHECK ((type='adjustment') = (adjustment_before IS NOT NULL)),
            CHECK (type!='adjustment' OR (amount!=0 AND length(trim(description))>0 AND deleted_at IS NULL)),
            CHECK ((type = 'transfer') = (destination_account_id IS NOT NULL)),
            CHECK (type != 'transfer' OR (amount > 0 AND account_id != destination_account_id)),
            CHECK ((type = 'for_others') = (account_id IS NULL))
        )
        """)


def _upgrade_web_database(connection, version):
    if version in (2, 3):
        _upgrade_record_only_accounts(connection, version)
    if version < 5:
        _add_ledger_foundation(connection, inferred=True)
    if version == 6:
        connection.execute("ALTER TABLE upcoming_items RENAME TO upcoming_v6")
    if version < 7:
        _add_upcoming_items(connection)
    if version == 6:
        columns = ("id, uuid, kind, due_date, expected_amount, description, account_id, "
                   "status, transaction_uuid, confirmed_at")
        connection.execute(f"INSERT INTO upcoming_items ({columns}) SELECT {columns} FROM upcoming_v6")
        connection.execute("DROP TABLE upcoming_v6")
    _enable_account_management(connection)


def _upgrade_record_only_accounts(connection, version):
    if version == 2:
        connection.execute("ALTER TABLE transactions ADD COLUMN deleted_at TEXT")

    _create_web_transactions(connection, "transactions_new")
    connection.execute("""
        INSERT INTO transactions_new (id, type, amount, description, date, account_id, deleted_at)
        SELECT transactions.id,
               CASE WHEN accounts.kind = 'record_only' THEN 'for_others' ELSE transactions.type END,
               transactions.amount, transactions.description, transactions.date,
               CASE WHEN accounts.kind = 'record_only' THEN NULL ELSE transactions.account_id END,
               transactions.deleted_at
        FROM transactions LEFT JOIN accounts ON transactions.account_id = accounts.id
        """)
    _replace_transactions(connection)
    connection.execute("DELETE FROM accounts WHERE kind = 'record_only'")


def _replace_transactions(connection):
    connection.execute("""
        UPDATE sqlite_sequence SET seq = MAX(seq, COALESCE(
            (SELECT seq FROM sqlite_sequence WHERE name = 'transactions'), 0
        )) WHERE name = 'transactions_new'
        """)
    connection.execute("""
        INSERT INTO sqlite_sequence (name, seq)
        SELECT 'transactions_new', seq FROM sqlite_sequence
        WHERE name = 'transactions'
          AND NOT EXISTS (SELECT 1 FROM sqlite_sequence WHERE name = 'transactions_new')
        """)
    connection.execute("DROP TABLE transactions")
    connection.execute("ALTER TABLE transactions_new RENAME TO transactions")


def _activity_date(value):
    try:
        return date.fromisoformat(value[:10].replace("/", "-")).isoformat()
    except ValueError:
        return None


def _active_account_net(connection, account_id):
    rows = connection.execute(
        "SELECT type, amount FROM transactions WHERE account_id = ? AND deleted_at IS NULL",
        (account_id,),
    )
    net = sum(transaction_balance_change(kind, amount) for kind, amount in rows)
    if _web_schema_version(connection) == WEB_SCHEMA_VERSION:
        incoming = connection.execute(
            "SELECT amount FROM transactions WHERE destination_account_id=? AND deleted_at IS NULL",
            (account_id,),
        )
        net += sum(amount for amount, in incoming)
    return net


def _add_ledger_foundation(connection, *, inferred):
    connection.execute("ALTER TABLE accounts ADD COLUMN uuid TEXT NOT NULL DEFAULT ''")
    connection.execute("ALTER TABLE accounts ADD COLUMN opening_balance INTEGER NOT NULL DEFAULT 0 CHECK (typeof(opening_balance) = 'integer')")
    connection.execute("ALTER TABLE accounts ADD COLUMN opening_date TEXT NOT NULL DEFAULT ''")
    connection.execute("ALTER TABLE accounts ADD COLUMN opening_inferred INTEGER NOT NULL DEFAULT 0 CHECK (opening_inferred IN (0, 1))")
    connection.execute("ALTER TABLE transactions ADD COLUMN uuid TEXT NOT NULL DEFAULT ''")
    connection.execute("""
        CREATE TABLE purged_transactions (
            uuid TEXT PRIMARY KEY NOT NULL,
            deleted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """)
    today = ledger_today()
    for account_id, balance in connection.execute("SELECT id, balance FROM accounts").fetchall():
        dates = connection.execute("SELECT date FROM transactions WHERE account_id = ?", (account_id,))
        opening_date = min((day for (value,) in dates if (day := _activity_date(value))), default=today)
        opening_balance = balance - _active_account_net(connection, account_id)
        if not -(2**63) <= opening_balance < 2**63:
            raise ValueError("An inferred opening balance is outside SQLite's integer range.")
        connection.execute(
            """UPDATE accounts SET uuid = ?, opening_balance = ?, opening_date = ?,
               opening_inferred = ? WHERE id = ?""",
            (str(uuid4()), opening_balance, opening_date, inferred, account_id),
        )
    transaction_ids = connection.execute("SELECT id FROM transactions").fetchall()
    connection.executemany(
        "UPDATE transactions SET uuid = ? WHERE id = ?",
        ((str(uuid4()), transaction_id) for (transaction_id,) in transaction_ids),
    )
    _uuid_constraints(connection, "accounts")
    _transaction_constraints(connection)
    connection.execute("""
        CREATE TRIGGER accounts_require_opening_date BEFORE INSERT ON accounts
        WHEN NEW.opening_date = ''
        BEGIN SELECT RAISE(ABORT, 'An opening date is required'); END
        """)


def _uuid_constraints(connection, table):
    connection.execute(f"CREATE UNIQUE INDEX {table}_uuid ON {table} (uuid)")
    connection.execute(f"""
        CREATE TRIGGER {table}_require_uuid BEFORE INSERT ON {table}
        WHEN length(NEW.uuid) != 36
        BEGIN SELECT RAISE(ABORT, 'A record UUID is required'); END
        """)
    connection.execute(f"""
        CREATE TRIGGER {table}_immutable_uuid BEFORE UPDATE OF uuid ON {table}
        WHEN OLD.uuid != NEW.uuid
        BEGIN SELECT RAISE(ABORT, 'A record UUID cannot change'); END
        """)


def _transaction_constraints(connection):
    _uuid_constraints(connection, "transactions")
    connection.execute("CREATE INDEX transactions_by_account ON transactions (account_id, deleted_at)")
    connection.execute("""
        CREATE TRIGGER transactions_keep_purged_uuid_deleted BEFORE INSERT ON transactions
        WHEN EXISTS (SELECT 1 FROM purged_transactions WHERE uuid = NEW.uuid)
        BEGIN SELECT RAISE(ABORT, 'This transaction was permanently deleted'); END
        """)


def _enable_account_management(connection):
    # SQLite requires a rebuild to extend the transaction type CHECK.
    columns = {row[1] for row in connection.execute("PRAGMA table_info(transactions)")}
    if "adjustment_before" not in columns:
        _create_web_transactions(connection, "transactions_new")
        connection.execute("ALTER TABLE transactions_new ADD COLUMN uuid TEXT NOT NULL DEFAULT ''")
        names = "id, type, amount, description, date, account_id, deleted_at, uuid"
        if "destination_account_id" in columns:
            names += ", destination_account_id"
        connection.execute(f"INSERT INTO transactions_new ({names}) SELECT {names} FROM transactions")
        _replace_transactions(connection)
        _transaction_constraints(connection)
    connection.execute("""CREATE INDEX IF NOT EXISTS transactions_by_destination
                          ON transactions (destination_account_id, deleted_at)""")
    if not any(row[1] == "is_cash" for row in connection.execute("PRAGMA table_info(accounts)")):
        connection.execute("ALTER TABLE accounts ADD COLUMN is_cash INTEGER NOT NULL DEFAULT 0 CHECK(is_cash IN (0,1))")
        connection.execute("CREATE UNIQUE INDEX single_cash ON accounts(is_cash) WHERE is_cash=1")
        connection.execute("UPDATE accounts SET is_cash=1 WHERE name='Cash' COLLATE NOCASE AND kind='personal'")
    if not any(row[1] == "category" for row in connection.execute("PRAGMA table_info(accounts)")):
        connection.execute("""ALTER TABLE accounts ADD COLUMN category TEXT NOT NULL DEFAULT 'other'
                              CHECK(category IN ('bank','wallet','savings','other'))""")
        connection.execute("ALTER TABLE accounts ADD COLUMN description TEXT NOT NULL DEFAULT ''")
        connection.execute("ALTER TABLE accounts ADD COLUMN active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1))")
        connection.execute("ALTER TABLE accounts ADD COLUMN needs_review INTEGER NOT NULL DEFAULT 0")
        connection.execute("UPDATE accounts SET needs_review=1 WHERE is_cash=0 AND kind='personal'")
        connection.execute("""CREATE TABLE account_status_events(
            id INTEGER PRIMARY KEY, uuid TEXT UNIQUE NOT NULL,
            account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE RESTRICT,
            date TEXT NOT NULL, active INTEGER NOT NULL CHECK(active IN (0,1)), balance INTEGER NOT NULL
        )""")
    _guard_accounts(connection)
    savings.install(connection)
    connection.execute(f"PRAGMA user_version = {WEB_SCHEMA_VERSION}")


def _guard_accounts(db):
    db.execute("""CREATE TRIGGER IF NOT EXISTS protect_cash BEFORE UPDATE ON accounts
        WHEN NEW.is_cash != OLD.is_cash OR (OLD.is_cash AND (NOT NEW.active OR NEW.category != OLD.category))
        BEGIN SELECT RAISE(ABORT,'Cash must remain active and keep its type'); END""")
    for action in ('INSERT', 'UPDATE', 'DELETE'):
        refs = []
        if action != 'INSERT':
            refs.append('OLD')
            db.execute(f"""CREATE TRIGGER IF NOT EXISTS permanent_adjustment_{action} BEFORE {action} ON transactions
                WHEN OLD.type='adjustment'
                BEGIN SELECT RAISE(ABORT,'Adjustments are permanent'); END""")
        if action != 'DELETE':
            refs.append('NEW')
        ids = ','.join(f'{ref}.account_id,{ref}.destination_account_id' for ref in refs)
        db.execute(f"""CREATE TRIGGER IF NOT EXISTS locked_transaction_{action} BEFORE {action} ON transactions
            WHEN EXISTS (SELECT 1 FROM accounts WHERE active=0 AND id IN ({ids}))
            BEGIN SELECT RAISE(ABORT,'Reactivate the linked account first'); END""")
    for table in ('upcoming_items', 'recurring_schedules'):
        for action in ('INSERT', 'UPDATE OF account_id'):
            db.execute(f"""CREATE TRIGGER IF NOT EXISTS active_{table}_{action.split()[0]} BEFORE {action} ON {table}
                WHEN EXISTS (SELECT 1 FROM accounts WHERE id=NEW.account_id AND active=0)
                BEGIN SELECT RAISE(ABORT,'Choose an active account'); END""")


def _add_upcoming_items(connection):
    recurrence.create_schema(connection)
    connection.execute("""
        CREATE TABLE upcoming_items (
            id INTEGER PRIMARY KEY,
            uuid TEXT NOT NULL UNIQUE,
            kind TEXT NOT NULL CHECK (kind IN ('income', 'expense')),
            due_date TEXT NOT NULL,
            expected_amount INTEGER CHECK (expected_amount IS NULL OR
                (typeof(expected_amount) = 'integer' AND expected_amount > 0)),
            description TEXT NOT NULL,
            account_id INTEGER REFERENCES accounts(id) ON DELETE SET NULL,
            status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'confirmed', 'cancelled', 'skipped')),
            transaction_uuid TEXT UNIQUE,
            confirmed_at TEXT,
            schedule_uuid TEXT REFERENCES recurring_schedules(uuid),
            occurrence_date TEXT,
            edited INTEGER NOT NULL DEFAULT 0,
            UNIQUE(schedule_uuid, occurrence_date),
            CHECK ((schedule_uuid IS NULL) = (occurrence_date IS NULL)),
            CHECK ((status = 'confirmed') = (transaction_uuid IS NOT NULL AND confirmed_at IS NOT NULL))
        )
        """)


def initialize_web_database(cash, database_path=WEB_DATABASE_PATH):
    if type(cash) is not int or not 0 <= cash <= 2**63 - 1:
        raise ValueError(
            "Starting cash must be a nonnegative whole-yen amount within SQLite's integer range."
        )

    with closing(sqlite3.connect(database_path)) as connection, connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("BEGIN IMMEDIATE")
        version = _web_schema_version(connection)
        if version in range(2, WEB_SCHEMA_VERSION):
            _upgrade_web_database(connection, version)
            return False
        if version == WEB_SCHEMA_VERSION:
            return False
        existing_schema = connection.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
        if version != 0 or existing_schema:
            raise ValueError("Choose a new file for the web database.")

        connection.execute("""
            CREATE TABLE accounts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL COLLATE NOCASE UNIQUE,
                balance INTEGER NOT NULL CHECK (typeof(balance) = 'integer'),
                kind TEXT NOT NULL DEFAULT 'personal'
                    CHECK (kind IN ('personal', 'record_only')),
                CHECK (kind = 'personal' OR balance = 0)
            )
            """)
        _create_web_transactions(connection)
        connection.execute("INSERT INTO accounts (name, balance) VALUES ('Cash', ?)", (cash,))
        _add_ledger_foundation(connection, inferred=False)
        _add_upcoming_items(connection)
        _enable_account_management(connection)
    return True


def connect_web_database(database_path=WEB_DATABASE_PATH):
    """Open an initialized web database without creating a database file."""
    uri = Path(database_path).resolve().as_uri() + "?mode=rw"
    connection = sqlite3.connect(uri, uri=True)
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        version = _web_schema_version(connection)
        if version in range(2, WEB_SCHEMA_VERSION):
            with _transaction_edit(connection):
                version = _web_schema_version(connection)
                if version in range(2, WEB_SCHEMA_VERSION):
                    _upgrade_web_database(connection, version)
            version = _web_schema_version(connection)
        if version != WEB_SCHEMA_VERSION:
            raise ValueError("Initialize the web database before opening it.")
    except Exception:
        connection.close()
        raise
    return connection


def create_account_table(connection):
    connection.execute("""
        CREATE TABLE IF NOT EXISTS accounts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            balance INTEGER NOT NULL
        )
        """)


def create_transaction_table(connection):
    connection.execute("""
        CREATE TABLE IF NOT EXISTS transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            type TEXT NOT NULL,
            amount INTEGER NOT NULL,
            description TEXT NOT NULL,
            date TEXT NOT NULL,
            account_id INTEGER REFERENCES accounts(id) ON DELETE SET NULL
        )
        """)

    columns = {
        column[1]
        for column in connection.execute("PRAGMA table_info(transactions)").fetchall()
    }
    if "account_id" not in columns:
        connection.execute("""
            ALTER TABLE transactions
            ADD COLUMN account_id INTEGER
                REFERENCES accounts(id) ON DELETE SET NULL
            """)


def connect_database(database_path="balance_manager.db"):
    connection = sqlite3.connect(database_path)
    connection.execute("PRAGMA foreign_keys = ON")
    create_account_table(connection)
    create_transaction_table(connection)
    connection.commit()
    return connection


def transaction_balance_change(transaction_type, amount):
    if transaction_type == "for_others":
        return 0
    if transaction_type in ("expense", "transfer"):
        return -amount
    return amount


@contextmanager
def _transaction_edit(connection):
    # Acquire the write lock before reading the old balance effect.
    if not connection.in_transaction:
        connection.execute("BEGIN IMMEDIATE")
    with connection:
        yield


class InsufficientFunds(sqlite3.IntegrityError):
    pass


def _refresh_transfer_balances(connection, *ids):
    # Read the final ledger state once per distinct account, even on a swap.
    balances = []
    for account_id in dict.fromkeys(ids):
        row = connection.execute(
            "SELECT name, balance, opening_balance FROM accounts WHERE id=? AND kind='personal'",
            (account_id,),
        ).fetchone()
        if not row:
            raise sqlite3.IntegrityError("Choose an existing personal account.")
        name, current, opening = row
        final = opening + _active_account_net(connection, account_id)
        if final < 0 and final < current:
            raise InsufficientFunds(f"Insufficient funds in {name}.")
        if not -(2**63) <= final < 2**63:
            raise sqlite3.IntegrityError("Balance outside supported range.")
        balances.append((final, account_id))
    connection.executemany("UPDATE accounts SET balance=? WHERE id=?", balances)


def _destination(connection, transaction_id):
    return connection.execute(
        "SELECT destination_account_id FROM transactions WHERE id=?", (transaction_id,),
    ).fetchone()[0]


def insert_transaction(
    connection,
    transaction_type,
    amount,
    description,
    date,
    account_id=None,
    destination_account_id=None, *, funding=None,
):
    if _web_schema_version(connection) == WEB_SCHEMA_VERSION:
        return payments.write(connection, transaction_type, amount, description, date, account_id,
                              destination_account_id, ledger_today(), funding or {})
    with connection:
        return _insert_transaction(connection, transaction_type, amount, description, date, account_id,
                                   destination_account_id)


def _insert_transaction(connection, transaction_type, amount, description, date, account_id, destination_account_id=None, *, refresh=True):
    columns = "type, amount, description, date, account_id"
    values = (transaction_type, amount, description, date, account_id)
    if _web_schema_version(connection) == WEB_SCHEMA_VERSION:
        columns += ", uuid, destination_account_id"
        values += (str(uuid4()), destination_account_id)
    placeholders = ", ".join("?" for _ in values)
    cursor = connection.execute(
        f"INSERT INTO transactions ({columns}) VALUES ({placeholders})", values,
    )
    if not refresh:
        return cursor.lastrowid
    if transaction_type == "transfer":
        _refresh_transfer_balances(connection, account_id, destination_account_id)
    elif account_id is not None:
        change = transaction_balance_change(transaction_type, amount)
        if not adjust_account_balance(connection, account_id, change):
            raise sqlite3.IntegrityError("The selected account does not exist.")
    return cursor.lastrowid


def get_upcoming_items(connection, today=None):
    cursor = connection.execute("""
        SELECT schedule_uuid, occurrence_date, upcoming_items.uuid, upcoming_items.kind, due_date, expected_amount,
               upcoming_items.description, upcoming_items.account_id, planned.name AS account_name,
               upcoming_items.status, transaction_uuid, transactions.amount + coalesce((SELECT t.amount FROM payment_groups p
                   JOIN transactions t ON t.id=p.extra_id WHERE p.primary_id=transactions.id AND p.mode='split'),0) AS actual_amount,
               transactions.date AS actual_date, actual.name AS actual_account_name,
               CASE WHEN purged_transactions.uuid IS NOT NULL THEN 'deleted'
                    WHEN transactions.deleted_at IS NOT NULL THEN 'trash'
                    WHEN transactions.id IS NOT NULL THEN 'active' END AS transaction_status
        FROM upcoming_items
        LEFT JOIN accounts AS planned ON planned.id = upcoming_items.account_id
        LEFT JOIN transactions ON transactions.uuid = upcoming_items.transaction_uuid
        LEFT JOIN accounts AS actual ON actual.id = transactions.account_id
        LEFT JOIN purged_transactions ON purged_transactions.uuid = upcoming_items.transaction_uuid
        WHERE upcoming_items.status IN ('pending', 'confirmed')
          AND (schedule_uuid IS NULL OR upcoming_items.status = 'confirmed'
               OR :today IS NULL OR due_date <= date(:today, '+30 days'))
        ORDER BY due_date, upcoming_items.id
        """, {"today": today})
    columns = [column[0] for column in cursor.description]
    return [dict(zip(columns, row)) for row in cursor]


def save_upcoming_item(connection, values, item_uuid=None):
    with connection:
        if item_uuid is None:
            item_uuid = str(uuid4())
            connection.execute("""
                INSERT INTO upcoming_items (kind, due_date, expected_amount, description, account_id, uuid)
                VALUES (?, ?, ?, ?, ?, ?)
                """, (*values, item_uuid))
        else:
            cursor = connection.execute("""
                UPDATE upcoming_items SET edited = (schedule_uuid IS NOT NULL), kind = ?, due_date = ?, expected_amount = ?, description = ?, account_id = ?
                WHERE uuid = ? AND status = 'pending'
                """, (*values, item_uuid))
            if not cursor.rowcount:
                return None
    return item_uuid


def cancel_upcoming_item(connection, item_uuid):
    with connection:
        cursor = connection.execute(
            "UPDATE upcoming_items SET status = 'cancelled' WHERE schedule_uuid IS NULL AND uuid = ? AND status = 'pending'",
            (item_uuid,),
        )
    return bool(cursor.rowcount)


def upcoming_confirmation(connection, item_uuid):
    return connection.execute(
        "SELECT status, transaction_uuid, kind, description FROM upcoming_items WHERE uuid = ?",
        (item_uuid,),
    ).fetchone()


def confirm_upcoming_item(connection, item_uuid, amount, actual_date, account_id, *, funding=None):
    with _transaction_edit(connection):
        item = upcoming_confirmation(connection, item_uuid)
        if item is None or item[0] not in ('pending', 'confirmed'):
            return None
        status, transaction_uuid, kind, description = item
        if status == 'confirmed':
            return transaction_uuid

        # The upcoming UUID itself is the retry key. Never reuse an unrelated payment.
        options = dict(funding or {})
        options.pop("request", None)
        transaction_id = payments.write_locked(
            connection, kind, amount, description, actual_date, account_id, None, ledger_today(), options
        )
        transaction_uuid = connection.execute(
            "SELECT uuid FROM transactions WHERE id = ?", (transaction_id,),
        ).fetchone()[0]
        connection.execute("""
            UPDATE upcoming_items SET status = 'confirmed', transaction_uuid = ?, confirmed_at = CURRENT_TIMESTAMP
            WHERE uuid = ?
            """, (transaction_uuid, item_uuid))
        return transaction_uuid


TRANSACTION_SELECT = """
    SELECT transactions.id, transactions.type, transactions.amount,
           transactions.description, transactions.date, transactions.account_id,
           accounts.name{uuid_column}
    FROM transactions
    LEFT JOIN accounts ON transactions.account_id = accounts.id
"""


def _transaction_filter(connection, deleted):
    if _web_schema_version(connection) != WEB_SCHEMA_VERSION:
        return "0" if deleted else "1"
    return "transactions.deleted_at IS NOT NULL" if deleted else "transactions.deleted_at IS NULL"


def get_transactions(connection, limit=-1, *, deleted=False, include_uuid=False, movements=False, details=False):
    condition = "1" if deleted is None else _transaction_filter(connection, deleted)
    select = TRANSACTION_SELECT.format(uuid_column=", transactions.uuid" if include_uuid else "")
    if details:
        condition += " AND transactions.id NOT IN (SELECT extra_id FROM payment_groups)"
    if movements or details:
        extra = "" if not details else """, transactions.deleted_at IS NOT NULL,
            COALESCE(accounts.active,1)=0 OR COALESCE(destination.active,1)=0,
            transactions.adjustment_before"""
        select = TRANSACTION_SELECT.format(uuid_column=""", transactions.uuid""" + extra + """,
            destination.id, destination.name,
            CASE WHEN transactions.type='transfer' THEN
                CASE WHEN destination.is_cash THEN 'Withdraw' WHEN accounts.is_cash THEN 'Deposit'
                     ELSE 'Transfer' END END""")
        select += " LEFT JOIN accounts destination ON transactions.destination_account_id=destination.id"
    return connection.execute(
        f"""{select}
        WHERE {condition}
        ORDER BY transactions.id DESC LIMIT ?""",
        (limit,),
    ).fetchall()


def get_recent_transactions(connection, *, include_uuid=False):
    return get_transactions(connection, limit=10, include_uuid=include_uuid)


def get_web_accounts(connection, *, include_uuid=False):
    uuid_column = ", uuid" if include_uuid else ""
    return connection.execute(f"""
        SELECT id, name, balance, kind{uuid_column}
        FROM accounts
        WHERE kind = 'personal' AND active=1
        ORDER BY id
        """).fetchall()


def get_total_balance(connection):
    balances = connection.execute("""
        SELECT balance
        FROM accounts
        WHERE kind = 'personal' AND active=1
        """)
    return sum(balance for (balance,) in balances)


def account_details(db):
    rows = db.execute("""
        SELECT a.id, uuid, name, balance, description, category, is_cash, active, needs_review,
               (SELECT count(*) FROM upcoming_items WHERE account_id=a.id AND status='pending'),
               (SELECT count(*) FROM recurring_schedules WHERE account_id=a.id AND status!='ended')
        FROM accounts a WHERE kind='personal' ORDER BY a.id
    """)
    return [
        dict(id=str(key), uuid=uid, name=name, balance=str(balance), description=description,
             category='cash' if cash else category, kind='personal', active=bool(active),
             needs_review=bool(review), pending=pending, schedules=schedules)
        for key, uid, name, balance, description, category, cash, active, review, pending, schedules in rows
    ]


def set_account_active(db, account_id, active, expected_balance, expected_total, *, funding=None):
    with _transaction_edit(db):
        row = db.execute("SELECT active, balance, is_cash FROM accounts WHERE id=? AND kind='personal'",
                         (account_id,)).fetchone()
        if not row or row[2] or row[0] == active:
            raise ValueError("This account cannot change status.")
        if row[1] != expected_balance or get_total_balance(db) != expected_total:
            raise ValueError("Balances changed. Refresh Accounts and review the totals again.")
        if not active:
            savings.Plan(db).disconnect(db, account_id, ledger_today(), (funding or {}).get('token'))
        db.execute("UPDATE accounts SET active=? WHERE id=?", (active, account_id))
        db.execute("""INSERT INTO account_status_events(uuid, account_id, date, active, balance)
                      VALUES (?,?,?,?,?)""", (str(uuid4()), account_id, ledger_today(), active, row[1]))
        if not active:
            db.execute("UPDATE upcoming_items SET account_id=NULL WHERE status='pending' AND account_id=?",
                       (account_id,))
            db.execute("UPDATE recurring_schedules SET account_id=NULL WHERE account_id=?", (account_id,))


def record_adjustment(db, account_id, expected, actual, reason, *, funding=None):
    with _transaction_edit(db):
        row = db.execute("SELECT balance FROM accounts WHERE id=? AND active=1 AND kind='personal'",
                         (account_id,)).fetchone()
        if not row or row[0] != expected:
            raise ValueError("The account changed. Refresh Accounts before adjusting it.")
        plan = savings.Plan(db)
        delta = actual - expected
        if not reason.strip() or not delta or not -(2**63) <= delta < 2**63:
            raise ValueError("Enter a reason and a different balance within the supported range.")
        db.execute("""INSERT INTO transactions(uuid,type,amount,adjustment_before,description,date,account_id)
                      VALUES (?,'adjustment',?,?,?,?,?)""",
                   (str(uuid4()), delta, expected, reason.strip(), ledger_today(), account_id))
        adjust_account_balance(db, account_id, delta)
        if get_account_by_id(db, account_id)[2] != actual:
            raise ValueError("Account balance does not match the ledger.")
        payments.settle(db, plan, ledger_today(), "Adjustment", funding or {})


def get_period_report(connection, year=None, month=None):
    today = date.fromisoformat(ledger_today())
    if year is None:
        year = today.year
        month = month or today.month
    start = date(year, month or 1, 1)
    if start > today:
        raise ValueError("Choose a report period that has started.")

    if month is None or month == 12:
        stop = date(year + 1, 1, 1)
    else:
        stop = date(year, month + 1, 1)
    through = min(today, stop - timedelta(days=1))
    start_text = start.isoformat()
    through_text = through.isoformat()
    buckets = {
        number: dict(inflow=0, outflow=0, opened=0, adjustments=0, status_change=0)
        for number in range(start.month, through.month + 1)
    }
    # Replay dated entries so later corrections also update historical exclusions.
    rows = connection.execute("""
        SELECT 'opened', opening_balance, opening_date, opening_inferred, id, NULL, NULL
        FROM accounts WHERE kind='personal'
        UNION ALL
        SELECT type, amount, date, 0, account_id, destination_account_id, description
        FROM transactions WHERE deleted_at IS NULL AND account_id IS NOT NULL
    """)
    inferred = False
    undated_count = 0
    events = []
    spending = {}
    for kind, amount, raw_date, opening_inferred, source, destination, memo in rows:
        inferred |= bool(opening_inferred)
        day = _activity_date(raw_date)
        if day is None:
            undated_count += 1
        elif day <= through_text:
            if kind == "expense" and day >= start_text:
                label = memo.strip()
                spending[label] = spending.get(label, 0) + amount
            events.append((day, kind, amount, source, destination))
    # Stable sorting places status changes after same-day postings, in confirmation order.
    for day, active, account in connection.execute(
        "SELECT date, active, account_id FROM account_status_events WHERE date<=? ORDER BY id", (through_text,)
    ):
        events.append((day, "status", active, account, None))

    def balance_delta(values):
        return (values["inflow"] - values["outflow"] + values["opened"]
                + values["adjustments"] + values["status_change"])

    balances = {}
    inactive = set()
    opening_balance = 0
    for day, kind, amount, source, destination in sorted(events, key=lambda event: event[0]):
        values = dict.fromkeys(buckets[start.month], 0)
        if kind == "status":
            balance = balances.get(source, 0)
            values["status_change"] = balance if amount else -balance
            if amount:
                inactive.discard(source)
            else:
                inactive.add(source)
        else:
            if kind != "transfer":
                column = {"income":"inflow", "expense":"outflow", "opened":"opened", "adjustment":"adjustments"}[kind]
                values[column] = amount
            changes = [(source, transaction_balance_change(kind, amount))]
            if destination is not None:
                changes.append((destination, amount))
            for account, delta in changes:
                balances[account] = balances.get(account, 0) + delta
                if account in inactive:
                    values["status_change"] -= delta
        if day < start_text:
            opening_balance += balance_delta(values)
        else:
            bucket = buckets[int(day[5:7])]
            for key, value in values.items():
                bucket[key] += value

    def summarize(values):
        return {**values, "net": values["inflow"] - values["outflow"]}

    totals = summarize({key: sum(bucket[key] for bucket in buckets.values()) for key in buckets[start.month]})
    return {
        "year": year, "month": month,
        "current_year": today.year, "current_month": today.month,
        "through": through_text, "in_progress": today < stop,
        "spending_by_memo": spending,
        "opening_balance": opening_balance,
        "closing_balance": opening_balance + balance_delta(totals),
        "totals": totals,
        "months": [{"month": number, "totals": summarize(bucket)} for number, bucket in buckets.items()]
        if month is None else [],
        "has_inferred_openings": inferred, "undated_count": undated_count,
    }


def get_transaction_by_id(connection, transaction_id, *, deleted=False):
    condition = _transaction_filter(connection, deleted)
    select = TRANSACTION_SELECT.format(uuid_column="")
    return connection.execute(
        f"{select} WHERE transactions.id = ? AND {condition}",
        (transaction_id,),
    ).fetchone()


def update_transaction(
    connection,
    transaction_id,
    transaction_type,
    amount,
    description,
    date,
    account_id=None,
    destination_account_id=None, *, funding=None,
):
    if _web_schema_version(connection) == WEB_SCHEMA_VERSION:
        return bool(payments.write(connection, transaction_type, amount, description, date, account_id,
                                   destination_account_id, ledger_today(), funding or {}, transaction_id))
    with _transaction_edit(connection):
        old_transaction = get_transaction_by_id(connection, transaction_id)
        if old_transaction is None:
            return False

        _, old_type, old_amount, _, _, old_account_id, _ = old_transaction
        if old_type == "transfer" and transaction_type == "transfer":
            old_destination = _destination(connection, transaction_id)
            connection.execute("""
                UPDATE transactions SET amount=?, description=?, date=?, account_id=?, destination_account_id=?
                WHERE id=?
            """, (amount, description, date, account_id, destination_account_id, transaction_id))
            _refresh_transfer_balances(connection, old_account_id, old_destination, account_id, destination_account_id)
            return True
        if destination_account_id is not None:
            raise sqlite3.IntegrityError("Only transfers use a destination.")

        cursor = connection.execute(
            """
            UPDATE transactions
            SET type = ?,
                amount = ?,
                description = ?,
                date = ?,
                account_id = ?
            WHERE id = ?
            """,
            (
                transaction_type,
                amount,
                description,
                date,
                account_id,
                transaction_id,
            ),
        )

        web_database = _web_schema_version(connection) == WEB_SCHEMA_VERSION
        if old_account_id is not None and (not web_database or old_account_id != account_id):
            old_change = transaction_balance_change(old_type, old_amount)
            if not adjust_account_balance(connection, old_account_id, -old_change):
                raise sqlite3.IntegrityError("The transaction's previous account does not exist.")

        if account_id is not None:
            new_change = transaction_balance_change(transaction_type, amount)
            if not adjust_account_balance(connection, account_id, new_change):
                raise sqlite3.IntegrityError("The selected account does not exist.")

    return cursor.rowcount > 0


def update_transaction_field(
    connection,
    transaction_id,
    field,
    new_value,
):
    allowed_fields = {
        "type",
        "amount",
        "description",
        "date",
        "account_id",
    }

    if field not in allowed_fields:
        return False

    with _transaction_edit(connection):
        transaction = get_transaction_by_id(connection, transaction_id)
        if transaction is None:
            return False

        values = {
            "type": transaction[1],
            "amount": transaction[2],
            "description": transaction[3],
            "date": transaction[4],
            "account_id": transaction[5],
        }
        values[field] = new_value

        return update_transaction(
            connection,
            transaction_id,
            values["type"],
            values["amount"],
            values["description"],
            values["date"],
            values["account_id"],
            _destination(connection, transaction_id) if transaction[1] == "transfer" else None,
        )


def delete_transaction_by_id(connection, transaction_id, *, funding=None):
    if _web_schema_version(connection) == WEB_SCHEMA_VERSION:
        return payments.deletion(connection, transaction_id, 'Trash', ledger_today(), funding or {})
    return _change_transaction_deletion(connection, transaction_id, deleted=True)


def restore_transaction_by_id(connection, transaction_id, *, funding=None):
    if _web_schema_version(connection) == WEB_SCHEMA_VERSION:
        return payments.deletion(connection, transaction_id, 'Restore', ledger_today(), funding or {})
    return _change_transaction_deletion(connection, transaction_id, deleted=False)


def permanently_delete_transaction(connection, transaction_id, *, funding=None):
    return payments.deletion(connection, transaction_id, 'Purge', ledger_today(), funding or {})


def _change_transaction_deletion(connection, transaction_id, *, deleted):
    with _transaction_edit(connection):
        transaction = get_transaction_by_id(connection, transaction_id, deleted=not deleted)
        if transaction is None:
            return False

        _, transaction_type, amount, _, _, account_id, _ = transaction

        if _web_schema_version(connection) == WEB_SCHEMA_VERSION:
            cursor = connection.execute(
                "UPDATE transactions SET deleted_at = CASE WHEN ? THEN CURRENT_TIMESTAMP END WHERE id = ?",
                (deleted, transaction_id),
            )
        else:
            cursor = connection.execute("DELETE FROM transactions WHERE id = ?", (transaction_id,))

        if transaction_type == "transfer":
            _refresh_transfer_balances(connection, account_id, _destination(connection, transaction_id))
        elif account_id is not None:
            change = transaction_balance_change(transaction_type, amount)
            if not adjust_account_balance(connection, account_id, -change if deleted else change):
                raise sqlite3.IntegrityError("The transaction's account does not exist.")

    return cursor.rowcount > 0


def insert_account(connection, name, balance, category="other", description=""):
    name = name.strip()
    duplicate = connection.execute(
        """
        SELECT name
        FROM accounts
        WHERE name = ? COLLATE NOCASE
        """,
        (name,),
    ).fetchone()

    if duplicate is not None:
        raise sqlite3.IntegrityError(
            f'An account named "{duplicate[0]}" already exists. '
            "Please choose a different name."
        )

    if _web_schema_version(connection) == WEB_SCHEMA_VERSION:
        cursor = connection.execute(
            "INSERT INTO accounts (name, balance, uuid, opening_balance, opening_date, category, description) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (name, balance, str(uuid4()), balance, ledger_today(), category, description),
        )
    else:
        cursor = connection.execute("INSERT INTO accounts (name, balance) VALUES (?, ?)", (name, balance))

    connection.commit()
    return cursor.rowcount > 0


def get_accounts(connection):
    return connection.execute("""
        SELECT id , name, balance
        FROM accounts
        ORDER BY id DESC
        """).fetchall()


def get_account_by_id(connection, account_id):
    return connection.execute(
        """
        SELECT id, name, balance
        FROM accounts
        WHERE id = ?
        """,
        (account_id,),
    ).fetchone()


def update_account_field(
    connection,
    account_id,
    field,
    new_value,
):
    allowed_fields = {
        "name",
        "balance",
    }

    if field not in allowed_fields:
        return False
    if field == "balance" and _web_schema_version(connection) == WEB_SCHEMA_VERSION:
        return False

    if field == "name":
        if get_account_by_id(connection, account_id) is None:
            return False

        new_value = new_value.strip()
        duplicate = connection.execute(
            """
            SELECT name
            FROM accounts
            WHERE name = ? COLLATE NOCASE
            AND id != ?
            """,
            (new_value, account_id),
        ).fetchone()

        if duplicate is not None:
            raise sqlite3.IntegrityError(
                f'An account named "{duplicate[0]}" already exists. '
                "Please choose a different name."
            )

    with connection:
        cursor = connection.execute(
            f"UPDATE accounts SET {field} = ? WHERE id = ?",
            (new_value, account_id),
        )
    return cursor.rowcount > 0


def delete_account(connection, account_id):
    with connection:
        cursor = connection.execute("DELETE FROM accounts WHERE id = ?", (account_id,))
    return cursor.rowcount > 0


def adjust_account_balance(
    connection,
    account_id,
    change,
):
    version = _web_schema_version(connection)
    if version == WEB_SCHEMA_VERSION:
        account = connection.execute("SELECT opening_balance FROM accounts WHERE id = ?", (account_id,)).fetchone()
        if account is None:
            return False
        balance = account[0] + _active_account_net(connection, account_id)
        if not -(2**63) <= balance < 2**63:
            raise sqlite3.IntegrityError("The account balance is outside the supported range.")
        connection.execute("UPDATE accounts SET balance = ? WHERE id = ?", (balance, account_id))
        return True

    cursor = connection.execute(
        """
        UPDATE accounts
        SET balance = balance + ?
        WHERE id = ?
        """,
        (
            change,
            account_id,
        ),
    )

    return cursor.rowcount > 0


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Set up the BalanceManager web database.")
    parser.add_argument("--init-web", action="store_true", required=True)
    parser.add_argument("--cash", type=int, required=True, help="Starting physical cash in whole yen")
    args = parser.parse_args()
    try:
        created = initialize_web_database(args.cash)
    except (ValueError, sqlite3.Error) as error:
        parser.error(str(error))
    if created:
        print(f"Created {WEB_DATABASE_PATH.name} with a Cash account.")
    else:
        print(f"{WEB_DATABASE_PATH.name} is already initialized.")
