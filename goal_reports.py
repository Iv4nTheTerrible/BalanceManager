"""Read-only views of past spending and future goal progress."""

from calendar import monthrange
from copy import deepcopy
from datetime import date, timedelta
from fractions import Fraction
from math import ceil

import recurrence
from savings import rows


def shift(day, months):
    year, m = divmod(day.year * 12 + day.month - 1 + months, 12)
    return date(year, m + 1, min(day.day, monthrange(year, m + 1)[1]))


def averages(db, today, period):
    end = date.fromisoformat(today)
    start = None
    if period == "30d":
        start = end - timedelta(days=29)
    elif period != "all":
        start = shift(end, -int(period)) + timedelta(days=1)
    events = []
    first = None
    for day, kind, amount in db.execute("""SELECT date(replace(substr(date,1,10),'/','-')),type,amount
            FROM transactions WHERE type IN ('income','expense','transfer') AND deleted_at IS NULL"""):
        if day and day <= today:
            try:
                when = date.fromisoformat(day)
                first = min(first or when, when)
                if kind == "expense":
                    events.append((when, amount))
            except ValueError:
                continue
    if first is None:
        return dict(days=0, through=today)
    start = max(start or first, first)
    days = (end - start).days + 1
    total = sum(a for d, a in events if d >= start)

    def rate(n):
        return str((2 * total * n + days) // (2 * days))

    return dict(
        days=days,
        start=start.isoformat(),
        through=today,
        total=str(total),
        daily=rate(1),
        weekly=rate(7),
        monthly=rate(30),
    )


def scheduled(db, end):
    # Do not advance generated_through or materialize occurrences while forecasting.
    pending = rows(
        db,
        """SELECT due_date,account_id,kind,expected_amount FROM upcoming_items
                          WHERE status='pending' AND due_date<=? ORDER BY id""",
        (end.isoformat(),),
    )
    for s in recurrence.schedules(db):
        if s["status"] != "active":
            continue
        existing = {
            r[0]
            for r in db.execute(
                "SELECT occurrence_date FROM upcoming_items WHERE schedule_uuid=?", (s["uuid"],)
            )
        }
        first = (
            date.fromisoformat(s["generated_through"]) + timedelta(days=1)
            if s["generated_through"]
            else date.fromisoformat(s["due_date"])
        )
        last = min(end, date.fromisoformat(s["end_date"])) if s["end_date"] else end
        for d in recurrence.dates(
            date.fromisoformat(s["due_date"]), s["frequency"], s["interval"], first, last
        ):
            if s["occurrence_limit"] and len(existing) >= s["occurrence_limit"]:
                break
            if d.isoformat() not in existing:
                existing.add(d.isoformat())
                pending.append(dict(s, due_date=d.isoformat()))
    return sorted(pending, key=lambda item: item["due_date"])


def required(start, end, gap):
    if gap <= 0 or end < start:
        return None
    first = start.replace(day=1)
    last = end.replace(day=1)
    months = (last.year - first.year) * 12 + last.month - first.month
    count = (
        months
        + Fraction(end.day, monthrange(end.year, end.month)[1])
        - Fraction(start.day - 1, monthrange(start.year, start.month)[1])
    )
    return str(ceil(gap / count))


def forecasts(db, current, today):
    now = date.fromisoformat(today)
    goals = {i: g for i, g in current.goals.items() if not g["completed"] and g["deadline"]}
    if not goals:
        return {}
    first = now.replace(day=1)
    result = {}
    for i, g in goals.items():
        gap = g["target"] - current.saved(i)
        due = date.fromisoformat(g["deadline"])
        created = date.fromisoformat(g["created"])
        start = max(shift(first, -3), created if created.day == 1 else shift(created.replace(day=1), 1))
        months = max(0, (first.year - start.year) * 12 + first.month - start.month)
        net = sum(
            d
            for d, in db.execute(
                """SELECT delta FROM savings_events e JOIN goal_links l ON e.link=l.id
            WHERE l.goal=? AND day>=? AND day<? AND reason IN ('Payment','Income','Transfer','Correction','Trash','Restore')""",
                (i, start.isoformat(), first.isoformat()),
            )
        )
        history = "Not enough history"
        if months:
            history = f"{months} mo · No positive pace"
            if net > 0:
                days = ceil(Fraction(gap * (first - start).days, net))
                if days <= (date.max - now).days:
                    eta = now + timedelta(days=days)
                    history = f"{months} mo · {eta} · " + ("On track" if eta <= due else "Behind")
                else:
                    history = "Beyond forecast range"
        result[i] = dict(required=required(now, due, gap), history=history, upcoming=None)
    sim = deepcopy(current)
    # A missing amount in an unrelated account cannot change this forecast.
    # A shared goal, however, can redirect funding between its linked accounts.
    dependencies = {}
    for i in goals:
        seen = set()
        pending = [l["account"] for l in current.by_goal[i]]
        while pending:
            acc = pending.pop()
            if acc not in seen:
                seen.add(acc)
                for link in current.by_account[acc]:
                    if not current.goals[link["goal"]]["completed"]:
                        pending.extend(l["account"] for l in current.by_goal[link["goal"]])
        dependencies[i] = seen
    notes = {i: set() for i in goals}

    def flag(account, issue):
        for i in goals:
            if account is None or account in dependencies[i]:
                notes[i].add(issue)

    reached = {}

    def evaluate(i, g):
        target = g["target"]
        if not current.by_goal[i]:
            return "No linked account"
        if notes[i]:
            return "Uncertain · " + ", ".join(sorted(notes[i]))
        if sim.saved(i) >= target:
            return f"On track · {reached.get(i,today)}"
        return f"Behind · ¥{target-sim.saved(i):,} short at deadline"

    for item in scheduled(db, max(date.fromisoformat(g["deadline"]) for g in goals.values())):
        day = item["due_date"]
        for i, g in goals.items():
            if day > g["deadline"] and result[i]["upcoming"] is None:
                result[i]["upcoming"] = evaluate(i, g)
        account, amount = item["account_id"], item["expected_amount"]
        if day < today:
            flag(account, "overdue items")
        if amount is None:
            flag(account, "unknown amounts")
        if account not in sim.accounts:
            flag(account, "unassigned items")
        if day < today or amount is None or account not in sim.accounts:
            continue
        a = sim.accounts[account]
        if item["kind"] == "expense":
            if a["balance"] - sim.reserved(account) < amount:
                flag(account, "funding choice needed")
            a["balance"] -= amount
        else:
            a["balance"] += amount
            sim.allocate()
        for i, g in goals.items():
            if sim.saved(i) >= g["target"]:
                reached.setdefault(i, day)
    for i, g in goals.items():
        if result[i]["upcoming"] is None:
            result[i]["upcoming"] = evaluate(i, g)
    return result
