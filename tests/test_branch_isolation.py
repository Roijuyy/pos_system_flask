import pytest
from app.models import Branch, Employee, RestaurantTable, Order, MenuItem, Ingredient, KdsStation, InventoryCountSession, PurchaseOrder
from extensions import db, bcrypt

@pytest.fixture(autouse=True)
def setup_branch_test_data(app_context):
    app, client = app_context
    with app.app_context():
        # Clean up database to avoid unique constraint issues
        db.session.query(Employee).delete()
        db.session.query(Order).delete()
        db.session.query(RestaurantTable).delete()
        db.session.query(MenuItem).delete()
        db.session.query(Ingredient).delete()
        db.session.query(KdsStation).delete()
        db.session.query(InventoryCountSession).delete()
        db.session.query(PurchaseOrder).delete()
        db.session.query(Branch).delete()
        db.session.commit()

        # 1. Create Branches
        b_a = Branch(name="Branch A", is_active=1)
        b_b = Branch(name="Branch B", is_active=1)
        db.session.add_all([b_a, b_b])
        db.session.commit()

        pw_hash = bcrypt.generate_password_hash("password123").decode('utf-8')

        # 2. Create Employees
        admin = Employee(
            branch_id=b_a.branch_id, full_name="Admin User",
            email="admin@pos.com", password_hash=pw_hash,
            role="admin", is_active=1, email_verified=1
        )
        manager_a = Employee(
            branch_id=b_a.branch_id, full_name="Manager A",
            email="manager_a@pos.com", password_hash=pw_hash,
            role="manager", is_active=1, email_verified=1
        )
        manager_b = Employee(
            branch_id=b_b.branch_id, full_name="Manager B",
            email="manager_b@pos.com", password_hash=pw_hash,
            role="manager", is_active=1, email_verified=1
        )
        db.session.add_all([admin, manager_a, manager_b])
        db.session.commit()

        # 3. Create Tables
        t_a = RestaurantTable(branch_id=b_a.branch_id, table_number="T1", capacity=4, status="available", is_active=1)
        t_b = RestaurantTable(branch_id=b_b.branch_id, table_number="T2", capacity=4, status="available", is_active=1)
        db.session.add_all([t_a, t_b])
        db.session.commit()

        # 4. Create Menu Items
        item_a = MenuItem(branch_id=b_a.branch_id, name="Item Branch A", price_cents=1000, is_available=1, is_active=1)
        item_b = MenuItem(branch_id=b_b.branch_id, name="Item Branch B", price_cents=1500, is_available=1, is_active=1)
        db.session.add_all([item_a, item_b])
        db.session.commit()

        # 5. Create Ingredients
        ing_a = Ingredient(branch_id=b_a.branch_id, name="Ing Branch A", unit="g", qty_in_stock=100, is_active=1)
        ing_b = Ingredient(branch_id=b_b.branch_id, name="Ing Branch B", unit="g", qty_in_stock=200, is_active=1)
        db.session.add_all([ing_a, ing_b])
        db.session.commit()

        # 6. Create Orders
        o_a = Order(branch_id=b_a.branch_id, table_id=t_a.table_id, employee_id=manager_a.employee_id, status="open", pax=2)
        o_b = Order(branch_id=b_b.branch_id, table_id=t_b.table_id, employee_id=manager_b.employee_id, status="open", pax=2)
        db.session.add_all([o_a, o_b])
        db.session.commit()

        # 7. Create KDS Stations
        k_a = KdsStation(branch_id=b_a.branch_id, name="Station A", is_active=1)
        k_b = KdsStation(branch_id=b_b.branch_id, name="Station B", is_active=1)
        db.session.add_all([k_a, k_b])
        db.session.commit()

        # 8. Create Count Sessions
        cs_a = InventoryCountSession(branch_id=b_a.branch_id, session_name="Count A", status="open", started_by=manager_a.employee_id)
        cs_b = InventoryCountSession(branch_id=b_b.branch_id, session_name="Count B", status="open", started_by=manager_b.employee_id)
        db.session.add_all([cs_a, cs_b])
        db.session.commit()

        # 9. Create Purchase Orders
        po_a = PurchaseOrder(branch_id=b_a.branch_id, po_number="PO-A1", status="draft", created_by=manager_a.employee_id)
        po_b = PurchaseOrder(branch_id=b_b.branch_id, po_number="PO-B1", status="draft", created_by=manager_b.employee_id)
        db.session.add_all([po_a, po_b])
        db.session.commit()

    yield

def test_menu_cross_branch_access(app_context):
    app, client = app_context
    
    # Log in as Manager A (Branch A)
    client.post('/auth/login', data={'email': 'manager_a@pos.com', 'password': 'password123'})

    with app.app_context():
        item_b = MenuItem.query.filter_by(name="Item Branch B").first()
        assert item_b is not None
        item_b_id = item_b.item_id

    # Try to edit item from Branch B
    rv = client.post(f'/menu/items/{item_b_id}/edit', data={'name': 'Hacked Item B'})
    assert rv.status_code == 403

    # Try to toggle item from Branch B
    rv = client.post(f'/menu/items/{item_b_id}/toggle')
    assert rv.status_code == 403

    # Try to delete item from Branch B
    rv = client.post(f'/menu/items/{item_b_id}/delete')
    assert rv.status_code == 403

def test_pos_cross_branch_access(app_context):
    app, client = app_context
    client.post('/auth/login', data={'email': 'manager_a@pos.com', 'password': 'password123'})

    with app.app_context():
        o_b = Order.query.filter_by(branch_id=2).first() # Branch B
        assert o_b is not None
        o_b_id = o_b.order_id

        t_b = RestaurantTable.query.filter_by(table_number="T2").first()
        assert t_b is not None
        t_b_id = t_b.table_id

    # Try to read order B details
    rv = client.get(f'/pos/api/orders/{o_b_id}')
    assert rv.status_code == 403

    # Try to pay order B
    rv = client.post(f'/pos/api/orders/{o_b_id}/pay', json={'amount': '15.00', 'method': 'cash'})
    assert rv.status_code == 403

    # Try to access table B active order
    rv = client.get(f'/pos/api/tables/{t_b_id}/active-order')
    assert rv.status_code == 403

def test_inventory_cross_branch_access(app_context):
    app, client = app_context
    client.post('/auth/login', data={'email': 'manager_a@pos.com', 'password': 'password123'})

    with app.app_context():
        ing_b = Ingredient.query.filter_by(name="Ing Branch B").first()
        assert ing_b is not None
        ing_b_id = ing_b.ingredient_id

        cs_b = InventoryCountSession.query.filter_by(session_name="Count B").first()
        assert cs_b is not None
        cs_b_id = cs_b.session_id

        po_b = PurchaseOrder.query.filter_by(po_number="PO-B1").first()
        assert po_b is not None
        po_b_id = po_b.purchase_order_id

    # Try to adjust ingredient B
    rv = client.post('/inventory/adjust', data={'ingredient_id': ing_b_id, 'adjustment_type': 'set', 'set_qty': '50', 'reason': 'hack'})
    # Adjust stock redirects or errors, but because it should check branch, it should flash error/redirect back or raise error
    # Let's verify we cannot alter it
    with app.app_context():
        ing_b_check = db.session.get(Ingredient, ing_b_id)
        assert float(ing_b_check.qty_in_stock) == 200.0  # Unchanged

    # Try to get PO B details
    rv = client.get(f'/inventory/purchase-orders/{po_b_id}')
    assert rv.status_code == 403

    # Try to approve PO B
    rv = client.post(f'/inventory/purchase-orders/{po_b_id}/approve')
    assert rv.status_code == 403

    # Try to submit count B
    rv = client.post(f'/inventory/count/{cs_b_id}/submit', data={f'counted_qty_{ing_b_id}': '10'})
    assert rv.status_code == 403

def test_reports_branch_selector(app_context):
    app, client = app_context
    
    # 1. Manager A tries to view Branch B reports or all reports
    client.post('/auth/login', data={'email': 'manager_a@pos.com', 'password': 'password123'})
    rv = client.get('/reports?branch_id=2')
    assert rv.status_code == 403

    rv = client.get('/reports?branch_id=all')
    assert rv.status_code == 403

    # 2. Admin tries to view all reports
    client.post('/auth/login', data={'email': 'admin@pos.com', 'password': 'password123'})
    rv = client.get('/reports?branch_id=all')
    assert rv.status_code == 200

    rv = client.get('/reports?branch_id=2')
    assert rv.status_code == 200

def test_reports_api_and_export_isolation(app_context):
    app, client = app_context
    
    # 1. Manager A tries to query reports API or exports for Branch B or all
    client.post('/auth/login', data={'email': 'manager_a@pos.com', 'password': 'password123'})
    
    # API checks
    assert client.get('/reports/api/daily?branch_id=2').status_code == 403
    assert client.get('/reports/api/daily?branch_id=all').status_code == 403
    assert client.get('/reports/api/shift?branch_id=2').status_code == 403
    assert client.get('/reports/api/items?branch_id=2').status_code == 403
    
    # Export checks
    assert client.get('/reports/export/revenue.csv?branch_id=2').status_code == 403
    assert client.get('/reports/export/payments.xlsx?branch_id=2').status_code == 403
    assert client.get('/reports/export/daily.pdf?branch_id=2').status_code == 403
    assert client.get('/reports/export/shift.pdf?branch_id=2').status_code == 403
    
    # 2. Admin can query reports API or exports for Branch B or all
    client.post('/auth/login', data={'email': 'admin@pos.com', 'password': 'password123'})
    
    assert client.get('/reports/api/daily?branch_id=2').status_code == 200
    assert client.get('/reports/api/daily?branch_id=all').status_code == 200
    assert client.get('/reports/export/revenue.csv?branch_id=2').status_code == 200
    assert client.get('/reports/export/revenue.csv?branch_id=all').status_code == 200
