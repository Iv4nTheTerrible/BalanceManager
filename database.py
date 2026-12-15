import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path


WEB_DATABASE_PATH = Path(__file__).with_name("balance_manager_v2.db")
WEB_SCHEMA_VERSION = 4


def _web_schema_version(connection):
    return connection.execute("PRAGMA user_version").fetchone()[0]


def _create_web_transactions(connection, table="transactions"):
    connection.execute(f"""
        CREATE TABLE {table} (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            type TEXT NOT NULL CHECK (type IN ('income', 'expense', 'for_others')),
            amount INTEGER NOT NULL CHECK (typeof(amount) = 'integer' AND amount >= 0),
            description TEXT NOT NULL,
            date TEXT NOT NULL,
            account_id INTEGER REFERENCES accounts(id) ON DELETE RESTRICT,
            deleted_at TEXT,
            CHECK ((type = 'for_others') = (account_id IS NULL))
        )
        """)


def _upgrade_web_database(connection, version):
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
    connection.execute("DELETE FROM accounts WHERE kind = 'record_only'")
    connection.execute(f"PRAGMA user_version = {WEB_SCHEMA_VERSION}")


def initialize_web_database(cash, database_path=WEB_DATABASE_PATH):
    if type(cash) is not int or not 0 <= cash <= 2**63 - 1:
        raise ValueError(
            "Starting cash must be a nonnegative whole-yen amount within SQLite's integer range."
        )

    with closing(sqlite3.connect(database_path)) as connection, connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("BEGIN IMMEDIATE")
        version = _web_schema_version(connection)
        if version in (2, 3):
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
        connection.execute(f"PRAGMA user_version = {WEB_SCHEMA_VERSION}")
    return True


def connect_web_database(database_path=WEB_DATABASE_PATH):
    """Open an initialized web database without creating a database file."""
    uri = Path(database_path).resolve().as_uri() + "?mode=rw"
    connection = sqlite3.connect(uri, uri=True)
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        version = _web_schema_version(connection)
        if version in (2, 3):
            with _transaction_edit(connection):
                version = _web_schema_version(connection)
                if version in (2, 3):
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
    if transaction_type == "expense":
        return -amount
    return amount


@contextmanager
def _transaction_edit(connection):
    # Acquire the write lock before reading the old balance effect.
    if not connection.in_transaction:
        connection.execute("BEGIN IMMEDIATE")
    with connection:
        yield


def insert_transaction(
    connection,
    transaction_type,
    amount,
    description,
    date,
    account_id=None,
):
    try:
        cursor = connection.execute(
            """
            INSERT INTO transactions (
                type,
                amount,
                description,
                date,
                account_id
            )
            VALUES (?,?,?,?,?)
            """,
            (
                transaction_type,
                amount,
                description,
                date,
                account_id,
            ),
        )
        if account_id is not None:
            change = transaction_balance_change(transaction_type, amount)
            if not adjust_account_balance(connection, account_id, change):
                raise sqlite3.IntegrityError("The selected account does not exist.")

        connection.commit()
    except Exception:
        connection.rollback()
        raise

    return cursor.lastrowid


TRANSACTION_SELECT = """
    SELECT transactions.id, transactions.type, transactions.amount,
           transactions.description, transactions.date, transactions.account_id,
           accounts.name
    FROM transactions
    LEFT JOIN accounts ON transactions.account_id = accounts.id
"""


def _transaction_filter(connection, deleted):
    if _web_schema_version(connection) != WEB_SCHEMA_VERSION:
        return "0" if deleted else "1"
    return "transactions.deleted_at IS NOT NULL" if deleted else "transactions.deleted_at IS NULL"


def get_transactions(connection, limit=-1, *, deleted=False):
    condition = _transaction_filter(connection, deleted)
    return connection.execute(
        f"""{TRANSACTION_SELECT}
        WHERE {condition}
        ORDER BY transactions.id DESC LIMIT ?""",
        (limit,),
    ).fetchall()


def get_recent_transactions(connection):
    return get_transactions(connection, limit=10)


def get_web_accounts(connection):
    return connection.execute("""
        SELECT id, name, balance, kind
        FROM accounts
        WHERE kind = 'personal'
        ORDER BY id
        """).fetchall()


def get_total_balance(connection):
    balances = connection.execute("""
        SELECT balance
        FROM accounts
        WHERE kind = 'personal'
        """)
    return sum(balance for (balance,) in balances)


def get_transaction_by_id(connection, transaction_id, *, deleted=False):
    condition = _transaction_filter(connection, deleted)
    return connection.execute(
        f"{TRANSACTION_SELECT} WHERE transactions.id = ? AND {condition}",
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
):
    with _transaction_edit(connection):
        old_transaction = get_transaction_by_id(connection, transaction_id)
        if old_transaction is None:
            return False

        _, old_type, old_amount, _, _, old_account_id, _ = old_transaction

        if old_account_id is not None:
            old_change = transaction_balance_change(old_type, old_amount)
            if not adjust_account_balance(
                connection,
                old_account_id,
                -old_change,
            ):
                raise sqlite3.IntegrityError(
                    "The transaction's previous account does not exist."
                )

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
        )


def delete_transaction_by_id(connection, transaction_id):
    return _change_transaction_deletion(connection, transaction_id, deleted=True)


def restore_transaction_by_id(connection, transaction_id):
    return _change_transaction_deletion(connection, transaction_id, deleted=False)


def _change_transaction_deletion(connection, transaction_id, *, deleted):
    with _transaction_edit(connection):
        transaction = get_transaction_by_id(connection, transaction_id, deleted=not deleted)
        if transaction is None:
            return False

        _, transaction_type, amount, _, _, account_id, _ = transaction

        if account_id is not None:
            change = transaction_balance_change(transaction_type, amount)
            if not adjust_account_balance(connection, account_id, -change if deleted else change):
                raise sqlite3.IntegrityError(
                    "The transaction's account does not exist."
                )

        if _web_schema_version(connection) == WEB_SCHEMA_VERSION:
            cursor = connection.execute(
                "UPDATE transactions SET deleted_at = CASE WHEN ? THEN CURRENT_TIMESTAMP END WHERE id = ?",
                (deleted, transaction_id),
            )
        else:
            cursor = connection.execute("DELETE FROM transactions WHERE id = ?", (transaction_id,))

    return cursor.rowcount > 0


def insert_account(connection, name, balance):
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

    cursor = connection.execute(
        """
        INSERT INTO accounts (
        name,
        balance
        )
        VALUES (?,?)
        """,
        (
            name,
            balance,
        ),
    )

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
        cursor = connection.execute(
            """
            UPDATE accounts
            SET balance = balance + CASE WHEN kind = 'personal' THEN ? ELSE 0 END
            WHERE id = ?
            """,
            (change, account_id),
        )
        return cursor.rowcount > 0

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
