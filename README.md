# BalanceManager

BalanceManager is a personal finance application written in Python. It records income and expenses in a local SQLite database and includes both a desktop interface and a command-line interface.

This project began as a Python learning exercise and is being developed gradually into a larger personal finance application.

## Features

- Add income and expense transactions
- View saved transactions
- Calculate the current balance
- Edit transaction type, amount, description, and date
- Delete transactions with confirmation
- Validate menu choices, amounts, and transaction types
- Save data locally in SQLite
- Use a desktop interface built with Tkinter
- Automated tests for the main behavior

## Requirements

- Python 3.10 or newer
- No third-party packages are required

## Running the application

Clone the repository and enter its directory:

```bash
git clone https://github.com/Iv4nTheTerrible/BalanceManager.git
cd BalanceManager
```

Run the desktop interface:

```bash
python desktop_ui.py
```

Run the command-line interface:

```bash
python BalanceManager.py
```

Depending on your Python installation, the command may instead be:

```bash
py BalanceManager.py
```

The desktop and command-line interfaces use `balance_manager.db`.

### Local web interface

From the project directory, install the Python web dependencies. Run the
database setup command if you haven't already initialized BalanceManager.

```powershell
python -m pip install -r requirements-web.txt
python -m database --init-web --cash 5000
```

Replace `5000` with your starting physical cash in whole yen. Setup creates
`balance_manager_v2.db` with a **Cash** account. Running setup
again preserves your saved balances and transactions.

With the Flutter SDK on your path, build the browser UI and start FastAPI:

```powershell
Push-Location flutter_web
flutter pub get
flutter build web --base-href /app/ --no-web-resources-cdn
Pop-Location
python -m uvicorn web_app:app --host 127.0.0.1
```

Open [BalanceManager](http://127.0.0.1:8000) to view the total and add transactions.
Use the menu in the upper-left corner to switch pages. The current page title
and theme switch stay visible on small screens.

Choose **In** for money received or **Out** for money spent.
Choose **Others** to log a payment made with someone else's money. It
appears in **Recent transactions** and **Transactions** and leaves your total unchanged. On startup,
existing entries from **Payments for others** move to this category.

Choose **Transfer** to move whole yen between two different accounts.
The source must have sufficient funds. Moving money into Cash appears as
**Withdraw** and moving money out of Cash appears as **Deposit**. Each
movement appears once and leaves your total, income and spending unchanged.
Editing, moving to Trash and restoring recalculate both sides together. If
a reversal would overdraw an account, the app identifies that account and
keeps the movement unchanged.

**Recent transactions** shows the 10 most recently added entries outside Trash,
ordered by when they were added. The date you enter can be earlier or later
than the other dates in the list.

Open **Accounts** to add a bank account, digital wallet, savings account or
other account. The starting balance defaults to zero. The first visit after
upgrading offers a one-time review of existing accounts. Skip or leave a type
blank to use Other. Cash can be renamed but stays active with its original role.

Use an account's three-dot menu to edit details, adjust its balance or open
**History**. History opens Transactions with **All** selected, including Trash
and both directions of transfers. Combine description, account, type, date and
amount filters. Ranges include both endpoints and amounts use absolute yen.
The default order is newest transaction date first.

**Adjust balance** records the difference between the current and actual balance
with a required reason and today's date in Japan. Corrections require a new
adjustment. Backdated entries may overlap a later adjustment. Review the warning
before choosing **Save anyway**. Reports show adjustments and account status
changes separately from income, spending and net cash flow.

**Deactivate** excludes the account from the total immediately and clears its
assignments on pending items and recurring schedules. Existing transactions
remain searchable and read-only, including Trash and both sides of transfers.
Reactivation includes the balance again and leaves cleared assignments empty.
Reports use the account status on each date, preserving earlier periods.

Use **Transactions** to edit or delete unlocked entries. Deleted entries move to
**Trash** and their effect on the balance is reversed. Restoring an entry
applies its balance change again. Choose **Delete permanently** in Trash and
confirm to erase an entry from the ledger.

On startup, FastAPI gives existing accounts and transactions stable UUIDs and
infers opening balances from the saved account balances and active transactions.

Open **Reports** for monthly and annual totals across your accounts. The report
uses transaction dates and Japan calendar periods. It refreshes from the ledger
each time you return to Reports, so correcting a date also updates past periods.

Use **Upcoming** to schedule an **In** or **Out** with a due date. Leave the
expected amount blank if you only know when it is due. Enter the actual amount
and choose an account when confirming. A blank actual date uses today in Japan.

**Repeat** defaults to **Never**. Choose a frequency for recurring items,
with an optional end date or occurrence count. **Pending** shows overdue
occurrences and the next 30 days, plus all one-time items. Opening Upcoming
catches up missed dates without posting money. Skips count toward a schedule's
limit. Paused dates do not. Use **Recurring** to edit, pause, resume or end a
schedule. Individual edits survive schedule changes and pauses.

Dates run from January 1, 1900 through December 31 ten years beyond the current
year in Japan. Confirmations accept actual dates through today.

Use the sun or moon button in the header to switch between light and dark mode.

FastAPI serves the Flutter build and the JSON API from the same local address.
The earlier browser page is available at `/classic` and opens by default when
the Flutter build is missing.

## Local data

Transactions are stored in `balance_manager.db` on the user's computer. This file is ignored by Git so personal financial information is not accidentally committed to the repository.

## Running the tests

Run the automated test suite with:

```bash
python -m unittest -v
```

The tests use in-memory databases and mock data. They do not modify the user's real `balance_manager.db` file.

To include the web page tests, install the web dependencies and `httpx` before
running the suite. The web tests initialize a temporary SQLite file.

## Current version

Version 1.0 is the first complete command-line release. The current development branch adds SQLite storage and a Tkinter desktop interface.
