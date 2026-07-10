"""
verify_constraint.py
"""
from app import create_app
from extensions import db
import sqlalchemy as sa
from app.models.operations import OrderItem

app = create_app()

with app.app_context():
    # Insert a dummy item with status 'preparing' and then delete it
    with db.engine.connect() as conn:
        try:
            conn.execute(sa.text("INSERT INTO order_items (order_id, item_id, quantity, unit_price_cents, status) VALUES (NULL, NULL, 1, 0, 'preparing')"))
            print("Successfully inserted status 'preparing'")
            conn.execute(sa.text("DELETE FROM order_items WHERE status='preparing' AND order_id IS NULL"))
            conn.commit()
        except Exception as e:
            print("Failed:", e)
