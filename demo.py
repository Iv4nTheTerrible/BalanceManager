"""Start the school exhibit with a fresh, disposable ledger."""
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import uvicorn

import database
from web_app import FLUTTER_WEB_DIRECTORY, create_app


@contextmanager
def demo_ledger():
    with TemporaryDirectory(prefix="balancemanager-demo-") as directory:
        path = Path(directory) / "demo.db"
        database.initialize_web_database(30000, path)
        with closing(database.connect_web_database(path)) as connection:
            cash = database.get_web_accounts(connection)[0][0]
            database.insert_account(connection, "銀行口座", 0, "bank")
            today = database.ledger_today()
            for memo, amount in [("昼食", 800), ("電車代", 400), ("書籍", 1800)]:
                database.insert_transaction(connection, "expense", amount, memo, today, cash)
            database.save_upcoming_item(connection, ("expense", today, 3000, "携帯料金", cash))
        yield path


if __name__ == "__main__":
    if not (FLUTTER_WEB_DIRECTORY / "index.html").is_file():
        raise SystemExit("先に README の手順で Flutter Web をビルドしてください。")
    with demo_ledger() as path:
        uvicorn.run(create_app(path, demo=True), host="127.0.0.1", port=8001)
