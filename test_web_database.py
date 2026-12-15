import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import database


class WebDatabaseTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "web.db"
        self.assertTrue(database.initialize_web_database(5000, self.path))
        self.connection = database.connect_web_database(self.path)
        self.addCleanup(self.connection.close)
        self.cash, self.record_only = (
            account[0] for account in database.get_web_accounts(self.connection)
        )

    def add_expense(self, account, amount=1000):
        return database.insert_transaction(
            self.connection, "expense", amount, "Lunch", "2026/12/11 12:00", account
        )

    def test_expense_balances_and_setup_retry(self):
        cash_id = self.add_expense(self.cash)
        self.assertEqual(database.get_total_balance(self.connection), 4000)
        record_id = self.add_expense(self.record_only)
        self.assertEqual(database.get_total_balance(self.connection), 4000)

        self.assertFalse(database.initialize_web_database(2000, self.path))
        with closing(database.connect_web_database(self.path)) as reopened:
            self.assertEqual(database.get_total_balance(reopened), 4000)
            recent = database.get_recent_transactions(reopened)
            self.assertEqual(
                [(row[0], row[6]) for row in recent],
                [(record_id, "Payments for others"), (cash_id, "Cash")],
            )
            self.assertEqual(database.get_web_accounts(reopened), [
                (self.cash, "Cash", 4000, "personal"),
                (self.record_only, "Payments for others", 0, "record_only"),
            ])

    def test_recent_transactions_limit(self):
        ids = [self.add_expense(self.record_only) for _ in range(12)]
        recent = database.get_recent_transactions(self.connection)
        self.assertEqual([row[0] for row in recent], list(reversed(ids[-10:])))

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
            database.update_account_field(self.connection, self.record_only, "balance", 1)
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

        edit(self.connection, transaction_id, "account_id", self.record_only)
        self.assertEqual(database.get_total_balance(self.connection), 5000)
        edit(self.connection, transaction_id, "amount", 750)
        self.assertEqual(database.get_total_balance(self.connection), 5000)
        edit(self.connection, transaction_id, "account_id", self.cash)
        self.assertEqual(database.get_total_balance(self.connection), 4250)
        self.assertTrue(database.delete_transaction_by_id(self.connection, transaction_id))
        self.assertEqual(database.get_total_balance(self.connection), 5000)
        record_id = self.add_expense(self.record_only)
        self.assertTrue(database.delete_transaction_by_id(self.connection, record_id))
        self.assertEqual(database.get_total_balance(self.connection), 5000)

    def test_web_setup_refuses_a_legacy_database(self):
        legacy_path = self.path.with_name("legacy.db")
        with closing(database.connect_database(legacy_path)) as legacy:
            database.insert_account(legacy, "Legacy cash", 90)
            with self.assertRaises(ValueError):
                database.initialize_web_database(5000, legacy_path)
            self.assertEqual(database.get_accounts(legacy), [(1, "Legacy cash", 90)])

    def test_version_two_migration_keeps_existing_transactions_and_balances(self):
        transaction_id = self.add_expense(self.cash)
        with self.connection:
            self.connection.execute("ALTER TABLE transactions DROP COLUMN deleted_at")
            self.connection.execute("PRAGMA user_version = 2")
        with closing(database.connect_web_database(self.path)) as reopened:
            self.assertEqual(reopened.execute("PRAGMA user_version").fetchone()[0], 3)
            self.assertEqual(database.get_total_balance(reopened), 4000)
            self.assertEqual(database.get_recent_transactions(reopened)[0][0], transaction_id)
            self.assertEqual(database.get_transactions(reopened, deleted=True), [])
        self.assertFalse(database.initialize_web_database(100, self.path))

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
