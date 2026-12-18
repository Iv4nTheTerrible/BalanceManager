"""Generate pending items only. The ledger owns confirmation and balances."""
from calendar import monthrange
from datetime import date, timedelta
from uuid import UUID, uuid4, uuid5


def create_schema(db):
    db.execute("""
        CREATE TABLE recurring_schedules (
            uuid TEXT PRIMARY KEY NOT NULL,
            kind TEXT NOT NULL CHECK(kind IN ('income','expense')),
            due_date TEXT NOT NULL,
            expected_amount INTEGER CHECK(expected_amount > 0),
            description TEXT NOT NULL,
            account_id INTEGER REFERENCES accounts(id) ON DELETE SET NULL,
            frequency TEXT NOT NULL CHECK(frequency IN ('day','week','month','year')),
            interval INTEGER NOT NULL CHECK(interval > 0),
            end_date TEXT,
            occurrence_limit INTEGER CHECK(occurrence_limit > 0),
            status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','paused','ended')),
            generated_through TEXT
        )
    """)


def dates(start, unit, interval, first, last):
    """Seek to the window and always calculate from the original anchor."""
    if unit in ('day', 'week'):
        step = interval * (7 if unit == 'week' else 1)
        offset = max(0, (first - start).days)
        offset = ((offset + step - 1) // step) * step
        while offset <= (last - start).days:
            yield start + timedelta(days=offset)
            offset += step
        return

    step = interval * (12 if unit == 'year' else 1)
    anchor = start.year * 12 + start.month - 1
    delta = first.year * 12 + first.month - 1 - anchor
    month_index = anchor + max(0, delta // step) * step
    while month_index < last.year * 12 + last.month:
        year, month = divmod(month_index, 12)
        day = min(start.day, monthrange(year, month + 1)[1])
        candidate = date(year, month + 1, day)
        if first <= candidate <= last:
            yield candidate
        month_index += step


def schedules(db):
    cursor = db.execute("""
        SELECT s.*, a.name AS account_name FROM recurring_schedules s
        LEFT JOIN accounts a ON a.id = s.account_id ORDER BY s.rowid
    """)
    keys = [col[0] for col in cursor.description]
    return [dict(zip(keys, row)) for row in cursor]


def generate(db, today):
    # Caller holds BEGIN IMMEDIATE across generation and any schedule changes.
    now = date.fromisoformat(today)
    horizon = now + timedelta(days=30)
    for s in schedules(db):
        if s['status'] != 'active':
            continue
        uid = s['uuid']
        start = date.fromisoformat(s['due_date'])
        progress = s['generated_through']
        first = date.fromisoformat(progress) + timedelta(days=1) if progress else start
        last = min(horizon, date.fromisoformat(s['end_date'])) if s['end_date'] else horizon
        limit = s['occurrence_limit']
        count, latest = db.execute(
            "SELECT count(*), max(occurrence_date) FROM upcoming_items WHERE schedule_uuid=?", (uid,)
        ).fetchone()
        for day in dates(start, s['frequency'], s['interval'], first, last):
            if limit and count >= limit:
                break
            key = day.isoformat()
            result = db.execute("""
                INSERT INTO upcoming_items
                (uuid, schedule_uuid, occurrence_date, due_date, kind, expected_amount, description, account_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(schedule_uuid, occurrence_date) DO NOTHING
            """, (str(uuid5(UUID(uid), key)), uid, key, key, s['kind'], s['expected_amount'],
                  s['description'], s['account_id']))
            count += result.rowcount
            latest = max(latest or key, key)
        ended = (s['end_date'] and s['end_date'] < today) or (limit and count >= limit and latest < today)
        if ended or progress != horizon.isoformat():
            db.execute("UPDATE recurring_schedules SET generated_through=?, status=? WHERE uuid=?",
                       (horizon.isoformat(), 'ended' if ended else 'active', uid))


def change(db, today, action, uid=None, values=None):
    with db:
        db.execute("BEGIN IMMEDIATE")
        generate(db, today)
        if action == 'create':
            uid = str(uuid4())
            db.execute("""
                INSERT INTO recurring_schedules
                (kind, due_date, expected_amount, description, account_id, frequency, interval,
                 end_date, occurrence_limit, uuid) VALUES (?,?,?,?,?,?,?,?,?,?)
            """, (*values, uid))
        else:
            row = db.execute("SELECT status FROM recurring_schedules WHERE uuid=?", (uid,)).fetchone()
            if not row or row[0] == 'ended' or (action == 'resume' and row[0] != 'paused') or (
                    action == 'pause' and row[0] != 'active'):
                return None
            # Keep history and exceptions. Rebuild only the disposable preview.
            if action != 'resume':
                db.execute("""
                    DELETE FROM upcoming_items WHERE schedule_uuid=? AND status='pending'
                    AND due_date >= ? AND (edited=0 OR ?='end')
                """, (uid, today, action))
            yesterday = (date.fromisoformat(today) - timedelta(days=1)).isoformat()
            if action == 'edit':
                db.execute("""
                    UPDATE recurring_schedules SET kind=?, due_date=?, expected_amount=?, description=?,
                    account_id=?, frequency=?, interval=?, end_date=?, occurrence_limit=?,
                    generated_through=? WHERE uuid=?
                """, (*values, yesterday, uid))
            else:
                status = {'pause': 'paused', 'resume': 'active', 'end': 'ended'}[action]
                db.execute("UPDATE recurring_schedules SET status=?, generated_through=? WHERE uuid=?",
                           (status, yesterday, uid))
        generate(db, today)
        return uid
