import pytest
import datetime
from decimal import Decimal
from app.models import (
    Ingredient, MenuItem, ItemIngredient, RecipeVersion,
    Order, OrderItem, Branch, Employee, Category, Role
)
from extensions import db, bcrypt
from app.services import inventory_service, order_service

@pytest.fixture(autouse=True)
def setup_avail_test_data(app_context):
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
        db.session.commit()

        # Create Branch
        b = Branch(name="Avail Branch", is_active=1)
        db.session.add(b)
        db.session.commit()

        # Find or create Cashier Role
        cashier_role = Role.query.filter_by(role_slug='cashier').first()
        if not cashier_role:
            cashier_role = Role(role_name="Cashier", role_slug="cashier")
            db.session.add(cashier_role)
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
        cashier_user = Employee(
            branch_id=b.branch_id, full_name="Cashier User",
            email="cashier@pos.com", password_hash=pw_hash,
            role_id=cashier_role.role_id, is_active=1, email_verified=1
        )
        db.session.add_all([admin_user, cashier_user])
        db.session.commit()

        # Create Category
        cat = Category(name="Drinks", is_active=1)
        db.session.add(cat)
        db.session.commit()

        # Create Ingredient
        soda_syrup = Ingredient(
            name="Soda Syrup", unit="liters", qty_in_stock=Decimal("1.0"),
            cost_per_unit_cents=100, reorder_level=0.1, branch_id=b.branch_id
        )
        db.session.add(soda_syrup)
        db.session.commit()

        # Create MenuItem
        soda = MenuItem(
            name="Soda", category_id=cat.category_id,
            price_cents=200, branch_id=b.branch_id, is_active=1, is_available=1, is_available_manual=1
        )
        db.session.add(soda)
        db.session.commit()

        # Create Recipe (uses 0.2 liters per soda)
        rv = RecipeVersion(
            item_id=soda.item_id, version_number=1,
            effective_from=datetime.datetime.utcnow() - datetime.timedelta(days=1),
            effective_to=None, created_by=admin_user.employee_id
        )
        db.session.add(rv)
        db.session.commit()

        ii = ItemIngredient(version_id=rv.version_id, ingredient_id=soda_syrup.ingredient_id, qty_used=Decimal("0.2"))
        db.session.add(ii)
        db.session.commit()

    yield


def test_dynamic_menu_availability(app_context):
    app, client = app_context
    client.post('/auth/login', data={'email': 'admin@pos.com', 'password': 'password123'})

    # 1. Check initial state
    with app.app_context():
        soda = MenuItem.query.filter_by(name="Soda").first()
        soda_id = soda.item_id
        soda_syrup = Ingredient.query.filter_by(name="Soda Syrup").first()
        soda_syrup_id = soda_syrup.ingredient_id
        admin_user = Employee.query.filter_by(email="admin@pos.com").first()
        admin_id = admin_user.employee_id

        assert soda.max_producible_qty == 5
        assert soda.is_available == 1

        # Deduct / deplete stock manually via adjust_stock to 0.1 (not enough for 1 soda)
        from app.services.inventory_service import adjust_stock
        adjust_stock(soda_syrup_id, 0.1, admin_id, "deplete stock")
        db.session.refresh(soda)

        assert soda.max_producible_qty == 0
        assert soda.is_available == 0

        # Restock to 1.0
        adjust_stock(soda_syrup_id, 1.0, admin_id, "restock")
        db.session.refresh(soda)

        assert soda.max_producible_qty == 5
        assert soda.is_available == 1


def test_manual_availability_override(app_context):
    app, client = app_context
    client.post('/auth/login', data={'email': 'admin@pos.com', 'password': 'password123'})

    # Get details
    with app.app_context():
        soda = MenuItem.query.filter_by(name="Soda").first()
        soda_id = soda.item_id
        soda_syrup_id = Ingredient.query.filter_by(name="Soda Syrup").first().ingredient_id
        admin_id = Employee.query.filter_by(email="admin@pos.com").first().employee_id

    # Manager manually disables the item
    rv = client.post(f'/menu/items/{soda_id}/toggle')
    assert rv.status_code == 200

    with app.app_context():
        soda = db.session.get(MenuItem, soda_id)
        assert soda.is_available_manual == 0
        assert soda.is_available == 0

        # Restock ingredients
        from app.services.inventory_service import adjust_stock
        adjust_stock(soda_syrup_id, 2.0, admin_id, "restock")
        db.session.refresh(soda)

        # Because of manual override, the item MUST remain unavailable
        assert soda.is_available == 0
        assert soda.is_available_manual == 0


def test_ordering_blocking_on_insufficient_stock(app_context):
    app, client = app_context
    client.post('/auth/login', data={'email': 'admin@pos.com', 'password': 'password123'})

    with app.app_context():
        soda = MenuItem.query.filter_by(name="Soda").first()
        soda_syrup = Ingredient.query.filter_by(name="Soda Syrup").first()
        admin_user = Employee.query.filter_by(email="admin@pos.com").first()

        # Set stock to 0.1 (can't produce any soda)
        from app.services.inventory_service import adjust_stock
        adjust_stock(soda_syrup.ingredient_id, 0.1, admin_user.employee_id, "deplete")
        db.session.commit()

        # Try to order a soda -> should raise ValueError due to insufficient stock or not available
        order = order_service.create_order(soda.branch_id, None, admin_user.employee_id, "takeaway", 1, "")
        with pytest.raises(ValueError) as exc:
            order_service.add_item(order.order_id, soda.item_id, 1, "", None, [])
        assert "insufficient stock" in str(exc.value).lower() or "not available" in str(exc.value).lower()

        # Restock to 1.0 (can produce 5 sodas)
        adjust_stock(soda_syrup.ingredient_id, 1.0, admin_user.employee_id, "restock")
        db.session.commit()

        # Try to order 10 sodas (exceeds stock of 5) -> should raise ValueError due to insufficient stock
        with pytest.raises(ValueError) as exc:
            order_service.add_item(order.order_id, soda.item_id, 10, "", None, [])
        assert "insufficient stock" in str(exc.value).lower()

        # Order 5 sodas -> should succeed
        item = order_service.add_item(order.order_id, soda.item_id, 5, "", None, [])
        assert item.quantity == 5

        # Decrease stock manually to 0.5 (can only produce 2 sodas now)
        adjust_stock(soda_syrup.ingredient_id, 0.5, admin_user.employee_id, "deplete partly")
        db.session.commit()

        # Send to kitchen -> should fail because stock changed and is now insufficient
        with pytest.raises(ValueError) as exc:
            order_service.send_to_kitchen(order.order_id, [item.order_item_id])
        assert "stock changed" in str(exc.value).lower() or "insufficient stock" in str(exc.value).lower()


def test_pos_user_access_to_availability_api(app_context):
    app, client = app_context
    # Log in as Cashier
    client.post('/auth/login', data={'email': 'cashier@pos.com', 'password': 'password123'})

    rv = client.get('/menu/api/items/availability')
    assert rv.status_code == 200
    import json
    data = json.loads(rv.data)
    assert data['status'] == 'success'
    assert len(data['data']) > 0
