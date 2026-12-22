# BalanceManager

自分のお金を管理するために作った家計簿アプリです。日々の支出を振り返り、次の支払いに備えて、あといくら使えるかを確認できます。

BalanceManager is a school project built with Flutter Web, FastAPI and SQLite.
It tracks spending in Japanese yen and keeps upcoming payments separate from
the current balance until you confirm them. The app starts in Japanese. To switch to English, open 設定 and choose English under 言語 / Language.

## [Try the browser demo ↗](https://iv4ntheterrible.github.io/BalanceManager/)

**The browser demo includes only some features of the full app.** Run the app locally to try all features, including transfers between accounts and savings goals.

No installation or sign-in needed for the browser demo. Add expenses, confirm the phone bill, compare spending averages and explore monthly reports. Changes stay in this tab and reset on refresh. Choose **English** at the top of the preview to switch languages.

**Try adding the prefilled ¥900 lunch.** The daily average over the last 30 days rises by ¥30.

## Full app demo

<p>
  <img src="docs/images/home.png" width="310" alt="Home with the remaining balance">
  <img src="docs/images/reports.png" width="310" alt="Monthly spending by memo">
</p>

The demo starts with ¥27,000 left after lunch, train fare and books. Confirm the pending ¥3,000 phone bill to bring the balance to ¥24,000. The monthly and annual pie charts group expenses by memo and combine all but the five largest groups into one slice. Transfers and pending payments are excluded.

The demo includes 15 previous months of part-time pay and expenses. In Reports, switch the expense average between 30 days, 3 months, 6 months, a year and all history.

Follow [Run locally](#run-locally) to install dependencies and build Flutter Web. Skip the `python -m database` step and replace the final `python -m uvicorn` command with:

```powershell
python -m demo
```

Open [the local demo](http://127.0.0.1:8001/). It uses a temporary database separate from your regular ledger. Press Ctrl+C and restart the demo to reset the example.

## Run locally

Use Python 3.11 or newer and the Flutter SDK with Dart 3.10 or newer.
From the repository root, create a virtual environment and initialize a sample
ledger. These commands use PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-web.txt
python -m database --init-web --cash 30000
```

This creates a local Cash account with ¥30,000. Running setup again keeps existing
balances. The SQLite file stays on your computer and is excluded from Git.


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

## Savings goals in Flutter

Open **Goals** from the navigation menu and select **Add goal**. Enter a name,
a target in whole yen and an optional deadline. Link one or more accounts
and review the proposed allocation. A goal reserves money within those
accounts. It does not change the total balance or create a transaction.

- **Edit goal** sets the order in which accounts contribute to a shared goal.
- **Account funding** sets each account's goal order and optional spending
  buffer. The default allocates all available money until the targets are met.
  Reordering affects future funding. Deactivating an account removes its links.
- When spending exceeds unallocated money, select the savings to release or
  use a second account. **Split payment** records two expense shares.
  **Transfer first** records a real transfer followed by one expense.
  History shows a single purchase and handles edits and Trash as a group.
- Fully funded goals keep their reservations until you complete them.
  On an active goal, select **Record purchase** or **⋮ → Complete goal**.
  Review the price, date and payment
  account to record an Out transaction and complete the goal together.
  Turn off **Record expense** if you already entered the purchase.
  Moving the linked purchase to Trash reopens the goal when safe.
- Dated goals compare actual saving history with a separate Upcoming projection.
  A missing amount or unresolved payment can make the projection uncertain.
  Reports shows rolling Out averages. Monthly is a 30-day estimate.


## Tests

Run these commands from the repository root with the virtual environment active.
Tests use temporary SQLite files.

```powershell
python -m pip install httpx==0.28.1
python -m unittest discover -v
```
