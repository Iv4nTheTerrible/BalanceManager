import sqlite3
from contextlib import asynccontextmanager, closing
from datetime import date
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

from fastapi import FastAPI, Form, HTTPException, Path as PathParam, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

import recurrence
import payments
import goal_api
from database import (
    InsufficientFunds, account_details, record_adjustment, set_account_active,
    WEB_DATABASE_PATH,
    cancel_upcoming_item,
    confirm_upcoming_item,
    connect_web_database,
    delete_transaction_by_id,
    get_period_report,
    get_total_balance,
    get_transaction_by_id,
    get_transactions,
    get_upcoming_items,
    get_web_accounts,
    insert_account,
    insert_transaction,
    ledger_today,
    permanently_delete_transaction,
    restore_transaction_by_id,
    save_upcoming_item,
    upcoming_confirmation,
    update_transaction,
)


ROOT = Path(__file__).resolve().parent
FLUTTER_WEB_DIRECTORY = ROOT / "flutter_web" / "build" / "web"
templates = Jinja2Templates(directory=ROOT / "templates")
MAX_SQLITE_INTEGER = 2**63 - 1
TransactionId = Annotated[int, PathParam(ge=1, le=MAX_SQLITE_INTEGER)]


class TransactionFields(goal_api.WithFunding):
    acknowledge: bool = False
    destination_account_id: str | None = None
    account_id: str | None = None
    amount: str = ""
    date: str = ""
    description: str = ""


class NewTransactionFields(TransactionFields):
    kind: Literal["income", "expense", "for_others", "transfer"]


Category = Literal["bank", "wallet", "savings", "other"]


class AccountEdit(BaseModel, extra="forbid"):
    name: str = ""
    category: Category = "other"
    description: str = ""


class AccountFields(AccountEdit):
    balance: str = "0"


class AdjustmentFields(goal_api.WithFunding, extra="forbid"):
    expected_balance: str
    actual_balance: str
    reason: str


class StatusFields(goal_api.WithFunding, extra="forbid"):
    active: bool
    expected_balance: str
    expected_total: str


class UpcomingFields(BaseModel):
    frequency: Literal["never", "day", "week", "month", "year"] = "never"
    interval: str = "1"
    end_date: str = ""
    occurrence_limit: str = ""
    kind: Literal["income", "expense"]
    due_date: str = ""
    expected_amount: str | None = None
    description: str = ""
    account_id: str | None = None


class ConfirmationFields(goal_api.WithFunding):
    acknowledge: bool = False
    amount: str = ""
    actual_date: str | None = None
    account_id: str = ""


def valid_date(value):
    try:
        day = date.fromisoformat(value)
        return day.isoformat() == value and 1900 <= day.year <= int(ledger_today()[:4]) + 10
    except ValueError:
        return False


def whole_yen(text):
    text = text.strip()
    negative = text.startswith("-")
    digits = text[1:] if negative else text
    if not digits.isascii() or not digits.isdecimal():
        return None
    digits = digits.lstrip("0") or "0"
    if len(digits) > 19:
        return None
    number = int(digits)
    number = -number if negative else number
    return number if -MAX_SQLITE_INTEGER - 1 <= number <= MAX_SQLITE_INTEGER else None


def positive_integer(text):
    number = whole_yen(text)
    return number if number is not None and number > 0 else None


def active_account(db, account):
    return db.execute("SELECT 1 FROM accounts WHERE active=1 AND kind='personal' AND id=?", (account,)).fetchone()


def check_history(db, errors, acknowledged, day, *accounts):
    if acknowledged or errors:
        return
    rows = db.execute("""
        SELECT a.name, max(t.date) FROM transactions t JOIN accounts a ON t.account_id=a.id
        WHERE t.type='adjustment' AND t.date>? AND a.id IN (?, ?) GROUP BY a.id
    """, (day, *accounts))
    later = ", ".join(f"{name} ({when})" for name, when in rows)
    if later:
        errors["warning"] = f"A later adjustment may already cover this transaction in {later}. Saving may count it twice."


def save_transaction(connection, fields, transaction_id=None, *, kind="expense", purchase_goal=None):
    connection.execute("BEGIN IMMEDIATE")
    original = None
    if transaction_id is not None:
        original = get_transaction_by_id(connection, transaction_id)
        if original is None:
            raise HTTPException(404, "This transaction is no longer available.")
        kind = original[1]
        if kind == "adjustment":
            raise HTTPException(409, "Record a new adjustment to correct this one.")
    account_text = fields.account_id or ""
    account_id = None if kind == "for_others" else positive_integer(account_text)
    amount = positive_integer(fields.amount)
    errors = {}
    if amount is None:
        errors["amount"] = "Enter a positive whole-yen amount."
    parsed_date = fields.date
    if original is None or parsed_date != original[4]:
        if not valid_date(parsed_date):
            errors["date"] = "Enter a valid date."
    if kind == "for_others":
        if account_text.strip():
            errors["account_id"] = "A payment for others does not use an account."
    elif account_id is None or not active_account(connection, account_id):
        errors["account_id"] = "Choose an existing account."
    destination = positive_integer(fields.destination_account_id or "")
    if kind == "transfer":
        if destination is None or not active_account(connection, destination):
            errors["destination_account_id"] = "Choose a destination account."
        elif destination == account_id:
            errors["destination_account_id"] = "Choose a different account."
    elif fields.destination_account_id:
        errors["destination_account_id"] = "Only transfers use a destination."
    check_history(connection, errors, fields.acknowledge, parsed_date, account_id, destination)
    if fields.funding.other:
        check_history(connection,errors,fields.acknowledge,parsed_date,positive_integer(fields.funding.other),None)
    if errors:
        connection.rollback()
        return errors

    try:
        values = (amount, fields.description.strip(), parsed_date, account_id, destination)
        funding = fields.funding.model_dump()
        if purchase_goal is not None:
            funding["purchase_goal"] = str(purchase_goal)
            if funding["request"]:
                funding["request"] = f"goal:{purchase_goal}:{funding['request']}"
        if original is None:
            insert_transaction(connection, kind, *values, funding=funding)
        elif not update_transaction(connection, transaction_id, kind, *values, funding=funding):
            raise HTTPException(404, "This transaction is no longer available.")
    except InsufficientFunds as error:
        errors["amount"] = str(error)
    except sqlite3.IntegrityError as error:
        if "Reactivate" in str(error):
            raise HTTPException(409, str(error)) from error
        if account_id is not None and not active_account(connection, account_id):
            errors["account_id"] = "Choose an existing account."
        else:
            errors["amount"] = "This change would put an account balance outside the supported range."
    return errors


def save_account(connection, fields):
    balance = whole_yen(fields.balance)
    errors = {}
    if not fields.name.strip():
        errors["name"] = "Enter an account name."
    if balance is None:
        errors["balance"] = "Enter a starting balance in whole yen within the supported range."
    if errors:
        return errors

    try:
        with connection:
            insert_account(connection, fields.name, balance, fields.category, fields.description.strip())
    except sqlite3.IntegrityError:
        errors["name"] = "An account with this name already exists."
    return errors


def transaction_json(transaction):
    (transaction_id, kind, amount, description, date_text, account_id, account_name, uuid,
     deleted, locked, before, destination_id, destination_name, movement) = transaction
    return {
        "id": str(transaction_id), "uuid": uuid, "kind": kind, "amount": str(amount),
        "description": description, "date": date_text,
        "account_id": str(account_id) if account_id is not None else None,
        "account_name": account_name, "deleted": bool(deleted), "locked": bool(locked),
        "adjustment_before": str(before) if before is not None else None,
        "destination_account_id": str(destination_id) if destination_id is not None else None,
        "destination_account_name": destination_name, "movement": movement,
    }


class FlutterFiles(StaticFiles):
    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        # The HTML selects the current build. Keep large assets cacheable.
        if path in ("", ".", "index.html", "flutter_bootstrap.js", "flutter_service_worker.js"):
            response.headers["Cache-Control"] = "no-store"
        return response


def create_app(database_path=WEB_DATABASE_PATH, flutter_directory=FLUTTER_WEB_DIRECTORY, *, demo=False):
    @asynccontextmanager
    async def lifespan(app):
        try:
            with closing(connect_web_database(database_path)):
                pass
        except (sqlite3.Error, ValueError) as error:
            raise RuntimeError(
                f"Could not open the BalanceManager web database at {database_path}. "
                "Set it up with python -m database --init-web --cash 5000 "
                "using your starting cash in whole yen."
            ) from error
        yield

    app = FastAPI(title="BalanceManager", lifespan=lifespan)
    goal_api.install(app,database_path,lambda: ledger_today(),valid_date)
    app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")
    has_flutter = flutter_directory is not None and (flutter_directory / "index.html").is_file()
    if has_flutter:
        app.mount("/app", FlutterFiles(directory=flutter_directory, html=True), name="flutter")

    @app.get("/", response_class=HTMLResponse)
    def home(request: Request):
        if has_flutter:
            return RedirectResponse(url="/app/")
        return dashboard(request)

    @app.get("/api/dashboard")
    def dashboard_data(history: bool = False, deleted: bool = False, include_trash: bool = False):
        with closing(connect_web_database(database_path)) as connection:
            connection.execute("BEGIN")
            scope = None if history and include_trash else history and deleted
            rows = get_transactions(connection, limit=-1 if history else 10, deleted=scope, details=True)
            groups = payments.breakdown(connection)
            payload = {
                **({"demo": True} if demo else {}),
                "balance": str(get_total_balance(connection)),
                "today": ledger_today(),
                "accounts": account_details(connection),
                "transactions": [payments.detail(transaction_json(row),groups) for row in rows],
            }
        return JSONResponse(payload, headers={"Cache-Control": "no-store"})

    @app.get("/api/reports")
    def report_data(
        year: Annotated[int | None, Query(ge=1, le=9998)] = None,
        month: Annotated[int | None, Query(ge=1, le=12)] = None,
    ):
        try:
            with closing(connect_web_database(database_path)) as connection:
                connection.execute("BEGIN")
                report = get_period_report(connection, year, month)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error

        spending = sorted(report.pop("spending_by_memo").items(), key=lambda pair: (-pair[1], pair[0]))
        report["spending_by_memo"] = [{"memo": memo, "amount": str(amount)} for memo, amount in spending[:5]]
        if len(spending) > 5:
            remainder = sum(amount for _, amount in spending[5:])
            report["spending_by_memo"].append({"memo": None, "amount": str(remainder)})
        report["opening_balance"] = str(report["opening_balance"])
        report["closing_balance"] = str(report["closing_balance"])
        report["totals"] = {key: str(value) for key, value in report["totals"].items()}
        for row in report["months"]:
            row["totals"] = {key: str(value) for key, value in row["totals"].items()}
        return JSONResponse(report, headers={"Cache-Control": "no-store"})

    @app.get("/api/recurring")
    def recurring_data():
        return load_upcoming(only_schedules=True)

    @app.get("/api/upcoming")
    def upcoming_data():
        return load_upcoming(only_schedules=False)

    def load_upcoming(only_schedules):
        today = ledger_today()
        with closing(connect_web_database(database_path)) as connection:
            with connection:
                connection.execute("BEGIN IMMEDIATE")
                recurrence.generate(connection, today)
                schedules = recurrence.schedules(connection)
                items = [] if only_schedules else get_upcoming_items(connection, today)
                accounts = get_web_accounts(connection)
        for item in items + schedules:
            for key in ("expected_amount", "actual_amount", "account_id"):
                if item.get(key) is not None:
                    item[key] = str(item[key])
        if only_schedules:
            return JSONResponse({"schedules": schedules}, headers={"Cache-Control": "no-store"})
        return JSONResponse({
            "today": today, "items": items, "schedules": schedules,
            "accounts": [{"id": str(id), "name": name, "balance": str(balance)}
                         for id, name, balance, _ in accounts],
        }, headers={"Cache-Control": "no-store"})

    def save_upcoming_data(fields, item_uuid=None, schedule_uuid=None):
        due_date = fields.due_date.strip()
        expected_text = (fields.expected_amount or "").strip()
        account_text = (fields.account_id or "").strip()
        expected_amount = positive_integer(expected_text)
        account_id = positive_integer(account_text)
        errors = {}
        repeating = fields.frequency != "never"
        interval = positive_integer(fields.interval)
        limit = positive_integer(fields.occurrence_limit)
        end = fields.end_date.strip()
        if repeating:
            if item_uuid:
                errors["transaction"] = "Edit recurrence from the Recurring tab."
            if not interval:
                errors["interval"] = "Enter a positive whole number."
            if fields.occurrence_limit and not limit:
                errors["occurrence_limit"] = "Enter a positive whole number."
            if end and (not valid_date(end) or end < due_date or limit):
                errors["end_date"] = "Choose a valid end date on or after the start, or a count."
        elif schedule_uuid:
            errors["transaction"] = "Choose a repeat frequency."
        if not valid_date(due_date):
            errors["due_date"] = "Enter a valid due date."
        if expected_text and expected_amount is None:
            errors["expected_amount"] = "Enter a positive whole-yen amount."
        with closing(connect_web_database(database_path)) as connection:
            if account_text and (account_id is None or not active_account(connection, account_id)):
                errors["account_id"] = "Choose an existing account."
            if errors:
                return JSONResponse({"errors": errors}, status_code=422)
            try:
                values = (
                    fields.kind, due_date, expected_amount, fields.description.strip(), account_id,
                )
                if repeating:
                    result = recurrence.change(
                        connection, ledger_today(), "edit" if schedule_uuid else "create",
                        schedule_uuid, (*values, fields.frequency, interval, end or None, limit),
                    )
                else:
                    result = save_upcoming_item(connection, values, item_uuid)
            except sqlite3.IntegrityError as error:
                raise HTTPException(409, "The selected account is no longer available.") from error
        if result is None:
            raise HTTPException(409, "This item is no longer pending.")

    @app.post("/api/upcoming", status_code=204)
    def create_upcoming(fields: UpcomingFields):
        return save_upcoming_data(fields)

    @app.put("/api/upcoming/{item_uuid}", status_code=204)
    def edit_upcoming(item_uuid: UUID, fields: UpcomingFields):
        return save_upcoming_data(fields, str(item_uuid))

    @app.put("/api/recurring/{schedule_uuid}", status_code=204)
    def edit_schedule(schedule_uuid: UUID, fields: UpcomingFields):
        return save_upcoming_data(fields, schedule_uuid=str(schedule_uuid))

    @app.post("/api/recurring/{schedule_uuid}/{action}", status_code=204)
    def change_schedule(schedule_uuid: UUID, action: Literal["pause", "resume", "end"]):
        with closing(connect_web_database(database_path)) as connection:
            if not recurrence.change(connection, ledger_today(), action, str(schedule_uuid)):
                raise HTTPException(409, "This schedule is no longer available for that action.")

    @app.post("/api/upcoming/{item_uuid}/skip", status_code=204)
    def skip_occurrence(item_uuid: UUID):
        with closing(connect_web_database(database_path)) as connection, connection:
            if not connection.execute("""
                UPDATE upcoming_items SET status='skipped'
                WHERE uuid=? AND status='pending' AND schedule_uuid IS NOT NULL
            """, (str(item_uuid),)).rowcount:
                raise HTTPException(409, "This occurrence is no longer pending.")

    @app.post("/api/upcoming/{item_uuid}/cancel", status_code=204)
    def cancel_upcoming(item_uuid: UUID):
        with closing(connect_web_database(database_path)) as connection:
            if not cancel_upcoming_item(connection, str(item_uuid)):
                raise HTTPException(409, "This item is no longer pending.")

    @app.post("/api/upcoming/{item_uuid}/confirm")
    def confirm_upcoming(item_uuid: UUID, fields: ConfirmationFields):
        with closing(connect_web_database(database_path)) as connection:
            connection.execute("BEGIN IMMEDIATE")
            item = upcoming_confirmation(connection, str(item_uuid))
            if item is None:
                raise HTTPException(404, "This upcoming item could not be found.")
            if item[0] == "confirmed":
                return {"transaction_uuid": item[1]}
            if item[0] != "pending":
                raise HTTPException(409, "This item was cancelled.")

            today = ledger_today()
            actual_date = (fields.actual_date or "").strip() or today
            amount = positive_integer(fields.amount)
            account_id = positive_integer(fields.account_id)
            errors = {}
            if not valid_date(actual_date) or actual_date > today:
                errors["actual_date"] = "Enter today’s date or an earlier date."
            if amount is None:
                errors["amount"] = "Enter the actual amount in positive whole yen."
            if account_id is None or not active_account(connection, account_id):
                errors["account_id"] = "Choose an existing account."
            check_history(connection, errors, fields.acknowledge, actual_date, account_id, positive_integer(fields.funding.other or ""))
            if errors:
                return JSONResponse({"errors": errors}, status_code=422)
            try:
                transaction_uuid = confirm_upcoming_item(connection, str(item_uuid), amount, actual_date, account_id, funding=fields.funding.model_dump())
            except sqlite3.IntegrityError as error:
                raise HTTPException(409, "The account is unavailable or its balance would be outside the supported range.") from error
            if transaction_uuid is None:
                raise HTTPException(409, "This item is no longer pending.")
            return {"transaction_uuid": transaction_uuid}

    @app.post("/api/goals/{key}/purchase", status_code=204)
    def purchase_goal(key: UUID, fields: TransactionFields):
        if fields.date > ledger_today():
            return JSONResponse({"errors": {"date": "Choose today or an earlier date."}}, status_code=422)
        with closing(connect_web_database(database_path)) as connection:
            errors = save_transaction(connection, fields, purchase_goal=key)
        if errors:
            return JSONResponse({"errors": errors}, status_code=422)

    @app.post("/api/expenses", status_code=204)
    def add_expense_data(fields: TransactionFields):
        with closing(connect_web_database(database_path)) as connection:
            errors = save_transaction(connection, fields)
        if errors:
            return JSONResponse({"errors": errors}, status_code=422)

    @app.post("/api/transactions", status_code=204)
    def add_transaction_data(fields: NewTransactionFields):
        with closing(connect_web_database(database_path)) as connection:
            errors = save_transaction(connection, fields, kind=fields.kind)
        if errors:
            return JSONResponse({"errors": errors}, status_code=422)

    @app.put("/api/transactions/{transaction_id}", status_code=204)
    def edit_transaction_data(transaction_id: TransactionId, fields: TransactionFields):
        with closing(connect_web_database(database_path)) as connection:
            errors = save_transaction(connection, fields, transaction_id)
        if errors:
            return JSONResponse({"errors": errors}, status_code=422)

    def change_transaction_deletion(transaction_id, operation, fields):
        try:
            with closing(connect_web_database(database_path)) as connection:
                changed = operation(connection, transaction_id, funding=fields.funding.model_dump())
        except InsufficientFunds as error:
            raise HTTPException(409, str(error)) from error
        except sqlite3.IntegrityError as error:
            if "Reactivate" in str(error) or "permanent" in str(error):
                raise HTTPException(409, str(error)) from error
            raise HTTPException(409, "This change would put an account balance outside the supported range.") from error
        if not changed:
            raise HTTPException(404, "This transaction is no longer available.")

    @app.delete("/api/transactions/{transaction_id}", status_code=204)
    def delete_transaction_data(transaction_id: TransactionId, fields:goal_api.WithFunding=goal_api.WithFunding()):
        change_transaction_deletion(transaction_id, delete_transaction_by_id, fields)

    @app.post("/api/transactions/{transaction_id}/restore", status_code=204)
    def restore_transaction_data(transaction_id: TransactionId, fields:goal_api.WithFunding=goal_api.WithFunding()):
        change_transaction_deletion(transaction_id, restore_transaction_by_id, fields)

    @app.delete("/api/transactions/{transaction_id}/permanent", status_code=204)
    def permanently_delete_transaction_data(transaction_id: TransactionId, fields:goal_api.WithFunding=goal_api.WithFunding()):
        change_transaction_deletion(transaction_id, permanently_delete_transaction, fields)

    @app.post("/api/accounts", status_code=204)
    def add_account_data(fields: AccountFields):
        with closing(connect_web_database(database_path)) as connection:
            errors = save_account(connection, fields)
        if errors:
            return JSONResponse({"errors": errors}, status_code=422)

    @app.put("/api/accounts/{account_id}", status_code=204)
    def edit_account(account_id: TransactionId, fields: AccountEdit):
        if not fields.name.strip():
            raise HTTPException(422, "Enter an account name.")
        with closing(connect_web_database(database_path)) as db, db:
            try:
                changed = db.execute("""UPDATE accounts SET name=?, description=?, category=?, needs_review=0
                    WHERE id=? AND active=1 AND kind='personal'""",
                    (fields.name.strip(), fields.description.strip(), fields.category, account_id))
            except sqlite3.IntegrityError as error:
                raise HTTPException(409, "Use a unique name and keep the Cash type fixed.") from error
            if not changed.rowcount:
                raise HTTPException(409, "Only active accounts can be edited.")

    @app.post("/api/accounts/classify", status_code=204)
    def classify_accounts(choices: dict[str, Category]):
        with closing(connect_web_database(database_path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            eligible = {str(row[0]) for row in db.execute(
                "SELECT id FROM accounts WHERE needs_review=1 AND active=1 AND is_cash=0")}
            if not choices.keys() <= eligible:
                raise HTTPException(409, "Account types changed. Reload Accounts.")
            db.executemany("UPDATE accounts SET category=?, needs_review=0 WHERE id=?",
                           [(choices.get(key, "other"), key) for key in eligible])

    @app.post("/api/accounts/{account_id}/adjust", status_code=204)
    def adjust(account_id: TransactionId, fields: AdjustmentFields):
        expected, actual = whole_yen(fields.expected_balance), whole_yen(fields.actual_balance)
        if expected is None or actual is None:
            raise HTTPException(422, "Enter a balance in whole yen.")
        with closing(connect_web_database(database_path)) as db:
            try:
                record_adjustment(db, account_id, expected, actual, fields.reason, funding=fields.funding.model_dump())
            except (ValueError, sqlite3.IntegrityError) as error:
                raise HTTPException(409, str(error)) from error

    @app.post("/api/accounts/{account_id}/status", status_code=204)
    def change_status(account_id: TransactionId, fields: StatusFields):
        with closing(connect_web_database(database_path)) as db:
            try:
                set_account_active(db, account_id, fields.active, whole_yen(fields.expected_balance),
                                   int(fields.expected_total), funding=fields.funding.model_dump())
            except (ValueError, sqlite3.IntegrityError) as error:
                raise HTTPException(409, str(error)) from error

    def render_page(request, connection, values, errors=None, status_code=200):
        connection.execute("BEGIN")
        balance = get_total_balance(connection)
        accounts = get_web_accounts(connection)
        transactions = get_transactions(connection, limit=10, movements=True)
        return templates.TemplateResponse(
            request=request,
            name="balance.html",
            context={
                "balance": balance,
                "accounts": accounts,
                "transactions": transactions,
                "values": values,
                "max_year": int(ledger_today()[:4]) + 10,
                "errors": errors or {},
            },
            status_code=status_code,
        )

    @app.get("/classic", response_class=HTMLResponse)
    def dashboard(request: Request):
        values = {"account_id": "", "amount": "", "description": "", "date": ledger_today()}
        with closing(connect_web_database(database_path)) as connection:
            return render_page(request, connection, values)

    @app.post("/expenses", response_class=HTMLResponse)
    def add_expense(
        request: Request,
        account_id: Annotated[str, Form()] = "",
        amount: Annotated[str, Form()] = "",
        expense_date: Annotated[str, Form(alias="date")] = "",
        acknowledge: Annotated[bool, Form()] = False,
        description: Annotated[str, Form()] = "",
    ):
        fields = TransactionFields(acknowledge=acknowledge, account_id=account_id, amount=amount, date=expense_date, description=description)
        with closing(connect_web_database(database_path)) as connection:
            errors = save_transaction(connection, fields)
            if errors:
                return render_page(request, connection, fields.model_dump(), errors, status_code=422)

        return RedirectResponse(url=request.url_for("dashboard"), status_code=303)

    def render_accounts(request, connection, values, errors=None):
        return templates.TemplateResponse(
            request=request,
            name="accounts.html",
            context={
                "accounts": get_web_accounts(connection),
                "values": values,
                "errors": errors or {},
            },
            status_code=422 if errors else 200,
        )

    @app.get("/accounts", response_class=HTMLResponse)
    def accounts_home(request: Request):
        if has_flutter:
            return RedirectResponse(url="/app/#accounts")
        return accounts_page(request)

    @app.get("/classic/accounts", response_class=HTMLResponse)
    def accounts_page(request: Request):
        with closing(connect_web_database(database_path)) as connection:
            return render_accounts(request, connection, {"name": "", "balance": "0"})

    @app.post("/accounts", response_class=HTMLResponse)
    def add_account(
        request: Request,
        name: Annotated[str, Form()] = "",
        balance: Annotated[str, Form()] = "",
    ):
        fields = AccountFields(name=name, balance=balance)
        with closing(connect_web_database(database_path)) as connection:
            errors = save_account(connection, fields)
            if errors:
                return render_accounts(request, connection, fields.model_dump(), errors)

        return RedirectResponse(url=request.url_for("accounts_page"), status_code=303)

    return app


app = create_app()
