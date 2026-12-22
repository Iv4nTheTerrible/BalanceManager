"""Start the school exhibit with a fresh, disposable ledger."""
from contextlib import closing, contextmanager
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

import uvicorn

import database
from goal_reports import shift
from web_app import FLUTTER_WEB_DIRECTORY, create_app


def seed_history(connection, cash, today):
    # Each month's part-time pay is ¥25,000. Earlier savings cover later spending,
    # leaving the exhibit's original ¥30,000 in cash at the start of this month.
    budgets = (12, 14, 16, 16, 18, 20, 22, 24, 26, 27, 29, 31, 36, 39, 45)
    start = shift(date.fromisoformat(today).replace(day=1), -len(budgets))
    with connection:
        connection.execute("UPDATE accounts SET opening_date=? WHERE id=?", (start.isoformat(), cash))
    for index, thousands in enumerate(budgets):
        month = shift(start, index)
        database.insert_transaction(connection, "income", 25000, "アルバイト代", month.isoformat(), cash)
        # Split each month's expenses over school days and weekends.
        for day, memo, percent in [
            (2, "食料品", 20), (5, "電車代", 12), (8, "昼食", 5),
            (11, "書籍", 8), (14, "食料品", 18), (17, "日用品", 10),
            (20, "昼食", 5), (23, "映画" if index % 2 else "カフェ", 7),
            (26, "衣服" if index % 3 else "教材", 15),
        ]:
            database.insert_transaction(connection, "expense", thousands * 10 * percent,
                                        memo, month.replace(day=day).isoformat(), cash)


@contextmanager
def demo_ledger():
    with TemporaryDirectory(prefix="balancemanager-demo-") as directory:
        path = Path(directory) / "demo.db"
        database.initialize_web_database(30000, path)
        with closing(database.connect_web_database(path)) as connection:
            cash = database.get_web_accounts(connection)[0][0]
            database.insert_account(connection, "銀行口座", 0, "bank")
            today = database.ledger_today()
            seed_history(connection, cash, today)
            for memo, amount in [("昼食", 800), ("電車代", 400), ("書籍", 1800)]:
                database.insert_transaction(connection, "expense", amount, memo, today, cash)
            database.save_upcoming_item(connection, ("expense", today, 3000, "携帯料金", cash))
        yield path


if __name__ == "__main__":
    if not (FLUTTER_WEB_DIRECTORY / "index.html").is_file():
        raise SystemExit("先に README の手順で Flutter Web をビルドしてください。")
    with demo_ledger() as path:
        uvicorn.run(create_app(path, demo=True), host="127.0.0.1", port=8001)
