import pytest
import datetime
import json
from decimal import Decimal
from app.models import (
    Ingredient, MenuItem, ItemIngredient, RecipeVersion,
    Order, OrderItem, Branch, Employee, Category, Role, DeliveryOrder
)
from extensions import db, bcrypt

@pytest.fixture(autouse=True)
def setup_delivery_routes_data(app_context):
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
        b = Branch(name="Delivery Route Branch", is_active=1)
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
            branch_id=b.branch_id, full_name="Route Admin",
            email="routeadmin@pos.com", password_hash=pw_hash,
            role_id=admin_role.role_id, is_active=1, email_verified=1
        )
        db.session.add(admin_user)
        db.session.commit()

        # Create Category
        cat = Category(name="Mains", is_active=1)
        db.session.add(cat)
        db.session.commit()

        # Create MenuItem
        burger = MenuItem(
            name="Burger", category_id=cat.category_id,
            price_cents=1000, branch_id=b.branch_id, is_active=1, is_available=1, is_available_manual=1
        )
        db.session.add(burger)
        db.session.commit()

    yield


def test_active_deliveries_and_details_endpoints(app_context):
    app, client = app_context
    # Login
    client.post('/auth/login', data={'email': 'routeadmin@pos.com', 'password': 'password123'})

    with app.app_context():
        burger = MenuItem.query.filter_by(name="Burger").first()
        burger_id = burger.item_id

    # 1. Ingest a delivery order
    rv_ingest = client.post('/pos/api/delivery/ingest', json={
        'platform': 'grab',
        'external_order_id': 'ROUTE-GRAB-101',
        'customer_name': 'Mary Jane',
        'customer_phone': '123-4567',
        'delivery_address': 'Spider-Man Alley',
        'delivery_fee_cents': 200,
        'items': [
            {'item_id': burger_id, 'quantity': 1, 'notes': 'extra mustard'}
        ]
    })
    assert rv_ingest.status_code == 200
    res_ingest = json.loads(rv_ingest.data)
    order_id = res_ingest['data']['order_id']

    # 2. Get active deliveries list
    rv_active = client.get('/pos/api/orders/active-deliveries')
    assert rv_active.status_code == 200
    res_active = json.loads(rv_active.data)
    assert res_active['status'] == 'success'
    assert len(res_active['data']) == 1
    
    delivery_info = res_active['data'][0]
    assert delivery_info['order_id'] == order_id
    assert delivery_info['platform'] == 'grab'
    assert delivery_info['external_order_id'] == 'ROUTE-GRAB-101'
    assert delivery_info['item_count'] == 1

    # 3. Get specific order details
    rv_details = client.get(f'/pos/api/orders/{order_id}/details')
    assert rv_details.status_code == 200
    res_details = json.loads(rv_details.data)
    assert res_details['status'] == 'success'
    
    data = res_details['data']
    assert data['order_id'] == order_id
    assert data['order_type'] == 'delivery'
    assert len(data['items']) == 1
    assert data['items'][0]['item_id'] == burger_id
    assert data['items'][0]['quantity'] == 1
    assert data['items'][0]['notes'] == 'extra mustard'
