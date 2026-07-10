"""
migrate_modifier_inventory.py
----------------------
adds modifier inventory mapping columns to modifiers table.
"""
from app import create_app
from extensions import db
import sqlalchemy as sa

app = create_app()
with app.app_context():
    with db.engine.connect() as conn:
        result = conn.execute(sa.text('PRAGMA table_info(modifiers)'))
        existing = {row[1] for row in result.fetchall()}

        migrations = [
            ('ingredient_id', 'ALTER TABLE modifiers ADD COLUMN ingredient_id INTEGER REFERENCES ingredients(ingredient_id)'),
            ('qty_used',      'ALTER TABLE modifiers ADD COLUMN qty_used NUMERIC(10, 4)'),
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
