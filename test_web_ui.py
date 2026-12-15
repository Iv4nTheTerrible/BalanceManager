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
        self.client = TestClient(create_app(self.path, flutter_directory=None))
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

    def test_creates_account_and_includes_its_balance_in_dashboard(self):
        page = self.client.get("/accounts")
        self.assertIn("¥5,000", page.text)
        self.assertIn("Record only", page.text)
        saved = self.client.post(
            "/accounts", data={"name": "My bank", "balance": "7500"}, follow_redirects=False
        )
        self.assertEqual(saved.status_code, 303)
        account_page = self.client.get(saved.headers["Location"])
        self.assertIn("My bank", account_page.text)
        self.assertIn("¥7,500", account_page.text)
        dashboard = self.client.get("/")
        self.assertIn("¥12,500", dashboard.text)
        self.assertIn("My bank", dashboard.text)

        with closing(database.connect_web_database(self.path)) as connection:
            bank_id = next(row[0] for row in database.get_web_accounts(connection) if row[1] == "My bank")
            self.assertEqual(database.get_recent_transactions(connection), [])
        self.assertEqual(self.expense(account_id=str(bank_id)).status_code, 303)
        self.assertIn("¥6,500", self.client.get("/accounts").text)
        self.assertIn("¥11,500", self.client.get("/").text)

    def test_rejects_invalid_and_duplicate_accounts(self):
        for name, balance, message in (
            ("  ", "0", "Enter an account name."),
            ("CASH", "123", "An account with this name already exists."),
            ("Wallet", "12.5", "Enter a starting balance in whole yen"),
        ):
            with self.subTest(name=name, balance=balance):
                response = self.client.post("/accounts", data={"name": name, "balance": balance})
                self.assertEqual(response.status_code, 422)
                self.assertIn(message, response.text)
        with closing(database.connect_web_database(self.path)) as connection:
            self.assertEqual(len(database.get_web_accounts(connection)), 2)

    def test_starting_balance_accepts_zero_and_negative_whole_yen(self):
        for name, balance in (("Wallet", "0"), ("Overdrawn bank", "-200")):
            response = self.client.post(
                "/accounts", data={"name": name, "balance": balance}, follow_redirects=False
            )
            self.assertEqual(response.status_code, 303)
        self.assertIn("−¥200", self.client.get("/accounts").text)
        self.assertIn("¥4,800", self.client.get("/").text)

    def test_flutter_api_uses_the_same_accounts_and_ledger(self):
        new_account = self.client.post("/api/accounts", json={"name": "Bank", "balance": "7500"})
        self.assertEqual(new_account.status_code, 204)
        data = self.client.get("/api/dashboard").json()
        self.assertEqual(data["balance"], "12500")
        bank = next(account for account in data["accounts"] if account["name"] == "Bank")
        for account_id in (bank["id"], str(self.record_only)):
            response = self.client.post("/api/expenses", json={
                "account_id": account_id, "amount": "1000", "date": "2026-12-01", "description": "Lunch",
            })
            self.assertEqual(response.status_code, 204)

        dashboard = self.client.get("/api/dashboard")
        self.assertEqual(dashboard.json()["balance"], "11500")
        self.assertEqual(len(dashboard.json()["transactions"]), 2)
        self.assertIn("¥11,500", self.client.get("/classic").text)
        invalid = self.client.post("/api/expenses", json={"amount": "2.50"})
        self.assertEqual(invalid.status_code, 422)
        self.assertIn("amount", invalid.json()["errors"])

    def test_flutter_build_is_the_default_browser_ui_when_present(self):
        bundle_path = self.path.parent / "web"
        bundle_path.mkdir()
        (bundle_path / "index.html").write_text("Flutter test shell", encoding="utf-8")
        with TestClient(create_app(self.path, flutter_directory=bundle_path)) as client:
            home = client.get("/", follow_redirects=False)
            self.assertEqual(home.headers["location"], "/app/")
            self.assertEqual(client.get(home.headers["location"]).text, "Flutter test shell")
            self.assertEqual(client.get("/accounts", follow_redirects=False).headers["location"], "/app/#accounts")
            self.assertEqual(client.get("/api/dashboard").json()["balance"], "5000")

    def test_flutter_edits_moves_deletes_and_restores_a_transaction(self):
        self.expense(description="Lunch")
        original = self.client.get("/api/dashboard").json()["transactions"][0]
        path = f'/api/transactions/{original["id"]}'
        fields = {"date": "2026-12-02", "description": "Dinner", "amount": "1500"}
        response = self.client.put(path, json=fields | {"account_id": str(self.cash)})
        self.assertEqual(response.status_code, 204)
        dashboard = self.client.get("/api/dashboard").json()
        self.assertEqual(dashboard["balance"], "3500")
        self.assertEqual(dashboard["transactions"][0]["description"], "Dinner")

        response = self.client.put(path, json=fields | {"account_id": str(self.record_only)})
        self.assertEqual(response.status_code, 204)
        self.assertEqual(self.client.get("/api/dashboard").json()["balance"], "5000")
        self.client.put(path, json=fields | {"account_id": str(self.cash)})
        self.assertEqual(self.client.delete(path).status_code, 204)
        dashboard = self.client.get("/api/dashboard?history=true").json()
        self.assertEqual(dashboard["balance"], "5000")
        self.assertEqual(dashboard["transactions"], [])
        self.assertEqual(self.client.delete(path).status_code, 404)
        self.assertEqual(self.client.put(path, json=fields).status_code, 404)

        trash = self.client.get("/api/dashboard?history=true&deleted=true").json()["transactions"]
        self.assertEqual(trash[0]["id"], original["id"])
        self.assertEqual(trash[0]["date"], "2026-12-02")
        self.assertEqual(self.client.post(f"{path}/restore").status_code, 204)
        self.assertEqual(self.client.get("/api/dashboard").json()["balance"], "3500")

    def test_flutter_transaction_history_includes_older_entries(self):
        for number in range(11):
            self.assertEqual(self.expense(description=str(number)).status_code, 303)
        recent = self.client.get("/api/dashboard").json()["transactions"]
        history = self.client.get("/api/dashboard?history=true").json()["transactions"]
        self.assertEqual(len(recent), 10)
        self.assertEqual(len(history), 11)
        self.assertEqual(history[-1]["description"], "0")
