import sqlite3
from contextlib import asynccontextmanager, closing
from datetime import date
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from database import (
    WEB_DATABASE_PATH,
    connect_web_database,
    get_account_by_id,
    get_recent_transactions,
    get_total_balance,
    get_web_accounts,
    insert_account,
    insert_transaction,
)


ROOT = Path(__file__).resolve().parent
FLUTTER_WEB_DIRECTORY = ROOT / "flutter_web" / "build" / "web"
templates = Jinja2Templates(directory=ROOT / "templates")
MAX_SQLITE_INTEGER = 2**63 - 1


class ExpenseFields(BaseModel):
    account_id: str = ""
    amount: str = ""
    date: str = ""
    description: str = ""


class AccountFields(BaseModel):
    name: str = ""
    balance: str = ""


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


def save_expense(connection, fields):
    account_id = positive_integer(fields.account_id)
    amount = positive_integer(fields.amount)
    errors = {}
    if amount is None:
        errors["amount"] = "Enter a positive whole-yen amount."
    try:
        parsed_date = date.fromisoformat(fields.date).isoformat()
        if parsed_date != fields.date:
            raise ValueError
    except ValueError:
        errors["date"] = "Enter a valid date."
    if account_id is None or get_account_by_id(connection, account_id) is None:
        errors["account_id"] = "Choose an existing account."
    if errors:
        return errors

    try:
        insert_transaction(connection, "expense", amount, fields.description.strip(), parsed_date, account_id)
    except sqlite3.IntegrityError:
        if get_account_by_id(connection, account_id) is None:
            errors["account_id"] = "Choose an existing account."
        else:
            errors["amount"] = "This expense would put the account balance outside the supported range."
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
            insert_account(connection, fields.name, balance)
    except sqlite3.IntegrityError:
        errors["name"] = "An account with this name already exists."
    return errors


def create_app(database_path=WEB_DATABASE_PATH, flutter_directory=FLUTTER_WEB_DIRECTORY):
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
    app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")
    has_flutter = flutter_directory is not None and (flutter_directory / "index.html").is_file()
    if has_flutter:
        app.mount("/app", StaticFiles(directory=flutter_directory, html=True), name="flutter")

    @app.get("/", response_class=HTMLResponse)
    def home(request: Request):
        if has_flutter:
            return RedirectResponse(url="/app/")
        return dashboard(request)

    @app.get("/api/dashboard")
    def dashboard_data():
        with closing(connect_web_database(database_path)) as connection:
            connection.execute("BEGIN")
            payload = {
                "balance": str(get_total_balance(connection)),
                "today": date.today().isoformat(),
                "accounts": [
                    {"id": str(id), "name": name, "balance": str(balance), "kind": kind}
                    for id, name, balance, kind in get_web_accounts(connection)
                ],
                "transactions": [
                    {"kind": kind, "amount": str(amount), "description": description,
                     "date": date_text, "account_name": account_name}
                    for _, kind, amount, description, date_text, _, account_name in get_recent_transactions(connection)
                ],
            }
        return JSONResponse(payload, headers={"Cache-Control": "no-store"})

    @app.post("/api/expenses", status_code=204)
    def add_expense_data(fields: ExpenseFields):
        with closing(connect_web_database(database_path)) as connection:
            errors = save_expense(connection, fields)
        if errors:
            return JSONResponse({"errors": errors}, status_code=422)

    @app.post("/api/accounts", status_code=204)
    def add_account_data(fields: AccountFields):
        with closing(connect_web_database(database_path)) as connection:
            errors = save_account(connection, fields)
        if errors:
            return JSONResponse({"errors": errors}, status_code=422)

    def render_page(request, connection, values, errors=None, status_code=200):
        connection.execute("BEGIN")
        balance = get_total_balance(connection)
        accounts = get_web_accounts(connection)
        transactions = get_recent_transactions(connection)
        return templates.TemplateResponse(
            request=request,
            name="balance.html",
            context={
                "balance": balance,
                "accounts": accounts,
                "transactions": transactions,
                "values": values,
                "errors": errors or {},
            },
            status_code=status_code,
        )

    @app.get("/classic", response_class=HTMLResponse)
    def dashboard(request: Request):
        values = {"account_id": "", "amount": "", "description": "", "date": date.today().isoformat()}
        with closing(connect_web_database(database_path)) as connection:
            return render_page(request, connection, values)

    @app.post("/expenses", response_class=HTMLResponse)
    def add_expense(
        request: Request,
        account_id: Annotated[str, Form()] = "",
        amount: Annotated[str, Form()] = "",
        expense_date: Annotated[str, Form(alias="date")] = "",
        description: Annotated[str, Form()] = "",
    ):
        fields = ExpenseFields(account_id=account_id, amount=amount, date=expense_date, description=description)
        with closing(connect_web_database(database_path)) as connection:
            errors = save_expense(connection, fields)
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
