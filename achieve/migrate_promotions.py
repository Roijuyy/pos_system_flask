"""
migrate_promotions.py
----------------------
One-shot migration script: creates promo_codes and scheduled_promotions tables
and adds promo_code_id and pricing columns to orders/order_items.

Run once per environment:
  python migrate_promotions.py
"""
from app import create_app
from extensions import db
import sqlalchemy as sa

app = create_app()
with app.app_context():
    with db.engine.connect() as conn:
        # Check and create promo_codes table
        inspector = sa.inspect(db.engine)
        existing_tables = inspector.get_table_names()

        if 'promo_codes' not in existing_tables:
            conn.execute(sa.text("""
                CREATE TABLE promo_codes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    code VARCHAR(50) UNIQUE NOT NULL,
                    description VARCHAR(255),
                    discount_type VARCHAR(10) NOT NULL CHECK(discount_type IN ('percent','fixed')),
                    discount_value NUMERIC(10, 2) NOT NULL,
                    min_order_cents INTEGER,
                    starts_at DATETIME,
                    ends_at DATETIME,
                    max_total_uses INTEGER,
                    max_uses_per_customer INTEGER,
                    total_uses INTEGER NOT NULL DEFAULT 0,
                    is_active BOOLEAN NOT NULL DEFAULT 1,
                    branch_id INTEGER,
                    created_by INTEGER NOT NULL,
                    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    last_used_at DATETIME
                )
            """))
            print('[+] Created table: promo_codes')
        else:
            print('[=] Table already exists: promo_codes')

        # Check and create scheduled_promotions table
        if 'scheduled_promotions' not in existing_tables:
            conn.execute(sa.text("""
                CREATE TABLE scheduled_promotions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name VARCHAR(100) NOT NULL,
                    description VARCHAR(255),
                    discount_type VARCHAR(10) NOT NULL CHECK(discount_type IN ('percent','fixed')),
                    discount_value NUMERIC(10, 2) NOT NULL,
                    applies_to_type VARCHAR(15) NOT NULL CHECK(applies_to_type IN ('item','category','order')),
                    item_id INTEGER,
                    category_id INTEGER,
                    start_date DATE NOT NULL,
                    end_date DATE NOT NULL,
                    start_time TIME,
                    end_time TIME,
                    days_of_week VARCHAR(100),
                    is_active BOOLEAN NOT NULL DEFAULT 1,
                    branch_id INTEGER,
                    created_by INTEGER NOT NULL,
                    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
            """))
            print('[+] Created table: scheduled_promotions')
        else:
            print('[=] Table already exists: scheduled_promotions')

        # Add column to orders table
        result = conn.execute(sa.text('PRAGMA table_info(orders)'))
        existing_orders_cols = {row[1] for row in result.fetchall()}
        if 'promo_code_id' not in existing_orders_cols:
            conn.execute(sa.text('ALTER TABLE orders ADD COLUMN promo_code_id INTEGER'))
            print('[+] Added orders column: promo_code_id')
        else:
            print('[=] Column already exists: orders.promo_code_id')

        # Add columns to order_items table
        result = conn.execute(sa.text('PRAGMA table_info(order_items)'))
        existing_order_items_cols = {row[1] for row in result.fetchall()}
        
        if 'original_unit_price_cents' not in existing_order_items_cols:
            conn.execute(sa.text('ALTER TABLE order_items ADD COLUMN original_unit_price_cents INTEGER'))
            print('[+] Added order_items column: original_unit_price_cents')
        else:
            print('[=] Column already exists: order_items.original_unit_price_cents')
            
        if 'discounted_unit_price_cents' not in existing_order_items_cols:
            conn.execute(sa.text('ALTER TABLE order_items ADD COLUMN discounted_unit_price_cents INTEGER'))
            print('[+] Added order_items column: discounted_unit_price_cents')
        else:
            print('[=] Column already exists: order_items.discounted_unit_price_cents')

        conn.commit()
        print('\nDone.')
