"""Account-backed reservations. Only the ledger changes actual money."""

from collections import defaultdict
from hashlib import sha256
import json
from uuid import uuid4


def install(db):
    # Use individual statements to retain the caller's migration transaction.
    statements = [
        """CREATE TABLE IF NOT EXISTS goals (
            id INTEGER PRIMARY KEY, uuid TEXT NOT NULL UNIQUE, name TEXT NOT NULL CHECK(length(trim(name))>0),
            target INTEGER NOT NULL CHECK(typeof(target)='integer' AND target>0),
            deadline TEXT, created TEXT NOT NULL, completed TEXT, final_saved INTEGER, completion_tx TEXT)""",
        """CREATE TABLE IF NOT EXISTS goal_links (
            id INTEGER PRIMARY KEY, uuid TEXT NOT NULL UNIQUE,
            goal INTEGER NOT NULL REFERENCES goals(id), account INTEGER NOT NULL REFERENCES accounts(id),
            goal_rank INTEGER NOT NULL, account_rank INTEGER NOT NULL,
            amount INTEGER NOT NULL DEFAULT 0 CHECK(typeof(amount)='integer' AND amount>=0),
            linked INTEGER NOT NULL DEFAULT 1 CHECK(linked IN (0,1)), UNIQUE(goal,account))""",
        """CREATE TABLE IF NOT EXISTS spending_buffers (
            account INTEGER PRIMARY KEY REFERENCES accounts(id), mode TEXT NOT NULL CHECK(mode IN ('none','fixed','percent')),
            value INTEGER NOT NULL CHECK(value>=0 AND (mode!='percent' OR value<=100)))""",
        """CREATE TABLE IF NOT EXISTS savings_events (
            id INTEGER PRIMARY KEY, uuid TEXT NOT NULL UNIQUE, operation TEXT NOT NULL,
            day TEXT NOT NULL, reason TEXT NOT NULL, link INTEGER NOT NULL REFERENCES goal_links(id),
            delta INTEGER NOT NULL CHECK(delta!=0))""",
        "CREATE INDEX IF NOT EXISTS savings_by_operation ON savings_events(operation)",
        """CREATE TABLE IF NOT EXISTS payment_groups (
            primary_id INTEGER PRIMARY KEY REFERENCES transactions(id) ON DELETE CASCADE,
            extra_id INTEGER NOT NULL UNIQUE REFERENCES transactions(id) ON DELETE CASCADE,
            mode TEXT NOT NULL CHECK(mode IN ('split','transfer')))""",
        """CREATE TABLE IF NOT EXISTS savings_effects (
            tx INTEGER PRIMARY KEY REFERENCES transactions(id) ON DELETE CASCADE,
            operation TEXT NOT NULL, completed_goal INTEGER REFERENCES goals(id), snapshot INTEGER)""",
        """CREATE TABLE IF NOT EXISTS payment_requests (
            uuid TEXT PRIMARY KEY NOT NULL, tx_uuid TEXT NOT NULL)""",
    ]
    for statement in statements:
        db.execute(statement)
    for table in ("goals", "goal_links", "savings_events"):
        db.execute(f"""CREATE TRIGGER IF NOT EXISTS immutable_{table} BEFORE UPDATE OF uuid ON {table}
                        WHEN new.uuid!=old.uuid BEGIN SELECT RAISE(ABORT,'Immutable UUID'); END""")


class Conflict(Exception):
    """The requested operation would break a savings invariant."""


class Review(Exception):
    """Raise inside the write transaction so a preview always rolls back."""

    def __init__(self, data):
        self.data = data


def rows(db, sql, params=()):
    cursor = db.execute(sql, params)
    keys = [c[0] for c in cursor.description]
    return [dict(zip(keys, r)) for r in cursor]


def require(condition, message):
    if not condition:
        raise Conflict(message)


def number(text, minimum=0, maximum=2**63 - 1):
    raw = str(text).strip()
    require(
        raw.isascii() and raw.isdecimal() and len(raw) <= 19 and minimum <= int(raw) <= maximum,
        f"Enter a whole number between {minimum} and {maximum}.",
    )
    return int(raw)


def review(data, token):
    digest = sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
    if token != digest:
        raise Review(dict(data, token=digest))


class Plan:
    """A value snapshot, also usable for read-only projections."""

    def __init__(self, db):
        self.accounts = {
            a["id"]: a
            for a in rows(
                db,
                """
            SELECT id,name,balance,coalesce(mode,'none') mode,coalesce(value,0) value
            FROM accounts LEFT JOIN spending_buffers ON account=id
            WHERE active=1 AND kind='personal' ORDER BY id""",
            )
        }
        self.goals = {g["id"]: g for g in rows(db, "SELECT * FROM goals ORDER BY id")}
        self.links = {l["id"]: l for l in rows(db, "SELECT * FROM goal_links ORDER BY id")}
        self.by_account = defaultdict(list)
        self.by_goal = defaultdict(list)
        self.before = self.snapshot()
        for link in self.links.values():
            if link["linked"] and link["account"] in self.accounts:
                self.by_account[link["account"]].append(link)
                self.by_goal[link["goal"]].append(link)
        for group, rank in ((self.by_account, "goal_rank"), (self.by_goal, "account_rank")):
            for links in group.values():
                links.sort(key=lambda x: (x[rank], x["uuid"]))

    def snapshot(self):
        return {i: l["amount"] for i, l in self.links.items()}

    def reserved(self, account):
        return sum(l["amount"] for l in self.by_account[account])

    def saved(self, goal):
        return sum(l["amount"] for l in self.by_goal[goal])

    def buffer(self, account):
        a = self.accounts[account]
        balance = max(a["balance"], 0)
        if a["mode"] == "percent":
            return (balance * a["value"] + 99) // 100
        return min(balance, a["value"]) if a["mode"] == "fixed" else 0

    def allocate(self):
        # Each round either fills a target or exhausts an account's spare funds.
        available = {
            i: a["balance"] - self.buffer(i) - self.reserved(i) for i, a in self.accounts.items()
        }
        missing = {i: g["target"] - self.saved(i) for i, g in self.goals.items() if not g["completed"]}
        while True:
            offers = defaultdict(list)
            for account, left in available.items():
                if left > 0:
                    for link in self.by_account[account]:
                        if missing.get(link["goal"], 0) > 0:
                            offers[link["goal"]].append(link)
                            break
            if not offers:
                return
            for goal, links in offers.items():
                for link in sorted(links, key=lambda l: (l["account_rank"], l["uuid"])):
                    account = link["account"]
                    amount = min(missing[goal], available[account])
                    link["amount"] += amount
                    available[account] -= amount
                    missing[goal] -= amount

    @staticmethod
    def trim(links, excess):
        for link in reversed(links):
            if excess <= 0:
                break
            change = min(excess, link["amount"])
            link["amount"] -= change
            excess -= change

    def finish(self, goal, today, saved=None, tx=None):
        g = self.goals[goal]
        require(not g["completed"], "This goal has already been completed.")
        g.update(
            completed=today, final_saved=self.saved(goal) if saved is None else saved, completion_tx=tx
        )
        for link in self.by_goal[goal]:
            link["amount"] = 0

    def save(self, db, today, reason, token=None, preview=False, summary=None, operation=None):
        operation = operation or str(uuid4())
        for i, a in self.accounts.items():
            require(
                self.reserved(i) <= max(0, a["balance"]), "Reservations exceed the available balance."
            )
        for i, g in self.goals.items():
            require(
                self.saved(i) <= (0 if g["completed"] else g["target"]),
                "Goal funding changed. Review the goal.",
            )
        changes = self.record_deltas(db, today, reason, operation)
        for i, g in self.goals.items():
            db.execute(
                """UPDATE goals SET completed=?, final_saved=?, completion_tx=? WHERE id=?
                          AND (completed IS NOT ? OR final_saved IS NOT ? OR completion_tx IS NOT ?)""",
                (
                    g["completed"],
                    g["final_saved"],
                    g["completion_tx"],
                    i,
                    g["completed"],
                    g["final_saved"],
                    g["completion_tx"],
                ),
            )
        if preview and (changes or summary):
            review(dict(title=reason, lines=(summary or []) + changes), token)
        return operation

    def record_deltas(self, db, today, reason, operation):
        """Append changes under the caller's write lock. Validate the final plan in save()."""
        changes = []
        for i, link in self.links.items():
            old, new = self.before.get(i, 0), link["amount"]
            require(
                new >= 0 and (not new or (link["linked"] and link["account"] in self.accounts)),
                "An account link changed. Review the goal.",
            )
            if old == new:
                continue
            name = db.execute("SELECT name FROM accounts WHERE id=?", (link["account"],)).fetchone()[0]
            changes.append(f"{self.goals[link['goal']]['name']} / {name}: ¥{old:,} → ¥{new:,}")
            db.execute("UPDATE goal_links SET amount=? WHERE id=?", (new, i))
            db.execute(
                """INSERT INTO savings_events(uuid,operation,day,reason,link,delta)
                          VALUES(?,?,?,?,?,?)""",
                (str(uuid4()), operation, today, reason, i, new - old),
            )
        return changes

    def disconnect(self, db, account, today, token):
        links = self.by_account[account]
        affected = [l for l in links if not self.goals[l["goal"]]["completed"]]
        if affected:
            for link in affected:
                link["amount"] = 0
                db.execute("UPDATE goal_links SET linked=0 WHERE id=?", (link["id"],))
            self.save(
                db,
                today,
                "Disconnect goals",
                token,
                True,
                [
                    "Disconnect "
                    + ", ".join(self.goals[l["goal"]]["name"] for l in affected)
                    + ". Reactivation will not relink these goals."
                ],
            )


def change(db, today, action, key, data, token=None):
    """Called under BEGIN IMMEDIATE. Link order in each list determines priority."""
    plan = Plan(db)
    summary = []
    if action == "account":
        account = number(key, 1)
        require(account in plan.accounts, "Choose an active account.")
        links = [l for l in plan.by_account[account] if not plan.goals[l["goal"]]["completed"]]
        ids = data["goals"]
        require(
            sorted(ids) == sorted(plan.goals[l["goal"]]["uuid"] for l in links),
            "Goal links changed. Refresh the page.",
        )
        for link in links:
            rank = ids.index(plan.goals[link["goal"]]["uuid"])
            db.execute("UPDATE goal_links SET goal_rank=? WHERE id=?", (rank, link["id"]))
        mode = data["mode"]
        value = number(data["value"], 0, 100 if mode == "percent" else 2**63 - 1)
        old = plan.buffer(account)
        db.execute("INSERT OR REPLACE INTO spending_buffers VALUES(?,?,?)", (account, mode, value))
        plan = Plan(db)
        if plan.buffer(account) > old:
            plan.trim(
                plan.by_account[account],
                plan.reserved(account) + plan.buffer(account) - plan.accounts[account]["balance"],
            )
        summary.append("Apply this buffer and priority order to " + plan.accounts[account]["name"] + "?")
    else:
        if action == "create":
            key = str(uuid4())
            goal = db.execute(
                "INSERT INTO goals(uuid,name,target,deadline,created) VALUES(?,?,?,?,?)",
                (key, data["name"], data["target"], data["deadline"], today),
            ).lastrowid
        else:
            goal = next(
                (i for i, g in plan.goals.items() if g["uuid"] == key and not g["completed"]), None
            )
            require(goal is not None, "Choose an active goal.")
        if action == "complete":
            plan.finish(goal, today)
            summary.append("Finish this goal and release unused savings without posting an expense?")
        else:
            db.execute(
                "UPDATE goals SET name=?,target=?,deadline=? WHERE id=?",
                (data["name"], data["target"], data["deadline"], goal),
            )
            ids = [number(i, 1) for i in data["accounts"]]
            require(
                len(ids) == len(set(ids)) and all(i in plan.accounts for i in ids),
                "Choose distinct active accounts.",
            )
            if ids and ids != [link["account"] for link in plan.by_goal[goal]]:
                summary.append("Account order: " + " → ".join(plan.accounts[i]["name"] for i in ids))
            for link in plan.by_goal[goal]:
                if link["account"] not in ids:
                    db.execute("UPDATE goal_links SET linked=0 WHERE id=?", (link["id"],))
                    summary.append("Disconnect " + plan.accounts[link["account"]]["name"])
            for rank, account in enumerate(ids):
                db.execute(
                    """INSERT INTO goal_links(uuid,goal,account,goal_rank,account_rank)
                    VALUES(?,?,?,(SELECT coalesce(max(goal_rank),-1)+1 FROM goal_links WHERE account=?),?)
                    ON CONFLICT(goal,account) DO UPDATE SET linked=1, account_rank=excluded.account_rank,
                    goal_rank=CASE WHEN linked THEN goal_rank ELSE excluded.goal_rank END""",
                    (str(uuid4()), goal, account, account, rank),
                )
            plan = Plan(db)
            for link in plan.links.values():
                if not link["linked"]:
                    link["amount"] = 0
            plan.trim(plan.by_goal[goal], plan.saved(goal) - data["target"])
    plan.allocate()
    plan.save(
        db,
        today,
        {
            "create": "Create goal",
            "edit": "Update goal",
            "account": "Account funding",
            "complete": "Complete goal",
        }[action],
        token,
        True,
        summary,
    )
    return key


def dashboard(db, today):
    from goal_reports import forecasts

    plan = Plan(db)
    estimates = forecasts(db, plan, today)
    goals = []
    accounts = []
    for i, g in plan.goals.items():
        links = plan.by_goal[i]
        goals.append(
            dict(
                uuid=g["uuid"],
                name=g["name"],
                target=str(g["target"]),
                deadline=g["deadline"],
                completed=g["completed"],
                saved=str(g["final_saved"] if g["completed"] else plan.saved(i)),
                accounts=(
                    [
                        dict(
                            id=str(l["account"]),
                            name=plan.accounts[l["account"]]["name"],
                            amount=str(l["amount"]),
                        )
                        for l in links
                    ]
                    if not g["completed"]
                    else []
                ),
                forecast=estimates.get(i),
            )
        )
    for i, a in plan.accounts.items():
        accounts.append(
            dict(
                id=str(i),
                name=a["name"],
                balance=str(a["balance"]),
                mode=a["mode"],
                value=str(a["value"]),
                available=str(a["balance"] - plan.reserved(i)),
                goals=[
                    plan.goals[l["goal"]]["uuid"]
                    for l in plan.by_account[i]
                    if not plan.goals[l["goal"]]["completed"]
                ],
            )
        )
    return dict(goals=goals, accounts=accounts, today=today)


def history(db, key):
    return [
        dict(r, delta=str(r["delta"]))
        for r in rows(
            db,
            """
        SELECT e.uuid,e.day,e.reason,e.delta,a.name account FROM savings_events e
        JOIN goal_links l ON l.id=e.link JOIN goals g ON g.id=l.goal JOIN accounts a ON a.id=l.account
        WHERE g.uuid=? ORDER BY e.id DESC""",
            (key,),
        )
    ]
