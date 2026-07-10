import pytest
import datetime
from decimal import Decimal
from app.models import (
    Ingredient, MenuItem, ItemIngredient, RecipeVersion,
    Order, OrderItem, Branch, Employee, Category, Role, DeliveryOrder
)
from extensions import db, bcrypt
from app.services import inventory_service, order_service

@pytest.fixture(autouse=True)
def setup_delivery_test_data(app_context):
    app, client = app_context
    with app.app_context():
        # Clean data to avoid conflicts
        db.session.query(OrderItem).delete()
        db.session.query(Order).delete()
        db.session.query(ItemIngredient).delete()
        db.session.query(RecipeVersion).delete()
        db.session.query(MenuItem).delete()
        db.session.query(Category).delete()
        db.session.query(Ingredient).delete()
        db.session.query(Employee).delete()
        db.session.query(Branch).delete()
        db.session.query(DeliveryOrder).delete()
        db.session.commit()

        # Create Branch
        b = Branch(name="Delivery Branch", is_active=1)
        db.session.add(b)
        db.session.commit()

        # Find or create Admin Role
        admin_role = Role.query.filter_by(role_slug='admin').first()
        if not admin_role:
            admin_role = Role(role_name="Admin", role_slug="admin")
            db.session.add(admin_role)
            db.session.commit()

        # Create Employees
        pw_hash = bcrypt.generate_password_hash("password123").decode('utf-8')
        admin_user = Employee(
            branch_id=b.branch_id, full_name="Admin User",
            email="admin@pos.com", password_hash=pw_hash,
            role_id=admin_role.role_id, is_active=1, email_verified=1
        )
        db.session.add(admin_user)
        db.session.commit()

        # Create Category
        cat = Category(name="Mains", is_active=1)
        db.session.add(cat)
        db.session.commit()

        # Create Ingredient
        beef = Ingredient(
            name="Beef", unit="kg", qty_in_stock=Decimal("10.0"),
            cost_per_unit_cents=100, reorder_level=0.1, branch_id=b.branch_id
        )
        db.session.add(beef)
        db.session.commit()

        # Create MenuItem
        burger = MenuItem(
            name="Burger", category_id=cat.category_id,
            price_cents=1000, branch_id=b.branch_id, is_active=1, is_available=1, is_available_manual=1
        )
        db.session.add(burger)
        db.session.commit()

        # Create Recipe (uses 0.5 kg beef)
        rv = RecipeVersion(
            item_id=burger.item_id, version_number=1,
            effective_from=datetime.datetime.utcnow() - datetime.timedelta(days=1),
            effective_to=None, created_by=admin_user.employee_id
        )
        db.session.add(rv)
        db.session.commit()

        ii = ItemIngredient(version_id=rv.version_id, ingredient_id=beef.ingredient_id, qty_used=Decimal("0.5"))
        db.session.add(ii)
        db.session.commit()

    yield


def test_successful_delivery_ingestion(app_context):
    app, client = app_context
    client.post('/auth/login', data={'email': 'admin@pos.com', 'password': 'password123'})

    with app.app_context():
        burger = MenuItem.query.filter_by(name="Burger").first()
        burger_id = burger.item_id

    # POST to route
    rv = client.post('/pos/api/delivery/ingest', json={
        'platform': 'grab',
        'external_order_id': 'GRAB-888',
        'customer_name': 'Alice Smith',
        'customer_phone': '555-1234',
        'delivery_address': '456 Elm St',
        'delivery_fee_cents': 350,
        'items': [
            {'item_id': burger_id, 'quantity': 2, 'notes': 'extra pickles'}
        ],
        'raw_payload': '{"metadata": "grab_raw"}'
    })
    assert rv.status_code == 200
    import json
    res = json.loads(rv.data)
    assert res['status'] == 'success'
    
    order_id = res['data']['order_id']
    with app.app_context():
        order = db.session.get(Order, order_id)
        assert order is not None
        assert order.order_type == 'delivery'
        assert order.status == 'open'
        assert len(order.items) == 1
        assert order.items[0].quantity == 2
        assert order.items[0].notes == 'extra pickles'

        del_order = DeliveryOrder.query.filter_by(external_order_id='GRAB-888').first()
        assert del_order is not None
        assert del_order.platform == 'grab'
        assert del_order.customer_name == 'Alice Smith'
        assert del_order.delivery_fee_cents == 350
        assert del_order.sync_status == 'synced'


def test_idempotent_delivery_ingestion(app_context):
    app, client = app_context
    client.post('/auth/login', data={'email': 'admin@pos.com', 'password': 'password123'})

    with app.app_context():
        burger = MenuItem.query.filter_by(name="Burger").first()
        burger_id = burger.item_id

    # Ingest once
    payload = {
        'platform': 'foodpanda',
        'external_order_id': 'PANDA-999',
        'customer_name': 'Bob Jones',
        'customer_phone': '555-9876',
        'delivery_address': '789 Oak Ave',
        'delivery_fee_cents': 450,
        'items': [
            {'item_id': burger_id, 'quantity': 1}
        ]
    }
    rv1 = client.post('/pos/api/delivery/ingest', json=payload)
    assert rv1.status_code == 200
    import json
    res1 = json.loads(rv1.data)
    order_id_1 = res1['data']['order_id']

    # Ingest second time
    rv2 = client.post('/pos/api/delivery/ingest', json=payload)
    assert rv2.status_code == 200
    res2 = json.loads(rv2.data)
    order_id_2 = res2['data']['order_id']

    # Should reuse the same order
    assert order_id_1 == order_id_2


def test_failed_delivery_ingestion_logging(app_context):
    app, client = app_context
    client.post('/auth/login', data={'email': 'admin@pos.com', 'password': 'password123'})

    with app.app_context():
        burger = MenuItem.query.filter_by(name="Burger").first()
        burger_id = burger.item_id

    # Ingest with insufficient stock
    payload = {
        'platform': 'deliveroo',
        'external_order_id': 'ROO-777',
        'customer_name': 'Charlie',
        'customer_phone': '555-0000',
        'delivery_address': '1 Main St',
        'items': [
            {'item_id': burger_id, 'quantity': 100}
        ]
    }
    rv = client.post('/pos/api/delivery/ingest', json=payload)
    assert rv.status_code == 400
    import json
    res = json.loads(rv.data)
    assert res['status'] == 'error'
    assert 'insufficient' in res['message'].lower() or 'not available' in res['message'].lower()

    # Verify a failed delivery record was created for tracking/logs
    with app.app_context():
        del_order = DeliveryOrder.query.filter_by(external_order_id='ROO-777').first()
        assert del_order is not None
        assert del_order.sync_status == 'failed'
        assert del_order.sync_error is not None
