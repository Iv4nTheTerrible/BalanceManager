"""Savings integration tests use disposable SQLite ledgers only."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import sqlite3
import unittest

import database as db
import goal_reports
import savings
import recurrence


class GoalTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "test.db"
        self.today = db.ledger_today()
        db.initialize_web_database(10000, self.path)
        self.conn = db.connect_web_database(self.path)
        self.addCleanup(self.conn.close)
        db.insert_account(self.conn, "Bank", 20000)

    def confirm(self, call):
        with self.assertRaises(savings.Review) as preview:
            call(None)
        return call(preview.exception.data["token"])

    def change(self, action, key, data, token):
        with self.conn:
            self.conn.execute("BEGIN IMMEDIATE")
            return savings.change(self.conn, self.today, action, key, data, token)

    def goal(self, target=15000, accounts=("1", "2"), name="Laptop", deadline=None):
        return self.confirm(
            lambda token: self.change(
                "create",
                None,
                dict(name=name, target=target, accounts=accounts, deadline=deadline),
                token,
            )
        )

    def saved(self):
        return [g["saved"] for g in savings.dashboard(self.conn, self.today)["goals"]]

    def test_v9_upgrade_twice(self):
        c = self.conn
        db.insert_transaction(c, "expense", 200, "Test", self.today, 1)
        db.delete_transaction_by_id(c, 1)
        db.save_upcoming_item(c, ("income", self.today, None, "Work", 2))

        def records(conn):
            return [
                conn.execute("SELECT * FROM " + t).fetchall()
                for t in ("accounts", "transactions", "upcoming_items")
            ]

        before = records(c)
        with c:
            for t in (
                "payment_groups",
                "savings_effects",
                "payment_requests",
                "savings_events",
                "goal_links",
                "spending_buffers",
                "goals",
            ):
                c.execute("DROP TABLE " + t)
            c.execute("PRAGMA user_version=9")
        for _ in range(2):
            with closing(db.connect_web_database(self.path)) as other:
                self.assertEqual(records(other), before)
                self.assertEqual(other.execute("PRAGMA foreign_key_check").fetchall(), [])
                self.assertEqual(other.execute("PRAGMA user_version").fetchone()[0], 10)

    def test_order_buffers_and_unlink(self):
        uid = self.goal(accounts=["2", "1"])
        goal = savings.dashboard(self.conn, self.today)["goals"][0]
        self.assertEqual([a["amount"] for a in goal["accounts"]], ["15000", "0"])
        other = self.goal(30000, name="Trip")
        self.assertEqual(self.saved(), ["15000", "15000"])
        for mode, value, expected in [
            ("percent", "33", ["8400", "15000"]),
            ("fixed", "20000", ["0", "10000"]),
            ("none", "0", ["0", "30000"]),
        ]:
            self.confirm(
                lambda token: self.change(
                    "account", "2", dict(mode=mode, value=value, goals=[other, uid]), token
                )
            )
            self.assertEqual(self.saved(), expected)
        self.confirm(
            lambda token: db.set_account_active(
                self.conn, 2, False, 20000, 30000, funding={"token": token}
            )
        )
        self.assertEqual(sum(map(int, self.saved())), 10000)
        db.set_account_active(self.conn, 2, True, 20000, 10000)
        self.assertEqual(sum(map(int, self.saved())), 10000)
        self.assertEqual(db.get_total_balance(self.conn), 30000)

    def test_percentage_refills_first_and_future_order(self):
        first = self.goal(10000, ["1"])
        second = self.goal(15000, ["1"], "Next")
        self.confirm(
            lambda t: self.change(
                "account", "1", dict(mode="percent", value="20", goals=[first, second]), t
            )
        )
        self.assertEqual(self.saved(), ["8000", "0"])
        db.insert_transaction(self.conn, "expense", 1000, "", self.today, 1)
        self.confirm(
            lambda t: self.change(
                "account", "1", dict(mode="percent", value="20", goals=[second, first]), t
            )
        )
        self.assertEqual(self.saved(), ["8000", "0"])
        db.insert_transaction(self.conn, "income", 2000, "", self.today, 1)
        self.assertEqual(self.saved(), ["8000", "800"])

    def test_historical_pace_and_future_occurrences(self):
        self.today = "2026-09-01"
        self.goal(16000, ["1"], deadline="2027-05-01")
        c = self.conn
        db.insert_transaction(c, "income", 3000, "", "2026-10-01", 1)
        db.save_upcoming_item(c, ("income", "2026-12-17", None, "Unrelated", 2))
        recurrence.change(
            c,
            "2026-12-01",
            "create",
            values=("income", "2027-01-31", 1000, "Pay", 1, "month", 1, None, 3),
        )
        before = c.total_changes
        f = savings.dashboard(c, "2026-12-01")["goals"][0]["forecast"]
        self.assertEqual(before, c.total_changes)
        self.assertIn("3 mo", f["history"])
        self.assertIn("On track", f["history"])
        self.assertIn("2027-03-31", f["upcoming"])

    def test_cancel_and_rollback(self):
        uid = self.goal()
        with self.assertRaises(savings.Conflict):
            self.change(
                "edit", uid, dict(name="Trip", accounts=["1", "1"], target=1000, deadline=None), None
            )
        with self.assertRaises(savings.Review):
            self.change("complete", uid, {}, None)
        self.assertEqual(self.saved(), ["15000"])
        self.assertEqual(db.get_total_balance(self.conn), 30000)
        with self.assertRaises(sqlite3.IntegrityError), self.conn:
            self.conn.execute('UPDATE goals SET uuid="new"')

    def test_concurrent_income_caps(self):
        self.goal(10500, ["1"])

        def add(_):
            with closing(db.connect_web_database(self.path)) as c:
                db.insert_transaction(c, "income", 400, "", self.today, 1)

        with ThreadPoolExecutor(2) as pool:
            list(pool.map(add, range(2)))
        self.assertEqual(self.saved(), ["10500"])
        self.assertEqual(db.get_total_balance(self.conn), 30800)

    def test_chosen_release_and_refill(self):
        self.goal(7000, ["1"])
        self.goal(5000, ["1"], "Trip")
        c = self.conn
        link = c.execute("SELECT uuid FROM goal_links WHERE goal=1").fetchone()[0]

        def pay(token):
            return db.insert_transaction(
                c,
                "expense",
                1200,
                "Tea",
                self.today,
                1,
                funding={"mode": "single", "releases": {link: "1200"}, "token": token},
            )

        tx = self.confirm(pay)
        self.assertEqual(self.saved(), ["5800", "3000"])
        db.insert_transaction(c, "income", 200, "Gift", self.today, 1)
        self.assertEqual(self.saved(), ["6000", "3000"])
        with self.assertRaises(savings.Conflict):
            db.delete_transaction_by_id(c, tx)
        self.assertEqual(self.saved(), ["6000", "3000"])

    def test_purchase_completion_reverse_and_restore(self):
        uid = self.goal(10000, ["1"])
        c = self.conn
        link = c.execute("SELECT uuid FROM goal_links").fetchone()[0]
        tx = self.confirm(
            lambda token: db.insert_transaction(
                c,
                "expense",
                8000,
                "Laptop",
                self.today,
                1,
                funding={"mode": "single", "releases": {link: "8000"}, "complete": uid, "token": token},
            )
        )
        self.assertEqual(self.saved(), ["10000"])
        for op, status in [
            (db.delete_transaction_by_id, None),
            (db.restore_transaction_by_id, self.today),
        ]:
            self.confirm(lambda token: op(c, tx, funding={"token": token}))
            self.assertEqual(c.execute("SELECT completed FROM goals").fetchone()[0], status)
        self.assertEqual(db.get_total_balance(c), 22000)

    def test_read_only_projection_and_limits(self):
        today = "2028-01-31"
        self.today = today
        self.goal(12000, ["1"], deadline="2028-03-31")
        c = self.conn
        recurrence.change(
            c, today, "create", values=("income", today, 1000, "Pay", 1, "month", 1, None, 2)
        )
        before = c.total_changes
        estimate = savings.dashboard(c, today)["goals"][0]["forecast"]
        self.assertIn("2028-02-29", estimate["upcoming"])
        self.assertEqual(c.total_changes, before)
        c.execute("UPDATE upcoming_items SET status='skipped' WHERE due_date=?", (today,))
        self.assertIn("Behind", savings.dashboard(c, today)["goals"][0]["forecast"]["upcoming"])
        c.rollback()
        db.save_upcoming_item(c, ("expense", today, None, "Unknown", 1))
        self.assertIn("unknown", savings.dashboard(c, today)["goals"][0]["forecast"]["upcoming"])

    def test_expense_averages(self):
        c = self.conn
        for kind, amount, when, account, dest in [
            ("expense", 100, "2024-02-28", 1, None),
            ("expense", 500, "2024-03-01", 1, None),
            ("for_others", 300, "2024-02-28", None, None),
            ("transfer", 100, "2024-02-28", 1, 2),
            ("expense", 400, "2024-03-02", 1, None),
        ]:
            db.insert_transaction(c, kind, amount, "", when, account, dest)
        for period in ["30d", "3", "6", "12", "all"]:
            r = goal_reports.averages(c, "2024-03-01", period)
            self.assertEqual(
                [r[k] for k in ("days", "daily", "weekly", "monthly")], [3, "200", "1400", "6000"]
            )
        db.delete_transaction_by_id(c, 2)
        self.assertEqual(goal_reports.averages(c, "2024-03-01", "all")["total"], "100")
        db.restore_transaction_by_id(c, 2)
        self.assertEqual(goal_reports.averages(c, "2024-03-01", "all")["total"], "600")


class GoalApiTests(unittest.TestCase):
    def setUp(self):
        try:
            from fastapi.testclient import TestClient
            from web_app import create_app
        except ImportError:
            self.skipTest("Install web dependencies")
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "test.db"
        db.initialize_web_database(10000, path)
        self.c = db.connect_web_database(path)
        self.addCleanup(self.c.close)
        db.insert_account(self.c, "Bank", 30000)
        self.client = TestClient(create_app(path, None))
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def commit(self, method, path, body=None):
        body = body or {}
        response = self.client.request(method, path, json=body)
        if response.status_code == 409 and "review" in response.json():
            token = response.json()["review"]["token"]
            body.setdefault("funding", {})["token"] = token
            response = self.client.request(method, path, json=body)
        self.assertIn(response.status_code, [200, 204], response.text)
        return response.json() if response.content else None

    def test_group_lifecycle_and_retries(self):
        for mode in ("transfer", "split"):
            api = "/api/transactions"
            data = dict(
                kind="expense",
                amount="15000",
                date=db.ledger_today(),
                account_id="1",
                description="Laptop",
                funding=dict(mode=mode, other="2", share="5000", request=mode),
            )
            self.commit("POST", api, data)
            self.commit("POST", api, data)

            def check(amount):
                dashboard = self.client.get("/api/dashboard").json()
                self.assertEqual(int(dashboard["balance"]), 40000 - amount)
                self.assertEqual(self.client.get("/api/reports").json()["totals"]["outflow"], str(amount))
                self.assertEqual(len(dashboard["transactions"]), int(bool(amount)))
                if amount:
                    item = dashboard["transactions"][0]
                    self.assertEqual(item["amount"], str(amount))
                    self.assertEqual(item["payment_mode"], mode)
                    return api + "/" + item["id"]

            path = check(15000)
            self.commit(
                "PUT", path, data | dict(amount="14000", funding=dict(mode=mode, other="2", share="5000"))
            )
            check(14000)
            self.commit("DELETE", path)
            check(0)
            self.commit("POST", path + "/restore")
            check(14000)
            self.commit("DELETE", path)
            self.commit("DELETE", path + "/permanent")
            self.assertEqual(self.client.post(path + "/restore").status_code, 404)
            self.assertEqual(self.c.execute("SELECT count(*) FROM transactions").fetchone()[0], 0)

    def test_upcoming_and_goal_api(self):
        api = "/api/goals"
        goal = dict(name="Laptop", target="5000", accounts=["1"])
        res = self.client.post(api, json=goal)
        self.assertIn("review", res.json())
        self.assertFalse(self.client.get(api).json()["goals"])
        uid = self.commit("POST", api, goal)["uuid"]
        self.assertEqual(
            self.client.get(api + "/" + uid + "/history").json()["events"][0]["delta"], "5000"
        )
        db.save_upcoming_item(self.c, ("expense", db.ledger_today(), None, "Food", 1))
        path = "/api/upcoming/" + db.get_upcoming_items(self.c)[0]["uuid"] + "/confirm"
        body = dict(amount="6000", account_id="1")
        self.assertEqual(self.client.post(path, json=body).json()["review"]["needed"], "1000")
        body["funding"] = dict(mode="split", other="2", share="1000")
        result = self.commit("POST", path, body)
        self.assertEqual(self.commit("POST", path, body), result)
        self.assertEqual(self.client.get("/api/upcoming").json()["items"][0]["actual_amount"], "6000")
        self.assertEqual(self.client.get("/api/reports/averages").json()["total"], "6000")
        self.commit("POST", api + "/" + uid + "/complete")
        self.assertEqual(db.get_total_balance(self.c), 34000)

    def test_conflicts_and_adjustments(self):
        uid = self.commit("POST", "/api/goals", dict(name="Travel", target="20000", accounts=["1"]))[
            "uuid"
        ]
        path = "/api/accounts/1/adjust"
        data = dict(expected_balance="10000", actual_balance="1000", reason="Reconcile")
        preview = self.client.post(path, json=data).json()["review"]
        link = preview["choices"][0]["links"][0]["id"]
        self.assertEqual(preview["choices"][0]["needed"], "9000")
        invalid = data | dict(funding=dict(releases={link: "1"}))
        self.assertEqual(self.client.post(path, json=invalid).status_code, 409)
        self.assertEqual(db.get_total_balance(self.c), 40000)
        self.commit("POST", path, data | dict(funding=dict(releases={link: "9000"})))
        self.assertEqual(self.client.get("/api/goals").json()["goals"][0]["saved"], "1000")
        self.commit("PUT", "/api/goals/" + uid, dict(name="Vacation", target="500", accounts=["1"]))
        self.assertEqual(self.client.get("/api/goals").json()["goals"][0]["saved"], "500")
        self.assertEqual(db.get_total_balance(self.c), 31000)

    def test_activation_and_buffer(self):
        uid = self.commit("POST", "/api/goals", dict(name="Travel", target="40000", accounts=["1", "2"]))[
            "uuid"
        ]
        self.commit("PUT", "/api/accounts/2/funding", dict(mode="percent", value="20", goals=[uid]))
        self.assertEqual(self.client.get("/api/goals").json()["goals"][0]["saved"], "34000")
        self.commit(
            "POST",
            "/api/accounts/2/status",
            dict(expected_balance="30000", expected_total="40000", active=False),
        )
        goal = self.client.get("/api/goals").json()["goals"][0]
        self.assertEqual(goal["saved"], "10000")
        self.assertEqual([a["id"] for a in goal["accounts"]], ["1"])

    def test_split_rollback(self):
        uid = self.commit("POST", "/api/goals", dict(name="Travel", target="10000", accounts=["1"]))[
            "uuid"
        ]
        data = dict(
            kind="expense",
            account_id="1",
            amount="9000",
            date=db.ledger_today(),
            funding=dict(mode="split", other="2", share="4000"),
        )
        api = "/api/transactions"
        r = self.client.post(api, json=data).json()["review"]["choices"][0]
        self.assertEqual(r["needed"], "5000")
        data["funding"].update(releases={r["links"][0]["id"]: "5000"}, complete=uid)
        response = self.client.post(api, json=data)
        token = response.json()["review"]["token"]
        self.assertEqual(db.get_transactions(self.c), [])
        data["funding"]["token"] = token
        with self.c:
            self.c.execute("""CREATE TRIGGER fail_effect BEFORE INSERT ON savings_effects
                 BEGIN SELECT RAISE(ABORT,'test rollback'); END""")
        self.assertEqual(self.client.post(api, json=data).status_code, 422)
        self.assertEqual(db.get_total_balance(self.c), 40000)
        self.assertEqual(db.get_transactions(self.c), [])
        self.assertIsNone(self.client.get("/api/goals").json()["goals"][0]["completed"])

    def test_correct_income_older_than_link(self):
        api = "/api/transactions"
        data = dict(kind="income", amount="5000", account_id="1", date=db.ledger_today())
        self.commit("POST", api, data)
        self.commit("POST", "/api/goals", dict(name="Trip", target="25000", accounts=["1"]))
        path = api + "/1"
        revised = data | dict(amount="4000")
        choice = self.client.put(path, json=revised).json()["review"]["choices"][0]
        self.assertEqual(choice["needed"], "1000")
        self.commit(
            "PUT", path, revised | dict(funding=dict(releases={choice["links"][0]["id"]: "1000"}))
        )
        self.assertEqual(self.client.get("/api/goals").json()["goals"][0]["saved"], "14000")
    def test_complete_from_goals_previews_once_and_follows_trash(self):
        uid = self.commit("POST", "/api/goals", dict(name="Desk", target="6000", accounts=["1"]))["uuid"]
        path = f"/api/goals/{uid}/purchase"
        data = dict(account_id="1", amount="5500", description="Desk", date=db.ledger_today(),
                    funding=dict(request="desk"))
        preview = self.client.post(path, json=data).json()["review"]
        self.assertIn("5,500", preview["lines"][0])
        self.assertEqual(db.get_transactions(self.c), [])
        self.assertIsNone(self.client.get("/api/goals").json()["goals"][0]["completed"])
        self.commit("POST", path, data)
        self.commit("POST", path, data)
        self.assertEqual(self.client.post(path,json=data | {"funding":{}}).status_code,409)
        self.assertEqual(len(db.get_transactions(self.c)), 1)
        self.assertEqual(db.get_total_balance(self.c), 34500)
        self.assertEqual(self.client.get("/api/reports").json()["totals"]["outflow"], "5500")
        self.commit("DELETE", "/api/transactions/1")
        goal = self.client.get("/api/goals").json()["goals"][0]
        self.assertIsNone(goal["completed"])
        self.assertEqual(goal["saved"], "6000")
        self.commit("POST", "/api/transactions/1/restore")
        self.assertEqual(self.client.get("/api/goals").json()["goals"][0]["completed"], db.ledger_today())
        self.assertEqual(db.get_total_balance(self.c), 34500)

    def test_goal_purchase_can_split_and_rejects_invalid_entries(self):
        uid = self.commit("POST", "/api/goals", dict(name="Trip", target="20000", accounts=["1","2"]))["uuid"]
        path = f"/api/goals/{uid}/purchase"
        data = dict(account_id="1", amount="20000", description="Trip", date=db.ledger_today())
        for changes in [{}, {"amount":"0"}, {"account_id":"99"}, {"date":"2999-01-01"}]:
            self.assertIn(self.client.post(path, json=data | changes).status_code, (409,422))
        self.assertEqual(db.get_transactions(self.c), [])
        self.commit("POST", path, data | {"funding":dict(mode="split", other="2", share="10000")})
        self.assertEqual(db.get_total_balance(self.c), 20000)
        self.assertEqual(len(self.client.get("/api/dashboard").json()["transactions"]), 1)
        self.assertEqual(self.client.get("/api/goals").json()["goals"][0]["saved"], "20000")
