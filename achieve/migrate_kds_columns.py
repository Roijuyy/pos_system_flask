"""
migrate_kds_columns.py
----------------------
One-shot migration script: adds KDS workflow columns to order_items.

Adds:
  - started_at  DATETIME  — when kitchen began preparing the item
  - ready_at    DATETIME  — when kitchen marked the item ready

Run once per environment:
  python migrate_kds_columns.py
"""
from app import create_app
from extensions import db
import sqlalchemy as sa

app = create_app()
with app.app_context():
    with db.engine.connect() as conn:
        result = conn.execute(sa.text('PRAGMA table_info(order_items)'))
        existing = {row[1] for row in result.fetchall()}

        migrations = [
            ('started_at', 'ALTER TABLE order_items ADD COLUMN started_at DATETIME'),
            ('ready_at',   'ALTER TABLE order_items ADD COLUMN ready_at DATETIME'),
        ]

        applied = 0
        for col, stmt in migrations:
            if col not in existing:
                conn.execute(sa.text(stmt))
                print(f'[+] Added column: {col}')
                applied += 1
            else:
                print(f'[=] Already exists: {col}')

        conn.commit()
        print(f'\nDone. {applied} column(s) added.')
