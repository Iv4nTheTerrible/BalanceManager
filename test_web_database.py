import sqlite3
from datetime import date

import recurrence
import tempfile
import unittest
from unittest.mock import patch
from contextlib import closing
from pathlib import Path
from uuid import UUID, uuid4

import database


class WebDatabaseTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "web.db"
        self.assertTrue(database.initialize_web_database(5000, self.path))
        self.connection = database.connect_web_database(self.path)
        self.addCleanup(self.connection.close)
        self.cash = database.get_web_accounts(self.connection)[0][0]

    def add_expense(self, account, amount=1000):
        return database.insert_transaction(
            self.connection, "expense", amount, "Lunch", "2026/12/11 12:00", account
        )

    def test_transfer_second_balance_failure_rolls_back_everything(self):
        db = self.connection
        database.insert_account(db, "Bank", 0)
        bank = database.get_web_accounts(db)[1][0]
        db.execute("""CREATE TRIGGER reject_bank BEFORE UPDATE OF balance ON accounts
                      WHEN NEW.name='Bank' BEGIN SELECT RAISE(ABORT, 'test failure'); END""")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "test failure"):
            database.insert_transaction(db, "transfer", 3000, "", database.ledger_today(), self.cash, bank)
        self.assertEqual(database.get_transactions(db), [])
        self.assertEqual([a[2] for a in database.get_web_accounts(db)], [5000, 0])

    def test_v7_transfer_migration_keeps_ids_trash_schedules_and_openings(self):
        db = self.connection
        self.add_expense(self.cash)
        database.delete_transaction_by_id(db, self.add_expense(self.cash))
        recurrence.change(db, "2026-12-18", "create", values=(
            "expense", "2026-12-18", 100, "Recurring", self.cash, "week", 1, None, None,
        ))
        accounts = database.get_web_accounts(db, include_uuid=True)
        items = database.get_upcoming_items(db)
        rows = [database.get_transactions(db, deleted=d, include_uuid=True) for d in (False, True)]
        with db:
            db.execute("DROP TRIGGER protect_cash")
            db.execute("DROP INDEX single_cash")
            db.execute("ALTER TABLE accounts DROP COLUMN is_cash")
            db.execute("""CREATE TABLE old_tx (id INTEGER PRIMARY KEY AUTOINCREMENT, type TEXT,
                        amount INTEGER, description TEXT, date TEXT, account_id INTEGER,
                        deleted_at TEXT, uuid TEXT NOT NULL)""")
            db.execute("""INSERT INTO old_tx SELECT id,type,amount,description,date,account_id,
                        deleted_at,uuid FROM transactions""")
            db.execute("DROP TABLE transactions")
            db.execute("ALTER TABLE old_tx RENAME TO transactions")
            db.execute("UPDATE sqlite_sequence SET seq=99 WHERE name='transactions'")
            db.execute("PRAGMA user_version=7")
        with closing(database.connect_web_database(self.path)) as upgraded:
            self.assertEqual(database.get_web_accounts(upgraded, include_uuid=True), accounts)
            self.assertEqual(database.get_upcoming_items(upgraded), items)
            for deleted, expected in zip((False, True), rows):
                self.assertEqual(database.get_transactions(upgraded, deleted=deleted, include_uuid=True), expected)
            upgraded.execute("UPDATE accounts SET name='Pocket' WHERE id=?", (self.cash,))
            database.insert_account(upgraded, "Bank", 0)
            bank = database.get_web_accounts(upgraded)[1][0]
            tid = database.insert_transaction(upgraded, "transfer", 4000, "", "2026-12-18", self.cash, bank)
            self.assertEqual(tid, 100)
            self.assertEqual(database.get_transactions(upgraded, movements=True)[0][-1], "Deposit")
            self.assertEqual(database.get_account_by_id(upgraded, self.cash)[2], 0)
            self.assertEqual(upgraded.execute("PRAGMA foreign_key_check").fetchall(), [])

    @patch("database.ledger_today", return_value="2025-11-01")
    def test_historical_status_reports_and_later_corrections(self, clock):
        db = self.connection
        db.execute("UPDATE accounts SET opening_date='2025-11-01'")
        database.insert_account(db, "Bank", 20000)
        bank = database.get_web_accounts(db)[1][0]
        transfer = database.insert_transaction(db, "transfer", 1000, "", "2025-11-20", bank, self.cash)
        clock.return_value = "2025-12-31"
        database.set_account_active(db, bank, False, 19000, 25000)
        clock.return_value = "2026-02-01"
        database.set_account_active(db, bank, True, 19000, 6000)
        self.assertEqual(database.get_period_report(db, 2025, 11)["closing_balance"], 25000)
        annual = database.get_period_report(db, 2025)
        self.assertEqual(annual["totals"]["status_change"], -19000)
        self.assertEqual(annual["closing_balance"], 6000)
        january = database.get_period_report(db, 2026, 1)
        self.assertEqual((january["opening_balance"], january["closing_balance"]), (6000, 6000))
        self.assertEqual(database.get_period_report(db, 2026)["totals"]["status_change"], 19000)
        database.update_transaction(db, transfer, "transfer", 1500, "", "2025-11-20", bank, self.cash)
        self.assertEqual(database.get_period_report(db, 2025)["closing_balance"], 6500)
        self.assertEqual(database.get_period_report(db, 2026)["closing_balance"], 25000)

    def test_negative_balance_same_day_status_and_rollback(self):
        db = self.connection
        database.insert_account(db, "Bank", -200)
        bank = database.get_web_accounts(db)[1][0]
        database.save_upcoming_item(db, ("income", database.ledger_today(), None, "Refund", bank))
        db.execute("""CREATE TRIGGER reject_clear BEFORE UPDATE OF account_id ON upcoming_items
                      BEGIN SELECT RAISE(ABORT, 'test failure'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            database.set_account_active(db, bank, False, -200, 4800)
        self.assertEqual(database.get_total_balance(db), 4800)
        self.assertEqual(db.execute("SELECT count(*) FROM account_status_events").fetchone()[0], 0)
        db.execute("DROP TRIGGER reject_clear")
        database.set_account_active(db, bank, False, -200, 4800)
        self.assertEqual(database.get_period_report(db)["closing_balance"], 5000)
        database.set_account_active(db, bank, True, -200, 5000)
        self.assertEqual(database.get_period_report(db)["closing_balance"], 4800)
        self.assertEqual(database.get_period_report(db)["totals"]["status_change"], 0)

    def test_expense_balances_and_setup_retry(self):
        cash_id = self.add_expense(self.cash)
        self.assertEqual(database.get_total_balance(self.connection), 4000)
        self.assertFalse(database.initialize_web_database(2000, self.path))
        with closing(database.connect_web_database(self.path)) as reopened:
            self.assertEqual(database.get_total_balance(reopened), 4000)
            recent = database.get_recent_transactions(reopened)
            self.assertEqual(
                [(row[0], row[6]) for row in recent],
                [(cash_id, "Cash")],
            )
            self.assertEqual(database.get_web_accounts(reopened), [
                (self.cash, "Cash", 4000, "personal"),
            ])

    def test_recent_transactions_limit(self):
        ids = [self.add_expense(self.cash) for _ in range(12)]
        ids.append(database.insert_transaction(
            self.connection, "for_others", 200, "Older payment added today", "2000-01-01"
        ))
        recent = database.get_recent_transactions(self.connection)
        self.assertEqual([row[0] for row in recent], list(reversed(ids[-10:])))
        self.assertEqual(recent[0][4], "2000-01-01")
        database.delete_transaction_by_id(self.connection, ids[-1])
        recent = database.get_recent_transactions(self.connection)
        self.assertEqual([row[0] for row in recent], list(reversed(ids[-11:-1])))

    def test_failed_balance_update_rolls_back_insert(self):
        with self.assertRaises(sqlite3.IntegrityError):
            database.insert_transaction(
                self.connection, "income", 2**63 - 1, "Too large", "2026/12/11", self.cash
            )
        self.assertEqual(database.get_recent_transactions(self.connection), [])
        self.assertEqual(database.get_total_balance(self.connection), 5000)

    def test_account_constraints(self):
        for account_id in (None, 999):
            with self.subTest(account_id=account_id), self.assertRaises(sqlite3.IntegrityError):
                self.add_expense(account_id)
        transaction_id = self.add_expense(self.cash)
        with self.assertRaises(sqlite3.IntegrityError):
            database.delete_account(self.connection, self.cash)
        with self.assertRaises(sqlite3.IntegrityError):
            database.insert_transaction(self.connection, "for_others", 100, "Lunch", "2026-12-12", self.cash)
        saved = database.get_transaction_by_id(self.connection, transaction_id)
        self.assertEqual(saved[5], self.cash)
        self.assertEqual(database.get_total_balance(self.connection), 4000)
        self.assertFalse(self.connection.in_transaction)

    def test_edit_move_delete_and_failed_move(self):
        transaction_id = self.add_expense(self.cash)
        edit = database.update_transaction_field
        edit(self.connection, transaction_id, "amount", 1500)
        self.assertEqual(database.get_total_balance(self.connection), 3500)
        with self.assertRaises(sqlite3.IntegrityError):
            edit(self.connection, transaction_id, "account_id", 999)
        saved = database.get_transaction_by_id(self.connection, transaction_id)
        self.assertEqual((saved[2], saved[5]), (1500, self.cash))
        self.assertEqual(database.get_total_balance(self.connection), 3500)

        database.insert_account(self.connection, "Bank", 2000)
        bank = database.get_web_accounts(self.connection)[-1][0]
        edit(self.connection, transaction_id, "account_id", bank)
        self.assertEqual(database.get_account_by_id(self.connection, self.cash)[2], 5000)
        self.assertEqual(database.get_account_by_id(self.connection, bank)[2], 500)
        edit(self.connection, transaction_id, "amount", 750)
        self.assertEqual(database.get_total_balance(self.connection), 6250)
        edit(self.connection, transaction_id, "account_id", self.cash)
        self.assertEqual(database.get_account_by_id(self.connection, self.cash)[2], 4250)
        self.assertTrue(database.delete_transaction_by_id(self.connection, transaction_id))
        self.assertEqual(database.get_total_balance(self.connection), 7000)

    def test_web_setup_refuses_a_legacy_database(self):
        legacy_path = self.path.with_name("legacy.db")
        with closing(database.connect_database(legacy_path)) as legacy:
            database.insert_account(legacy, "Legacy cash", 90)
            with self.assertRaises(ValueError):
                database.initialize_web_database(5000, legacy_path)
            self.assertEqual(database.get_accounts(legacy), [(1, "Legacy cash", 90)])

    def test_migration_preserves_balances_transactions_trash_and_next_id(self):
        for version in (2, 3):
            with self.subTest(version=version):
                old_path = self.path.with_name(f"version-{version}.db")
                with closing(sqlite3.connect(old_path)) as old, old:
                    old.executescript("""
                        CREATE TABLE accounts (
                            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE,
                            balance INTEGER NOT NULL, kind TEXT NOT NULL DEFAULT 'personal'
                        );
                        CREATE TABLE transactions (
                            id INTEGER PRIMARY KEY AUTOINCREMENT, type TEXT NOT NULL,
                            amount INTEGER NOT NULL, description TEXT NOT NULL, date TEXT NOT NULL,
                            account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE RESTRICT
                        );
                        INSERT INTO accounts VALUES (1, 'Cash', 4000, 'personal');
                        INSERT INTO accounts VALUES (2, 'Payments for others', 0, 'record_only');
                        INSERT INTO transactions VALUES (1, 'expense', 1000, 'Lunch', '2026-12-12', 1);
                        INSERT INTO transactions VALUES (3, 'expense', 600, 'For Sam', '2026-12-12', 2);
                        INSERT INTO transactions VALUES (4, 'income', 200, 'For Lee', '2026-12-11', 2);
                        UPDATE sqlite_sequence SET seq = 9 WHERE name = 'transactions';
                        """)
                    if version == 3:
                        old.execute("ALTER TABLE transactions ADD COLUMN deleted_at TEXT")
                        old.execute("UPDATE transactions SET deleted_at = '2026-12-14' WHERE id = 4")
                    old.execute(f"PRAGMA user_version = {version}")

                with closing(database.connect_web_database(old_path)) as reopened:
                    self.assertEqual(reopened.execute("PRAGMA user_version").fetchone()[0], database.WEB_SCHEMA_VERSION)
                    self.assertEqual(reopened.execute("PRAGMA foreign_key_check").fetchall(), [])
                    self.assertEqual(database.get_web_accounts(reopened), [(1, "Cash", 4000, "personal")])
                    self.assertIsNone(database.get_account_by_id(reopened, 2))
                    expected_ids = [3, 1] if version == 3 else [4, 3, 1]
                    self.assertEqual([row[0] for row in database.get_recent_transactions(reopened)], expected_ids)
                    for info in ((3, "For Sam", False), (4, "For Lee", version == 3)):
                        transaction_id, label, deleted = info
                        row = database.get_transaction_by_id(reopened, transaction_id, deleted=deleted)
                        self.assertEqual((row[1], row[3], row[5]), ("for_others", label, None))
                    self.assertEqual(database.get_total_balance(reopened), 4000)
                    new_id = database.insert_transaction(reopened, "for_others", 100, "Later", "2026-12-15")
                    self.assertEqual(new_id, 10)
                self.assertFalse(database.initialize_web_database(100, old_path))

    def test_upgrade_v6_preserves_one_time_items(self):
        db = self.connection
        values = ("income", "2026-12-17", None, "Refund", self.cash)
        pending, confirmed, cancelled = [database.save_upcoming_item(db, values) for _ in range(3)]
        database.confirm_upcoming_item(db, confirmed, 700, "2026-12-18", self.cash)
        database.cancel_upcoming_item(db, cancelled)
        before = database.get_upcoming_items(db)
        with db:
            db.execute("""CREATE TABLE legacy AS SELECT id, uuid, kind, due_date, expected_amount,
                          description, account_id, status, transaction_uuid, confirmed_at FROM upcoming_items""")
            db.execute("DROP TABLE upcoming_items")
            db.execute("DROP TABLE recurring_schedules")
            db.execute("ALTER TABLE legacy RENAME TO upcoming_items")
            db.execute("PRAGMA user_version = 6")
        with closing(database.connect_web_database(self.path)) as migrated:
            self.assertEqual(database.get_upcoming_items(migrated), before)
            self.assertEqual(database.upcoming_confirmation(migrated, pending)[0], "pending")
            self.assertEqual(database.upcoming_confirmation(migrated, cancelled)[0], "cancelled")
            self.assertEqual(database.get_total_balance(migrated), 5700)

    def test_month_end_and_leap_anchors(self):
        start = date(2024, 1, 31)
        self.assertEqual(list(recurrence.dates(start, "month", 1, start, date(2024, 3, 31))),
                         [start, date(2024, 2, 29), date(2024, 3, 31)])
        leap = date(2024, 2, 29)
        self.assertEqual(list(recurrence.dates(leap, "year", 1, date(2027, 1, 1), date(2028, 3, 1))),
                         [date(2027, 2, 28), date(2028, 2, 29)])
        self.assertEqual(list(recurrence.dates(start, "month", 3, date(2024, 4, 1), date(2024, 7, 31))),
                         [date(2024, 4, 30), date(2024, 7, 31)])

    def test_upcoming_migration_retains_version_five_ledger(self):
        transaction_id = self.add_expense(self.cash)
        before = database.get_recent_transactions(self.connection, include_uuid=True)
        with self.connection:
            self.connection.execute("DROP TABLE upcoming_items")
            self.connection.execute("DROP TABLE recurring_schedules")
            self.connection.execute("PRAGMA user_version = 5")
        with closing(database.connect_web_database(self.path)) as migrated:
            self.assertEqual(database.get_recent_transactions(migrated, include_uuid=True), before)
            self.assertEqual(before[0][0], transaction_id)
            self.assertEqual(database.get_total_balance(migrated), 4000)
            self.assertEqual(database.get_upcoming_items(migrated), [])

    def test_upcoming_post_rolls_back_if_marking_confirmed_fails(self):
        item = database.save_upcoming_item(self.connection, ("income", "2026-12-20", None, "Refund", None))
        with self.connection:
            self.connection.execute("""
                CREATE TRIGGER fail_confirmation BEFORE UPDATE OF status ON upcoming_items
                BEGIN SELECT RAISE(ABORT, 'Confirmation failed'); END
                """)
        with self.assertRaises(sqlite3.IntegrityError):
            database.confirm_upcoming_item(self.connection, item, 1000, "2026-12-18", self.cash)
        self.assertEqual(database.get_recent_transactions(self.connection), [])
        self.assertEqual(database.get_total_balance(self.connection), 5000)
        self.assertEqual(database.upcoming_confirmation(self.connection, item)[0], "pending")

    def test_version_four_migration_infers_openings_and_keeps_uuids(self):
        old_path = self.path.with_name("version-4.db")
        with closing(sqlite3.connect(old_path)) as old, old:
            old.executescript("""
                CREATE TABLE accounts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE,
                    balance INTEGER NOT NULL, kind TEXT NOT NULL DEFAULT 'personal'
                );
                INSERT INTO accounts (name, balance) VALUES ('Cash', 4200), ('Bank', 250);
                PRAGMA user_version = 4;
                """)
            database._create_web_transactions(old)
            old.execute("""
                INSERT INTO transactions (type, amount, description, date, account_id, deleted_at)
                VALUES ('expense', 1000, 'Lunch', '2026-12-12', 1, NULL),
                       ('income', 200, 'Refund', '2026-12-11', 1, NULL),
                       ('expense', 300, 'Trashed', '2026/12/09 12:00', 1, '2026-12-15'),
                       ('for_others', 400, 'For Sam', '2026-12-01', NULL, NULL)
                """)

        with closing(database.connect_web_database(old_path)) as migrated:
            before = migrated.execute(
                "SELECT id, uuid, balance, opening_balance, opening_date, opening_inferred FROM accounts ORDER BY id"
            ).fetchall()
            self.assertEqual([row[2:] for row in before], [
                (4200, 5000, "2026-12-09", 1), (250, 250, database.ledger_today(), 1),
            ])
            ids = migrated.execute("SELECT id, uuid FROM transactions ORDER BY id").fetchall()
            self.assertEqual([row[0] for row in ids], [1, 2, 3, 4])
            uuids = [UUID(row[1]) for row in before + ids]
            self.assertEqual(len(set(uuids)), 6)
            self.assertEqual(database.get_transactions(migrated, deleted=True)[0][0], 3)
            self.assertEqual(database.get_total_balance(migrated), 4450)

        with closing(database.connect_web_database(old_path)) as reopened:
            self.assertEqual(reopened.execute("SELECT id, uuid FROM transactions ORDER BY id").fetchall(), ids)
            self.assertEqual(reopened.execute("SELECT id, uuid FROM accounts ORDER BY id").fetchall(),
                             [row[:2] for row in before])
            self.assertTrue(database.restore_transaction_by_id(reopened, 3))
            self.assertEqual(database.get_total_balance(reopened), 4150)

    def test_permanent_deletion_removes_only_trashed_entry_and_keeps_its_uuid(self):
        transaction_id = self.add_expense(self.cash)
        uuid = self.connection.execute("SELECT uuid FROM transactions WHERE id = ?", (transaction_id,)).fetchone()[0]
        self.assertEqual(UUID(uuid).version, 4)
        with self.assertRaises(sqlite3.IntegrityError), self.connection:
            self.connection.execute("UPDATE transactions SET uuid = ? WHERE id = ?", (str(uuid4()), transaction_id))
        self.assertFalse(database.permanently_delete_transaction(self.connection, transaction_id))
        self.assertTrue(database.delete_transaction_by_id(self.connection, transaction_id))
        self.assertTrue(database.restore_transaction_by_id(self.connection, transaction_id))
        self.assertFalse(database.permanently_delete_transaction(self.connection, transaction_id))
        self.assertTrue(database.delete_transaction_by_id(self.connection, transaction_id))
        self.assertTrue(database.permanently_delete_transaction(self.connection, transaction_id))
        self.assertFalse(database.permanently_delete_transaction(self.connection, transaction_id))
        with closing(database.connect_web_database(self.path)) as reopened:
            self.assertEqual(database.get_total_balance(reopened), 5000)
            self.assertEqual(database.get_transactions(reopened, deleted=True), [])
            self.assertFalse(database.restore_transaction_by_id(reopened, transaction_id))
            marker = reopened.execute("SELECT * FROM purged_transactions").fetchone()
            self.assertEqual(len(marker), 2)
            self.assertEqual(marker[0], uuid)
            self.assertTrue(marker[1])
            with self.assertRaises(sqlite3.IntegrityError), reopened:
                reopened.execute(
                    "INSERT INTO transactions (uuid, type, amount, description, date) VALUES (?, 'for_others', 100, '', '2026-12-15')",
                    (uuid,),
                )

    def test_new_accounts_open_at_entered_balance_and_ledger_rebuilds_the_cache(self):
        self.assertTrue(database.insert_account(self.connection, "Wallet", 1500))
        wallet = database.get_web_accounts(self.connection)[-1][0]
        opening = self.connection.execute(
            "SELECT uuid, opening_balance, opening_date, opening_inferred FROM accounts WHERE id = ?",
            (wallet,),
        ).fetchone()
        self.assertEqual(opening[1:], (1500, database.ledger_today(), 0))
        self.assertEqual(UUID(opening[0]).version, 4)
        self.add_expense(wallet, 500)
        with self.connection:
            self.connection.execute("UPDATE accounts SET balance = 9000 WHERE id = ?", (wallet,))
        self.add_expense(wallet, 200)
        self.assertEqual(database.get_account_by_id(self.connection, wallet)[2], 800)

    def test_trash_persists_and_restoring_only_reapplies_balance_once(self):
        transaction_id = self.add_expense(self.cash)
        self.assertTrue(database.delete_transaction_by_id(self.connection, transaction_id))
        self.assertFalse(database.delete_transaction_by_id(self.connection, transaction_id))
        self.assertFalse(database.update_transaction_field(self.connection, transaction_id, "amount", 1))
        with closing(database.connect_web_database(self.path)) as reopened:
            self.assertEqual(database.get_total_balance(reopened), 5000)
            self.assertEqual(database.get_recent_transactions(reopened), [])
            self.assertEqual(database.get_transactions(reopened, deleted=True)[0][0], transaction_id)
            self.assertTrue(database.restore_transaction_by_id(reopened, transaction_id))
            self.assertFalse(database.restore_transaction_by_id(reopened, transaction_id))
            self.assertEqual(database.get_total_balance(reopened), 4000)
            self.assertEqual(database.get_recent_transactions(reopened)[0][2], 1000)
