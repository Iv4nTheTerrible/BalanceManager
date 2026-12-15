import importlib.util
import tempfile
import unittest
from contextlib import closing
from datetime import date
from pathlib import Path

import database


if not all(importlib.util.find_spec(name) for name in ("fastapi", "httpx")):
    raise unittest.SkipTest("Install requirements-web.txt and httpx to run web page tests.")

from fastapi.testclient import TestClient

from web_app import create_app


class WebPageTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "web.db"
        database.initialize_web_database(5000, self.path)
        with closing(database.connect_web_database(self.path)) as connection:
            self.cash, self.record_only = (
                account[0] for account in database.get_web_accounts(connection)
            )
        self.client = TestClient(create_app(self.path))
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def expense(self, **overrides):
        values = {"account_id": str(self.cash), "amount": "1000", "date": "2026-12-01"}
        return self.client.post("/expenses", data=values | overrides, follow_redirects=False)

    def test_empty_dashboard_and_default_date(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("¥5,000", response.text)
        self.assertIn("No transactions yet.", response.text)
        self.assertIn(f'value="{date.today().isoformat()}"', response.text)
        self.assertIn("Payments for others (record only)", response.text)
        self.assertEqual(self.client.get("/static/balance.css").status_code, 200)

    def test_saves_and_refreshes_both_account_types(self):
        cash = self.expense(description="Lunch")
        self.assertEqual(cash.status_code, 303)
        response = self.client.get(cash.headers["Location"])
        self.assertIn("¥4,000", response.text)
        self.assertIn("Lunch", response.text)
        self.assertIn("−¥1,000", response.text)

        record = self.expense(account_id=str(self.record_only), description="Paid for Sam")
        self.assertEqual(record.status_code, 303)
        for _ in range(2):
            response = self.client.get(record.headers["Location"])
            self.assertIn("¥4,000", response.text)
            self.assertIn("Paid for Sam", response.text)
        with closing(database.connect_web_database(self.path)) as connection:
            self.assertEqual(len(database.get_recent_transactions(connection)), 2)

    def test_invalid_input_stays_on_form_without_saving(self):
        for override in (
            {"amount": "0"}, {"amount": "-1"}, {"amount": "1.50"},
            {"amount": "9223372036854775808"}, {"date": "2026-02-30"},
            {"account_id": "99999"}, {"account_id": ""},
        ):
            with self.subTest(override=override):
                response = self.expense(description="<lunch>", **override)
                self.assertEqual(response.status_code, 422)
                self.assertIn('value="&lt;lunch&gt;"', response.text)
                self.assertIn('role="alert"', response.text)
                self.assertIn("¥5,000", response.text)
        with closing(database.connect_web_database(self.path)) as connection:
            self.assertEqual(database.get_recent_transactions(connection), [])

    def test_missing_database_reports_setup_command_without_creating_file(self):
        missing = self.path.with_name("missing.db")
        with self.assertRaisesRegex(RuntimeError, "python -m database --init-web --cash 5000"):
            with TestClient(create_app(missing)):
                pass
        self.assertFalse(missing.exists())
