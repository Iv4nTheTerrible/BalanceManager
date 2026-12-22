import importlib.util
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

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
            self.cash = database.get_web_accounts(connection)[0][0]
        self.client = TestClient(create_app(self.path, flutter_directory=None))
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def expense(self, **overrides):
        values = {"account_id": str(self.cash), "amount": "1000", "date": "2026-12-01"}
        return self.client.post("/expenses", data=values | overrides, follow_redirects=False)

    @patch("web_app.ledger_today", return_value="2026-12-18")
    def test_recurring_window_skip_edit_pause_resume_end(self, clock):
        fields = {"kind": "income", "due_date": "2026-12-17", "frequency": "day"}
        self.assertEqual(self.client.post("/api/upcoming", json=fields).status_code, 204)

        def items():
            return self.client.get("/api/upcoming").json()["items"]

        initial = items()
        self.assertEqual(len(initial), 32)
        self.assertEqual(initial[-1]["due_date"], "2027-01-17")
        self.assertEqual(items(), initial)
        schedule = "/api/recurring/" + initial[0]["schedule_uuid"]
        skip = "/api/upcoming/" + initial[1]["uuid"]
        self.assertEqual(self.client.post(skip + "/skip").status_code, 204)
        self.assertEqual(self.client.post(skip + "/confirm", json={}).status_code, 409)
        special = "/api/upcoming/" + initial[2]["uuid"]
        self.assertEqual(self.client.put(special, json={
            "kind": "income", "due_date": "2026-12-19", "description": "Special",
        }).status_code, 204)
        self.assertEqual(self.client.put(schedule, json=fields | {"description": "Edited"}).status_code, 204)
        self.assertEqual([i["description"] for i in items()[:3]], ["", "Special", "Edited"])
        self.assertEqual(items()[2]["uuid"], initial[3]["uuid"])
        self.assertEqual(self.client.post(schedule + "/pause").status_code, 204)
        clock.return_value = "2027-01-01"
        self.assertEqual(len(items()), 2)
        self.assertEqual(self.client.post(schedule + "/resume").status_code, 204)
        self.assertEqual(items()[2]["due_date"], "2027-01-01")
        clock.return_value = "2027-02-10"
        self.assertEqual(items()[-1]["due_date"], "2027-03-12")
        self.assertEqual(self.client.post(schedule + "/end").status_code, 204)
        self.assertEqual(items()[-1]["due_date"], "2027-02-09")
        self.assertEqual(self.client.get("/api/recurring").json()["schedules"][0]["status"], "ended")
        self.assertEqual(self.client.get("/api/dashboard").json()["balance"], "5000")

    @patch("web_app.ledger_today", return_value="2026-12-18")
    def test_repeat_limit_skips_count_pauses_do_not(self, clock):
        fields = {"kind": "expense", "due_date": "2026-12-18", "frequency": "week",
                  "interval": "2", "occurrence_limit": "3"}
        self.assertEqual(self.client.post("/api/upcoming", json=fields).status_code, 204)
        first = self.client.get("/api/upcoming").json()["items"][0]
        path = "/api/recurring/" + first["schedule_uuid"]
        self.client.post("/api/upcoming/" + first["uuid"] + "/skip")
        self.client.post(path + "/pause")
        clock.return_value = "2027-01-02"
        self.client.post(path + "/resume")
        items = self.client.get("/api/upcoming").json()["items"]
        self.assertEqual([i["due_date"] for i in items], ["2027-01-15", "2027-01-29"])

    @patch("web_app.ledger_today", return_value="2026-12-18")
    def test_calendar_bounds_and_repeat_validation(self, clock):
        fields = {"kind": "expense", "due_date": "2026-12-18"}
        for day in ("1899-12-31", "2037-01-01", "1000-05-11"):
            self.assertEqual(self.client.post("/api/upcoming", json=fields | {"due_date": day}).status_code, 422)
            self.assertEqual(self.expense(date=day).status_code, 422)
        for day in ("1900-01-01", "2036-12-31"):
            self.assertEqual(self.client.post("/api/upcoming", json=fields | {"due_date": day}).status_code, 204)
        for bad in ({"interval": "0"}, {"occurrence_limit": "-1"}, {"end_date": "2037-01-01"}):
            self.assertEqual(self.client.post("/api/upcoming", json=fields | {"frequency": "day"} | bad).status_code, 422)

    @patch("web_app.ledger_today", return_value="2026-12-18")
    def test_preview_applies_to_edited_occurrences_only(self, clock):
        fields = {"kind": "expense", "due_date": "2027-02-01"}
        self.client.post("/api/upcoming", json=fields)
        self.client.post("/api/upcoming", json=fields | {
            "frequency": "year", "due_date": "2026-12-19",
        })
        first = self.client.get("/api/upcoming").json()["items"][0]
        self.assertEqual(self.client.put("/api/upcoming/" + first["uuid"], json=fields).status_code, 204)
        items = self.client.get("/api/upcoming").json()["items"]
        self.assertEqual(len(items), 1)
        self.assertIsNone(items[0]["schedule_uuid"])
        clock.return_value = "2027-01-02"
        self.assertEqual(len(self.client.get("/api/upcoming").json()["items"]), 2)

    def transfer_accounts(self):
        for name, balance in (("Bank A", "10000"), ("Bank C", "0")):
            response = self.client.post("/api/accounts", json={"name": name, "balance": balance})
            self.assertEqual(response.status_code, 204)
        return [account["id"] for account in self.client.get("/api/dashboard").json()["accounts"]]

    def test_transfer_history_edit_and_trash(self):
        cash, bank, wallet = self.transfer_accounts()
        fields = {"kind": "transfer", "amount": "10000", "date": database.ledger_today(),
                  "account_id": bank, "destination_account_id": wallet}
        api = "/api/transactions"
        def check(balances, movement):
            dashboard = self.client.get("/api/dashboard").json()
            self.assertEqual(dashboard["balance"], "15000")
            self.assertEqual([int(a["balance"]) for a in dashboard["accounts"]], balances)
            self.assertEqual([t["movement"] for t in dashboard["transactions"]], [movement] if movement else [])
            self.assertEqual(self.client.get("/api/reports").json(), report)
            return dashboard["transactions"]

        report = self.client.get("/api/reports").json()
        self.assertEqual(self.client.post(api, json=fields).status_code, 204)
        row, = check([5000, 0, 10000], "Transfer")
        self.assertEqual(row["destination_account_name"], "Bank C")
        self.assertEqual(self.client.get("/api/dashboard?history=true").json()["transactions"], [row])
        path = api + "/" + row["id"]
        revised = fields | {"amount": "1000", "destination_account_id": cash, "description": "ATM",
                            "date": "2025-01-01"}
        self.assertEqual(self.client.put(path, json=revised).status_code, 204)
        updated, = check([6000, 9000, 0], "Withdraw")
        self.assertEqual((updated["uuid"], updated["date"]), (row["uuid"], "2025-01-01"))
        self.assertEqual(self.client.put(path, json=revised | {
            "account_id": cash, "destination_account_id": bank,
        }).status_code, 204)
        check([4000, 11000, 0], "Deposit")
        self.assertEqual(self.client.delete(path).status_code, 204)
        check([5000, 10000, 0], None)
        self.assertEqual(self.client.post(path + "/restore").status_code, 204)
        check([4000, 11000, 0], "Deposit")
        self.client.delete(path)
        self.assertEqual(self.client.delete(path + "/permanent").status_code, 204)
        check([5000, 10000, 0], None)
        self.assertEqual(self.client.post(path + "/restore").status_code, 404)
        with closing(database.connect_web_database(self.path)) as db:
            self.assertEqual(db.execute("SELECT uuid FROM purged_transactions").fetchone()[0], row["uuid"])

    def test_block_overdraw_on_transfer_and_reversal(self):
        cash, bank, wallet = self.transfer_accounts()
        api = "/api/transactions"
        fields = {"kind": "transfer", "amount": "10000", "date": database.ledger_today(),
                  "account_id": bank, "destination_account_id": wallet}
        for invalid in ({"amount": "0"}, {"amount": "10001"}, {"amount": "0.5"}, {"date": "1800-01-01"},
                        {"account_id": ""}, {"destination_account_id": None}, {"destination_account_id": bank},
                        {"destination_account_id": "99999"}):
            self.assertEqual(self.client.post(api, json=fields | invalid).status_code, 422)
        self.assertEqual(self.client.post(api, json=fields).status_code, 204)
        path = api + "/" + self.client.get("/api/dashboard").json()["transactions"][0]["id"]
        self.client.delete(path)
        self.expense(account_id=bank)
        self.assertEqual(self.client.post(path + "/restore").status_code, 409)
        expense = self.client.get("/api/dashboard").json()["transactions"][0]
        self.client.delete(api + "/" + expense["id"])
        self.assertEqual(self.client.post(path + "/restore").status_code, 204)
        self.expense(account_id=wallet)
        before = self.client.get("/api/dashboard").json()
        self.assertIn("Bank C", self.client.delete(path).json()["detail"])
        self.assertEqual(self.client.put(path, json=fields | {"amount": "500"}).status_code, 422)
        self.assertEqual(self.client.get("/api/dashboard").json(), before)
        self.assertEqual(self.client.put(path, json=fields | {"amount": "9000"}).status_code, 204)

    def test_account_edit_classification_and_cash_protection(self):
        cash, bank, wallet = self.transfer_accounts()
        accounts = "/api/accounts/"
        with closing(database.connect_web_database(self.path)) as db, db:
            db.execute("UPDATE accounts SET needs_review=1 WHERE is_cash=0")
        self.assertEqual(self.client.post(accounts + "classify", json={bank: "bank"}).status_code, 204)
        rows = self.client.get("/api/dashboard").json()["accounts"]
        self.assertEqual([a["category"] for a in rows], ["cash", "bank", "other"])
        self.assertFalse(any(a["needs_review"] for a in rows))
        self.assertEqual(self.client.post(accounts + "classify", json={bank: "wallet"}).status_code, 409)
        self.assertEqual(self.client.put(accounts + cash, json={"name":"Pocket"}).status_code, 204)
        self.assertEqual(self.client.put(accounts + cash, json={"name":"Pocket","category":"bank"}).status_code, 409)
        self.assertEqual(self.client.put(accounts + wallet, json={"name":"pocket"}).status_code, 409)
        edit = {"name": "Reserve", "category": "savings", "description": "Rainy day"}
        self.assertEqual(self.client.put(accounts + bank, json=edit).status_code, 204)
        updated = self.client.get("/api/dashboard").json()["accounts"][1]
        self.assertEqual([updated[k] for k in edit], list(edit.values()))
        self.assertEqual(updated["uuid"], rows[1]["uuid"])
        self.assertEqual(self.client.post(accounts + cash + "/status", json={
            "active": False, "expected_balance": "5000", "expected_total": "15000",
        }).status_code, 409)

    @patch("database.ledger_today", return_value="2026-12-18")
    @patch("web_app.ledger_today", return_value="2026-12-18")
    def test_permanent_adjustments_and_warning(self, api_clock, db_clock):
        path = f"/api/accounts/{self.cash}/adjust"
        fields = {"reason":"Recount", "actual_balance":"4500", "expected_balance":"5000"}
        self.assertEqual(self.client.post(path, json=fields | {"date":"2026-01-01"}).status_code, 422)
        self.assertEqual(self.client.post(path, json=fields | {"reason":" "}).status_code, 409)
        self.assertEqual(self.client.post(path, json=fields).status_code, 204)
        self.assertEqual(self.client.post(path, json=fields).status_code, 409)
        row = self.client.get("/api/dashboard").json()["transactions"][0]
        self.assertEqual((row["date"], row["amount"], row["adjustment_before"]), ("2026-12-18","-500","5000"))
        tx = "/api/transactions/" + row["id"]
        self.assertEqual(self.client.delete(tx).status_code, 409)
        self.assertEqual(self.client.put(tx, json={"amount":"50"}).status_code, 409)
        self.assertEqual(self.client.post(path, json=fields | {
            "expected_balance":"4500", "actual_balance":"4700", "reason":"Correction",
        }).status_code, 204)
        totals = self.client.get("/api/reports").json()["totals"]
        self.assertEqual((totals["adjustments"],totals["net"]),("-300","0"))
        out = {"kind":"expense","account_id":str(self.cash),"amount":"500","date":"2026-12-17"}
        warning = self.client.post("/api/transactions",json=out)
        self.assertIn("warning",warning.json()["errors"])
        self.assertEqual(self.client.get("/api/dashboard").json()["balance"],"4700")
        self.assertEqual(self.client.post("/api/transactions",json=out | {"acknowledge":True}).status_code,204)
        self.assertEqual(self.client.get("/api/dashboard").json()["balance"],"4200")

    def test_deactivation_locks_transfers_and_clears_pending_defaults(self):
        cash, bank, wallet = self.transfer_accounts()
        fields = {"kind":"transfer","account_id":cash,"destination_account_id":bank,
                  "amount":"500","date":database.ledger_today()}
        for _ in range(2):
            self.assertEqual(self.client.post("/api/transactions",json=fields).status_code,204)
        a,b = ["/api/transactions/"+r["id"] for r in self.client.get("/api/dashboard").json()["transactions"]]
        self.client.delete(b)
        upcoming = {"kind":"expense","account_id":bank,"due_date":database.ledger_today(),"frequency":"week"}
        self.client.post("/api/upcoming",json=upcoming)
        path = f"/api/accounts/{bank}/status"
        values = {"active":False,"expected_balance":"10500","expected_total":"15000"}
        self.assertEqual(self.client.post(path,json=values).status_code,204)
        data=self.client.get("/api/dashboard?history=true&include_trash=true").json()
        self.assertEqual(data["balance"],"4500")
        self.assertEqual(len(data["transactions"]),2)
        self.assertTrue(all(t["locked"] for t in data["transactions"]))
        self.assertEqual(self.client.delete(a).status_code,409)
        self.assertEqual(self.client.put(a,json=fields | {"destination_account_id":wallet}).status_code,409)
        self.assertEqual(self.client.post(b+"/restore").status_code,409)
        self.assertEqual(self.client.delete(b+"/permanent").status_code,409)
        with closing(database.connect_web_database(self.path)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM purged_transactions").fetchone()[0], 0)
        self.assertEqual(self.client.post("/api/transactions",json=fields).status_code,422)
        data=self.client.get("/api/upcoming").json()
        self.assertTrue(data["items"])
        self.assertTrue(all(i["account_id"] is None for i in data["items"]+data["schedules"]))
        self.assertNotIn(bank,[r["id"] for r in data["accounts"]])
        self.assertEqual(self.client.post(path,json=values | {"active":True,"expected_total":"4500"}).status_code,204)
        self.assertEqual(self.client.post(b+"/restore").status_code,204)
        self.assertIsNone(self.client.get("/api/upcoming").json()["schedules"][0]["account_id"])

    def test_empty_dashboard_and_default_date(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("¥5,000", response.text)
        self.assertIn("No transactions yet.", response.text)
        self.assertIn(f'value="{database.ledger_today()}"', response.text)
        self.assertNotIn("Payments for others", response.text)
        self.assertEqual(self.client.get("/static/balance.css").status_code, 200)

    def test_classic_dashboard_saves_and_refreshes_an_expense(self):
        cash = self.expense(description="Lunch")
        self.assertEqual(cash.status_code, 303)
        response = self.client.get(cash.headers["Location"])
        self.assertIn("¥4,000", response.text)
        self.assertIn("Lunch", response.text)
        self.assertIn("−¥1,000", response.text)

        refreshed = self.client.get(cash.headers["Location"])
        self.assertIn("¥4,000", refreshed.text)
        with closing(database.connect_web_database(self.path)) as connection:
            self.assertEqual(len(database.get_recent_transactions(connection)), 1)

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
        self.assertNotIn("Payments for others", page.text)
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
            self.assertEqual(len(database.get_web_accounts(connection)), 1)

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
        response = self.client.post("/api/expenses", json={
            "account_id": bank["id"], "amount": "1000", "date": "2026-12-01", "description": "Lunch",
        })
        self.assertEqual(response.status_code, 204)

        dashboard = self.client.get("/api/dashboard")
        self.assertEqual(dashboard.json()["balance"], "11500")
        self.assertEqual(len(dashboard.json()["transactions"]), 1)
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
            for url in ("/app/", "/app/index.html"):
                shell = client.get(url)
                self.assertEqual(shell.text, "Flutter test shell")
                self.assertEqual(shell.headers["cache-control"], "no-store")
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

        self.client.post("/api/accounts", json={"name": "Bank", "balance": "0"})
        bank = self.client.get("/api/dashboard").json()["accounts"][-1]["id"]
        response = self.client.put(path, json=fields | {"account_id": bank})
        self.assertEqual(response.status_code, 204)
        moved = self.client.get("/api/dashboard").json()
        self.assertEqual(moved["balance"], "3500")
        self.assertEqual(moved["transactions"][0]["account_id"], bank)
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

    def test_flutter_adds_in_and_out_transactions(self):
        fields = {"account_id": str(self.cash), "amount": "600", "date": "2026-12-02"}
        cases = (
            ("income", self.cash, "5600"),
            ("expense", self.cash, "5000"),
        )
        for kind, account, total in cases:
            with self.subTest(kind=kind, account=account):
                response = self.client.post(
                    "/api/transactions", json=fields | {"kind": kind, "account_id": str(account)}
                )
                self.assertEqual(response.status_code, 204)
                dashboard = self.client.get("/api/dashboard").json()
                self.assertEqual(dashboard["balance"], total)
                self.assertEqual(dashboard["transactions"][0]["kind"], kind)

        invalid = self.client.post("/api/transactions", json=fields | {"kind": "transfer"})
        self.assertEqual(invalid.status_code, 422)
        dashboard = self.client.get("/api/dashboard").json()
        self.assertEqual(len(dashboard["transactions"]), 2)
        self.assertEqual(dashboard["balance"], "5000")

    def test_payment_for_others_appears_in_recent_transactions_and_history(self):
        fields = {"kind": "for_others", "amount": "600", "date": "2026-12-02", "description": "For Sam"}
        linked = self.client.post("/api/transactions", json=fields | {"account_id": str(self.cash)})
        self.assertEqual(linked.status_code, 422)
        saved = self.client.post("/api/transactions", json=fields)
        self.assertEqual(saved.status_code, 204)
        dashboard = self.client.get("/api/dashboard").json()
        self.assertEqual(dashboard["balance"], "5000")
        self.assertEqual([account["name"] for account in dashboard["accounts"]], ["Cash"])
        payment = self.client.get("/api/dashboard?history=true").json()["transactions"][0]
        self.assertEqual((payment["kind"], payment["account_id"], payment["account_name"]), ("for_others", None, None))
        self.assertEqual(dashboard["transactions"], [payment])
        classic = self.client.get("/classic").text
        self.assertIn('>¥600</td>', classic)
        self.assertIn('>Others</td>', classic)

        path = f'/api/transactions/{payment["id"]}'
        edited = self.client.put(path, json=fields | {"amount": "800", "account_id": None})
        self.assertEqual(edited.status_code, 204)
        self.assertEqual(self.client.delete(path).status_code, 204)
        trashed = self.client.get("/api/dashboard?history=true&deleted=true").json()
        self.assertEqual(trashed["transactions"][0]["amount"], "800")
        self.assertEqual(trashed["balance"], "5000")
        self.assertEqual(self.client.post(f"{path}/restore").status_code, 204)
        self.assertEqual(self.client.get("/api/dashboard?history=true").json()["balance"], "5000")

    def test_permanent_delete_endpoint_accepts_only_trashed_entries(self):
        self.expense(description="Lunch")
        dashboard = self.client.get("/api/dashboard").json()
        self.assertEqual(len(dashboard["accounts"][0]["uuid"]), 36)
        transaction = dashboard["transactions"][0]
        path = f'/api/transactions/{transaction["id"]}'
        self.assertEqual(self.client.delete(f"{path}/permanent").status_code, 404)
        self.assertEqual(self.client.get("/api/dashboard").json()["balance"], "4000")
        self.assertEqual(self.client.delete(path).status_code, 204)
        trashed = self.client.get("/api/dashboard?history=true&deleted=true").json()
        self.assertEqual(trashed["transactions"][0]["uuid"], transaction["uuid"])
        self.assertEqual(self.client.delete(f"{path}/permanent").status_code, 204)
        self.assertEqual(self.client.post(f"{path}/restore").status_code, 404)
        self.assertEqual(self.client.delete(f"{path}/permanent").status_code, 404)
        self.assertEqual(self.client.get("/api/dashboard?history=true&deleted=true").json()["transactions"], [])
        self.assertEqual(self.client.get("/api/dashboard").json()["balance"], "5000")

    @patch("database.ledger_today", return_value="2026-12-15")
    def test_correction_updates_both_months_and_years(self, clock):
        with closing(database.connect_web_database(self.path)) as connection, connection:
            connection.execute("UPDATE accounts SET opening_date = '2025-10-01'")
        fields = {"kind": "income", "account_id": str(self.cash), "amount": "2500", "date": "2025-12-31"}
        self.assertEqual(self.client.post("/api/transactions", json=fields).status_code, 204)
        transaction = self.client.get("/api/dashboard").json()["transactions"][0]
        path = f'/api/transactions/{transaction["id"]}'

        def income(period):
            return self.client.get(f"/api/reports?{period}").json()["totals"]["inflow"]

        self.assertEqual(income("year=2025&month=12"), "2500")
        self.assertEqual(income("year=2025"), "2500")
        update = self.client.put(path, json=fields | {"date": "2026-01-01"})
        self.assertEqual(update.status_code, 204)
        self.assertEqual(income("year=2025&month=12"), "0")
        self.assertEqual(income("year=2025"), "0")
        self.assertEqual(income("year=2026&month=1"), "2500")
        annual = self.client.get("/api/reports?year=2026").json()
        self.assertEqual(annual["closing_balance"], "7500")
        self.assertEqual(annual["months"][0]["totals"]["inflow"], "2500")
        self.assertEqual(self.client.delete(path).status_code, 204)
        self.assertEqual(income("year=2026"), "0")
        self.assertEqual(self.client.post(f"{path}/restore").status_code, 204)
        self.assertEqual(income("year=2026"), "2500")

    @patch("database.ledger_today", return_value="2026-12-15")
    def test_report_calculates_openings_and_excludes_nonreportable_entries(self, clock):
        with closing(database.connect_web_database(self.path)) as connection, connection:
            connection.execute("UPDATE accounts SET opening_date = '2026-11-25', opening_inferred = 1")
            database.insert_account(connection, "Wallet", 1000)
            database.insert_transaction(connection, "income", 500, "Pay", "2026/12/02 10:00", self.cash)
            database.insert_transaction(connection, "expense", 200, "Lunch", "2026-12-10", self.cash)
            database.insert_transaction(connection, "income", 700, "Later", "2026-12-20", self.cash)
            database.insert_transaction(connection, "income", 100, "Unknown", "?", self.cash)
            database.insert_transaction(connection, "for_others", 900, "Other", "2026-12-04")
            trashed = database.insert_transaction(connection, "expense", 300, "Trash", "2026-12-04", self.cash)
            database.delete_transaction_by_id(connection, trashed)
        response = self.client.get("/api/reports")
        self.assertEqual(response.status_code, 200)
        report = response.json()
        self.assertEqual(report["opening_balance"], "5000")
        self.assertEqual(report["closing_balance"], "6300")
        self.assertEqual(report["totals"], {"inflow": "500", "outflow": "200", "opened": "1000", "net": "300",
                                           "adjustments": "0", "status_change": "0"})
        self.assertEqual(report["through"], "2026-12-15")
        self.assertTrue(report["in_progress"])
        self.assertTrue(report["has_inferred_openings"])
        self.assertEqual(report["undated_count"], 1)

    @patch("database.ledger_today", return_value="2026-07-12")
    def test_report_bounds_and_empty_periods(self, clock):
        annual = self.client.get("/api/reports?year=2026").json()
        self.assertEqual([row["month"] for row in annual["months"]], list(range(1, 8)))
        self.assertEqual(self.client.get("/api/reports?year=2026&month=8").status_code, 422)
        self.assertEqual(self.client.get("/api/reports?year=2025&month=13").status_code, 422)
        empty = self.client.get("/api/reports?year=2025&month=1").json()
        self.assertFalse(empty["in_progress"])
        self.assertEqual(empty["closing_balance"], "0")

    @patch("database.ledger_today", return_value="2026-12-18")
    @patch("web_app.ledger_today", return_value="2026-12-18")
    def test_upcoming_unknown_amount_and_blank_actual_date(self, api_clock, report_clock):
        self.assertEqual(self.client.post("/api/upcoming", json={
            "kind": "income", "due_date": "2026-12-20", "description": "Refund",
        }).status_code, 204)
        item = self.client.get("/api/upcoming").json()["items"][0]
        self.assertIsNone(item["expected_amount"])
        self.assertIsNone(item["account_id"])
        self.assertEqual(self.client.get("/api/dashboard").json()["balance"], "5000")
        self.assertEqual(self.client.get("/api/reports?year=2026&month=12").json()["totals"]["inflow"], "0")
        confirm = f'/api/upcoming/{item["uuid"]}/confirm'
        self.assertEqual(self.client.post(confirm, json={"account_id": str(self.cash)}).status_code, 422)
        fields = {"amount": "1200", "account_id": str(self.cash), "actual_date": ""}
        posted = self.client.post(confirm, json=fields)
        self.assertEqual(posted.status_code, 200)
        self.assertEqual(self.client.post(confirm, json=fields).json(), posted.json())
        ledger = self.client.get("/api/dashboard").json()
        self.assertEqual(ledger["balance"], "6200")
        self.assertEqual(len(ledger["transactions"]), 1)
        self.assertEqual(ledger["transactions"][0]["date"], "2026-12-18")
        self.assertEqual(self.client.get("/api/reports?year=2026&month=12").json()["totals"]["inflow"], "1200")

    @patch("database.ledger_today", return_value="2026-12-18")
    @patch("web_app.ledger_today", return_value="2026-12-18")
    def test_upcoming_backdate_and_trash_lifecycle(self, api_clock, report_clock):
        self.check_upcoming_lifecycle({})

    @patch("database.ledger_today", return_value="2026-12-18")
    @patch("web_app.ledger_today", return_value="2026-12-18")
    def test_recurring_trash_lifecycle(self, api_clock, report_clock):
        self.check_upcoming_lifecycle({"frequency": "month", "end_date": "2026-12-19"})

    def check_upcoming_lifecycle(self, settings):
        fields = {"kind": "expense", "due_date": "2026-12-19", "expected_amount": "900"} | settings
        self.assertEqual(self.client.post("/api/upcoming", json=fields).status_code, 204)
        item = self.client.get("/api/upcoming").json()["items"][0]
        path = f'/api/upcoming/{item["uuid"]}'
        self.assertEqual(self.client.put(path, json={"kind": "expense", "due_date": "2026-12-15"}).status_code, 204)
        confirm = {"amount": "750", "actual_date": "2026-11-30", "account_id": str(self.cash)}
        self.assertEqual(self.client.post(path + "/confirm", json=confirm | {"actual_date": "2026-12-19"}).status_code, 422)
        self.assertEqual(self.client.post(path + "/confirm", json=confirm).status_code, 200)
        report = self.client.get("/api/reports?year=2026&month=11").json()
        self.assertEqual(report["totals"]["outflow"], "750")
        transaction = self.client.get("/api/dashboard").json()["transactions"][0]
        transaction_path = f'/api/transactions/{transaction["id"]}'
        self.assertEqual(self.client.delete(transaction_path).status_code, 204)
        self.assertEqual(self.client.get("/api/upcoming").json()["items"][0]["transaction_status"], "trash")
        self.assertEqual(self.client.post(transaction_path + "/restore").status_code, 204)
        self.assertEqual(self.client.get("/api/upcoming").json()["items"][0]["transaction_status"], "active")
        self.assertEqual(self.client.delete(transaction_path).status_code, 204)
        self.assertEqual(self.client.delete(transaction_path + "/permanent").status_code, 204)
        result = self.client.get("/api/upcoming").json()["items"][0]
        self.assertEqual((result["status"], result["transaction_status"], result["actual_amount"]), ("confirmed", "deleted", None))
        self.assertEqual(self.client.post(path + "/confirm", json=confirm).json()["transaction_uuid"], transaction["uuid"])
        self.assertEqual(self.client.get("/api/dashboard").json()["balance"], "5000")

    def test_upcoming_due_date_order_and_cancellation(self):
        fields = {"kind": "expense", "due_date": "2026-12-19"}
        self.assertEqual(self.client.post("/api/upcoming", json=fields | {"expected_amount": "0"}).status_code, 422)
        self.assertEqual(self.client.post("/api/upcoming", json=fields).status_code, 204)
        self.assertEqual(self.client.post("/api/upcoming", json={"kind": "expense", "due_date": "2026-12-15"}).status_code, 204)
        items = self.client.get("/api/upcoming").json()["items"]
        self.assertEqual([item["due_date"] for item in items], ["2026-12-15", "2026-12-19"])
        path = f'/api/upcoming/{items[0]["uuid"]}'
        self.assertEqual(self.client.post(path + "/cancel").status_code, 204)
        self.assertEqual(self.client.post(path + "/confirm", json={}).status_code, 409)
        self.assertEqual(self.client.get("/api/upcoming").json()["items"], items[1:])


class ExhibitTests(unittest.TestCase):
    @patch("web_app.ledger_today", return_value="2026-12-22")
    @patch("database.ledger_today", return_value="2026-12-22")
    def test_demo_average_windows(self, database_clock, api_clock):
        from demo import demo_ledger

        with demo_ledger() as path, TestClient(create_app(path, demo=True)) as client:
            def averages(period):
                return client.get("/api/reports/averages", params={"period": period}).json()

            results = [averages(period) for period in ("30d", "3", "6", "12", "all")]
            self.assertEqual(results[0]["total"], "12900")
            self.assertEqual(results[-1]["total"], "378000")
            for field in ("daily", "weekly", "monthly"):
                self.assertEqual(len({r[field] for r in results}), 5)
            with closing(database.connect_web_database(path)) as db:
                cash = database.get_web_accounts(db)[0][0]
                database.insert_transaction(db, "expense", 900, "昼食", database.ledger_today(), cash)
            self.assertEqual(int(averages("30d")["daily"]), int(results[0]["daily"]) + 30)

    def test_demo_phone_bill(self):
        from demo import demo_ledger

        with demo_ledger() as path, TestClient(create_app(path, demo=True)) as client:
            item, = client.get("/api/upcoming").json()["items"]
            self.assertEqual(item["description"], "携帯料金")
            result = client.post(f'/api/upcoming/{item["uuid"]}/confirm', json={
                "amount": str(item["expected_amount"]), "account_id": str(item["account_id"]),
            })
            self.assertEqual(result.status_code, 200)
            self.assertEqual(client.get("/api/dashboard").json()["balance"], "24000")

    def test_demo_restarts_with_panel_values(self):
        from demo import demo_ledger

        for _ in range(2):
            with demo_ledger() as path:
                with TestClient(create_app(path, demo=True)) as client:
                    dashboard = client.get("/api/dashboard").json()
                    self.assertTrue(dashboard["demo"])
                    self.assertEqual(dashboard["balance"], "27000")
                    with closing(database.connect_web_database(path)) as db:
                        cash = database.get_web_accounts(db)[0][0]
                        database.insert_transaction(db, "expense", 500, "昼食", database.ledger_today(), cash)
                    report = client.get("/api/reports").json()
                    self.assertEqual(report["totals"]["outflow"], "3500")
                    self.assertEqual(report["spending_by_memo"], [
                        {"memo": "書籍", "amount": "1800"},
                        {"memo": "昼食", "amount": "1300"},
                        {"memo": "電車代", "amount": "400"},
                    ])
            self.assertFalse(path.exists())

    @patch("database.ledger_today", return_value="2026-12-18")
    def test_period_expenses_only_and_remainder(self, clock):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "test.db"
            database.initialize_web_database(30000, path)
            with closing(database.connect_web_database(path)) as db:
                cash = database.get_web_accounts(db)[0][0]
                database.insert_account(db, "Bank", 0)
                bank = next(row[0] for row in database.get_web_accounts(db) if row[0] != cash)
                today = database.ledger_today()
                database.insert_transaction(db, "transfer", 500, "", today, cash, bank)
                database.insert_transaction(db, "income", 700, "", today, cash)
                deleted = database.insert_transaction(db, "expense", 100, "", today, cash)
                database.delete_transaction_by_id(db, deleted)
                database.insert_transaction(db, "expense", 50, "", "2026-11-12", cash)
                for i in range(1, 8):
                    database.insert_transaction(db, "expense", i, str(i), today, cash)
            with TestClient(create_app(path)) as client:
                rows = client.get("/api/reports?year=2026&month=12").json()["spending_by_memo"]
                self.assertEqual(rows[-1], {"memo": None, "amount": "3"})
                self.assertEqual(sum(int(row["amount"]) for row in rows), 28)
                annual = client.get("/api/reports?year=2026").json()
                self.assertEqual(sum(int(row["amount"]) for row in annual["spending_by_memo"]), 78)
