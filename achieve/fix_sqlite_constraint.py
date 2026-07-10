"""
fix_sqlite_constraint.py
Recreates the order_items table to fix the CHECK constraint in SQLite.
"""
from app import create_app
from extensions import db
import sqlalchemy as sa
import logging

app = create_app()

with app.app_context():
    with db.engine.connect() as conn:
        print("Starting table migration...")
        try:
            # 1. Check if order_items_old already exists
            res = conn.execute(sa.text("SELECT count(*) FROM sqlite_master WHERE type='table' AND name='order_items_old'")).scalar()
            if res > 0:
                print("order_items_old already exists (previous partial run).")
                # Ensure order_items does not exist if we already have old
                res2 = conn.execute(sa.text("SELECT count(*) FROM sqlite_master WHERE type='table' AND name='order_items'")).scalar()
                if res2 > 0:
                     print("Both order_items and order_items_old exist. Dropping empty order_items...")
                     conn.execute(sa.text("DROP TABLE order_items"))
            else:
                # 1. Rename existing table
                conn.execute(sa.text("ALTER TABLE order_items RENAME TO order_items_old"))
                print("Renamed order_items to order_items_old")
            
            # Drop old indexes so they can be recreated
            conn.execute(sa.text("DROP INDEX IF EXISTS ix_oi_order_id"))
            conn.execute(sa.text("DROP INDEX IF EXISTS ix_oi_status"))
            conn.execute(sa.text("DROP INDEX IF EXISTS ix_order_items_order_item_status"))
            
            # 2. Create new tables based on current metadata
            from app.models.operations import OrderItem
            OrderItem.__table__.create(db.engine)
            print("Created new order_items table with updated constraints")
            
            # 3. Copy data
            result = conn.execute(sa.text("PRAGMA table_info(order_items_old)"))
            columns = [row[1] for row in result.fetchall()]
            col_list = ", ".join(columns)
            
            conn.execute(sa.text(f"INSERT INTO order_items ({col_list}) SELECT {col_list} FROM order_items_old"))
            print(f"Copied data to new table. Columns: {col_list}")
            
            # 4. Drop old table
            conn.execute(sa.text("DROP TABLE order_items_old"))
            print("Dropped order_items_old")
            
            conn.commit()
            print("Migration successful!")
        except Exception as e:
            conn.rollback()
            print(f"Migration failed: {e}")
