"""Group two-source purchases and reconcile goal effects inside the ledger write lock."""

from uuid import uuid4

from savings import Plan, Review, require, rows, number


def group(db, tx):
    require(
        not db.execute("SELECT 1 FROM payment_groups WHERE extra_id=?", (tx,)).fetchone(),
        "Change the entire purchase from its main entry.",
    )
    return db.execute("SELECT extra_id,mode FROM payment_groups WHERE primary_id=?", (tx,)).fetchone()


def breakdown(db):
    return {
        r["primary_id"]: r
        for r in rows(
            db,
            """
        SELECT p.*, t.amount,t.account_id,a.name,a.active FROM payment_groups p
        JOIN transactions t ON t.id=p.extra_id JOIN accounts a ON a.id=t.account_id""",
        )
    }


def detail(entry, groups):
    g = groups.get(int(entry["id"]))
    if g:
        if g["mode"] == "split":
            entry["amount"] = str(int(entry["amount"]) + g["amount"])
        entry.update(
            second_account=str(g["account_id"]),
            second_name=g["name"],
            second_amount=str(g["amount"]),
            payment_mode=g["mode"],
            locked=entry["locked"] or not g["active"],
        )
    return entry


def undo(db, plan, tx, restoring=False):
    """Reverse only the latest effect, retaining the audit trail for historical pace."""
    record = db.execute(
        "SELECT operation,completed_goal,snapshot FROM savings_effects WHERE tx=?", (tx,)
    ).fetchone()
    if not record:
        return None, None
    op, goal, snapshot = record
    if goal:
        g = plan.goals[goal]
        if restoring:
            require(not g["completed"], "This goal was completed separately.")
        else:
            require(g["completion_tx"] == str(tx), "Completion changed. Review the goal first.")
            g.update(completed=None, final_saved=None, completion_tx=None)
    for key, delta in db.execute("SELECT link,delta FROM savings_events WHERE operation=?", (op,)):
        link = plan.links[key]
        require(
            link["linked"]
            and link["account"] in plan.accounts
            and (not plan.goals[link["goal"]]["completed"] or link["goal"] == goal)
            and link["amount"] >= delta,
            "Later goal changes prevent a safe reversal. Review goal history first.",
        )
        link["amount"] -= delta
    for i, g in plan.goals.items():
        require(
            plan.saved(i) <= g["target"], "Restoring the earlier allocation would exceed the goal target."
        )
    return goal, snapshot


def settle(
    db,
    plan,
    today,
    reason,
    funding,
    tx=None,
    completion=None,
    snapshot=None,
    purchase=False,
    restoring=False,
    summary=None,
    day=None,
):
    """Request exact shortfalls before committing any ledger or allocation changes."""
    lines = list(summary or [])
    required = {}
    for i, balance in db.execute("SELECT id,balance FROM accounts WHERE active=1 AND kind='personal'"):
        a = plan.accounts[i]
        a["balance"] = balance
        deficit = plan.reserved(i) - max(0, balance)
        if deficit > 0:
            required[i] = deficit
    choices = []
    for account, deficit in required.items():
        links = [l for l in plan.by_account[account] if l["amount"]]
        choices.append(
            dict(
                id=str(account),
                name=plan.accounts[account]["name"],
                needed=str(deficit),
                links=[
                    dict(
                        id=l["uuid"],
                        goal=plan.goals[l["goal"]]["uuid"],
                        name=plan.goals[l["goal"]]["name"],
                        amount=str(l["amount"]),
                    )
                    for l in links
                ],
            )
        )
    releases = dict(funding.get("releases", {}))
    if choices and not releases:
        raise Review(dict(title="Choose savings to use", choices=choices, purchase=purchase))
    used = set()
    snapshot_before = {i: plan.saved(i) for i in plan.goals}
    for account, deficit in required.items():
        for link in plan.by_account[account]:
            change = number(releases.pop(link["uuid"], "0"), 0, link["amount"])
            if change:
                link["amount"] -= change
                deficit -= change
                used.add(link["goal"])
        require(deficit == 0, "Release exactly the shortfall for each account.")
    require(not releases, "Savings changed. Review the amounts again.")
    if funding.get("complete"):
        require(purchase, "Only a purchase can complete a goal.")
        completion = next((i for i in used if plan.goals[i]["uuid"] == funding["complete"]), None)
        require(completion, "Choose a goal used for this purchase.")
        snapshot = snapshot_before[completion]
    if completion and reason != "Trash":
        plan.finish(completion, today, snapshot, str(tx))
        lines.append("Complete " + plan.goals[completion]["name"])
    elif completion:
        lines.append("Reopen " + plan.goals[completion]["name"])
    plan.allocate()
    if (restoring or reason == "Trash") and group(db, tx):
        lines.append("Apply the change to the entire purchase.")
    op = plan.save(
        db,
        day or today,
        reason,
        funding.get("token"),
        bool(lines or releases or used or reason in ("Trash", "Restore", "Adjustment")),
        lines,
    )
    if tx and (completion or plan.snapshot() != plan.before or restoring or reason == "Trash"):
        db.execute(
            "INSERT OR REPLACE INTO savings_effects VALUES(?,?,?,?)", (tx, op, completion, snapshot)
        )


def source_choice(plan, source, total, funding, existing):
    """Use the selected account's unallocated money before offering other sources."""
    a = plan.accounts[source]
    free = max(0, a["balance"] - plan.reserved(source))
    need = max(0, total - free)
    mode = funding.get("mode")
    alternatives = [
        dict(
            id=str(i),
            name=v["name"],
            balance=str(v["balance"]),
            free=str(max(0, v["balance"] - plan.reserved(i))),
        )
        for i, v in plan.accounts.items()
        if i != source and v["balance"] > 0
    ]
    if not mode and (funding.get("choose") or existing or (need and plan.reserved(source))):
        raise Review(
            dict(
                title="Fund this purchase",
                source=a["name"],
                available=str(free),
                amount=str(total),
                needed=str(need),
                alternatives=alternatives,
                existing=existing,
                choose=funding.get("choose", False),
            )
        )
    if mode in (None, "single"):
        require(
            not plan.reserved(source) or total <= a["balance"],
            "This account cannot cover the full amount. Choose another source.",
        )
        return None, 0
    require(mode in ("split", "transfer"), "Choose a payment method.")
    other = number(funding.get("other"), 1)
    require(other != source and other in plan.accounts, "Choose a different active account.")
    share = number(funding.get("share"), 1, total if mode == "transfer" else total - 1)
    require(
        share <= plan.accounts[other]["balance"] and total - share <= a["balance"],
        "Insufficient funds for these shares.",
    )
    return other, share


def write(db, kind, amount, description, day, account, destination, today, funding, tx=None):
    import database as ledger

    with ledger._transaction_edit(db):
        return write_locked(db, kind, amount, description, day, account, destination, today, funding, tx)


def write_locked(db, kind, amount, description, day, account, destination, today, funding, tx=None):
    import database as ledger

    request = funding.get("request")
    if request and tx is None:
        prior = db.execute(
            """SELECT t.id FROM payment_requests r LEFT JOIN transactions t
                              ON t.uuid=r.tx_uuid WHERE r.uuid=?""",
            (request,),
        ).fetchone()
        if prior:
            require(prior[0], "This payment was already recorded and erased.")
            return prior[0]
    plan = Plan(db)
    existing = None
    old_extra = None
    touched = set()
    lines = []
    completion = snapshot = None
    if funding.get("purchase_goal"):
        require(kind == "expense" and tx is None and not funding.get("complete"),
                "Choose one active goal for this purchase.")
        completion = next((i for i, g in plan.goals.items()
                           if g["uuid"] == funding["purchase_goal"] and not g["completed"]), None)
        require(completion, "This goal is no longer active. Refresh Goals.")
        # Temporarily free this goal only. Other goals still need explicit release choices.
        snapshot = plan.saved(completion)
        for link in plan.by_goal[completion]:
            link["amount"] = 0
        lines.append(f"Record {description} for {amount:,} yen on {day}.")
    is_edit = tx is not None
    if is_edit:
        entry = ledger.get_transaction_by_id(db, tx)
        if not entry:
            return False
        old_extra = group(db, tx)
        # Compute available amounts as if the old purchase were absent.
        for key in [tx] + ([old_extra[0]] if old_extra else []):
            old = ledger.get_transaction_by_id(db, key)
            src, dest = old[5], ledger._destination(db, key)
            for i in (src, dest):
                if i is not None and i not in plan.accounts:
                    raise ledger.sqlite3.IntegrityError("Reactivate the linked account first")
            if src is not None:
                touched.add(src)
                plan.accounts[src]["balance"] -= ledger.transaction_balance_change(old[1], old[2])
            if dest is not None:
                touched.add(dest)
                plan.accounts[dest]["balance"] -= old[2]
            if key != tx:
                existing = dict(mode=old_extra[1], other=str(src), share=str(old[2]))
        # Metadata edits should not undo funding decisions or reopen a completed goal.
        if (
            not old_extra
            and entry[1] == kind
            and entry[2] == amount
            and entry[5] == account
            and (
                ledger._destination(db, tx) == destination
                and not funding.get("choose")
                and not funding.get("mode")
            )
        ):
            db.execute("UPDATE transactions SET description=?,date=? WHERE id=?", (description, day, tx))
            db.execute(
                "UPDATE savings_events SET day=? WHERE operation=(SELECT operation FROM savings_effects WHERE tx=?)",
                (day, tx),
            )
            return tx
        previous_goal, _ = undo(db, plan, tx)
        if previous_goal:
            lines.append("Reverse previous completion of " + plan.goals[previous_goal]["name"])
        db.execute("DELETE FROM savings_effects WHERE tx=?", (tx,))
        # The temporary balance without the old entry can be below reservations.
        # Validate only once the replacement and release choices are both applied.
        corrections = plan.record_deltas(db, entry[4], "Correction", str(uuid4()))
        if corrections:
            lines.extend(["Reverse previous allocation changes", *corrections])
        plan.before = plan.snapshot()
    other, share = None, 0
    if kind == "expense" and account in plan.accounts:
        other, share = source_choice(plan, account, amount, funding, existing)
    else:
        require(not funding.get("mode"), "Only expenses support split payments.")
    mode = funding.get("mode")
    if completion and not other:
        payer = plan.accounts[account]
        require(payer["balance"] >= amount, "Insufficient funds. Choose another account or split the payment.")
        lines.append("Pay from " + payer["name"])
    if mode == "single" and funding.get("choose"):
        lines.append("Pay from one account only.")
    if other:
        touched.add(other)
        first, second = plan.accounts[account]["name"], plan.accounts[other]["name"]
        lines.append(
            f"{first} ¥{amount-share:,} + {second} ¥{share:,}"
            if mode == "split"
            else f"Transfer ¥{share:,} from {second} to {first}, then pay ¥{amount:,} from {first}."
        )
    primary = amount - share if mode == "split" else amount

    def post(key, category, value, src, dest):
        if key:
            db.execute(
                """UPDATE transactions SET type=?,amount=?,description=?,date=?,account_id=?,
                          destination_account_id=? WHERE id=?""",
                (category, value, description, day, src, dest, key),
            )
            return key
        return ledger._insert_transaction(db, category, value, description, day, src, dest, refresh=False)

    tx = post(tx, kind, primary, account, destination)
    if other:
        extra = post(
            old_extra[0] if old_extra else None,
            "expense" if mode == "split" else "transfer",
            share,
            other,
            None if mode == "split" else account,
        )
        db.execute("INSERT OR REPLACE INTO payment_groups VALUES(?,?,?)", (tx, extra, mode))
    elif old_extra:
        db.execute(
            "INSERT INTO purged_transactions(uuid) SELECT uuid FROM transactions WHERE id=?",
            (old_extra[0],),
        )
        db.execute("DELETE FROM transactions WHERE id=?", (old_extra[0],))
        lines.append("Remove the second payment source.")
    touched.update(i for i in (account, destination) if i is not None)
    if kind == "transfer" or other or old_extra:
        ledger._refresh_transfer_balances(db, *touched)
    else:
        for i in touched:
            if not ledger.adjust_account_balance(db, i, 0):
                raise ledger.sqlite3.IntegrityError("Invalid account.")
    reason = {"income": "Income", "expense": "Payment", "transfer": "Transfer", "for_others": "Others"}[
        kind
    ]
    settle(db, plan, today, reason, funding, tx, completion, snapshot,
           purchase=kind == "expense" and completion is None, summary=lines, day=day)
    if request and not is_edit:
        db.execute(
            "INSERT INTO payment_requests SELECT ?,uuid FROM transactions WHERE id=?", (request, tx)
        )
    return tx


def deletion(db, tx, action, today, funding):
    import database as ledger

    with ledger._transaction_edit(db):
        entry = ledger.get_transaction_by_id(db, tx, deleted=action != "Trash")
        if not entry:
            return False
        extra = group(db, tx)
        keys = [tx] + ([extra[0]] if extra else [])
        if action == "Purge":
            for key in keys:
                db.execute(
                    "INSERT INTO purged_transactions(uuid) SELECT uuid FROM transactions WHERE id=?",
                    (key,),
                )
                db.execute("DELETE FROM transactions WHERE id=?", (key,))
            return True
        plan = Plan(db)
        goal, snapshot = undo(db, plan, tx, action == "Restore")
        ids = set()
        for key in keys:
            src, dest = db.execute(
                "SELECT account_id,destination_account_id FROM transactions WHERE id=?", (key,)
            ).fetchone()
            ids.update(i for i in (src, dest) if i is not None)
            db.execute(
                "UPDATE transactions SET deleted_at=CASE WHEN ? THEN CURRENT_TIMESTAMP END WHERE id=?",
                (action == "Trash", key),
            )
        if entry[1] == "transfer" or extra:
            ledger._refresh_transfer_balances(db, *ids)
        else:
            for i in ids:
                ledger.adjust_account_balance(db, i, 0)
        settle(
            db,
            plan,
            today,
            action,
            funding,
            tx,
            goal,
            snapshot,
            restoring=action == "Restore",
            day=entry[4],
        )
        return True
