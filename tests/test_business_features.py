import pytest
import datetime
from app.models import (
    Ingredient, MenuItem, ItemIngredient, RecipeVersion,
    Order, OrderItem, Branch, Employee, AuditLog, Category, Payment
)
from extensions import db, bcrypt
from app.services import inventory_service, order_service

@pytest.fixture(autouse=True)
def setup_test_data(app_context):
    app, client = app_context
    with app.app_context():
        # Clean data to avoid conflicts
        db.session.query(AuditLog).delete()
        db.session.query(Payment).delete()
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
        b = Branch(name="POS Branch", is_active=1)
        db.session.add(b)
        db.session.commit()

        # Create Employee (Admin)
        pw_hash = bcrypt.generate_password_hash("password123").decode('utf-8')
        emp = Employee(
            branch_id=b.branch_id, full_name="Admin User",
            email="admin@pos.com", password_hash=pw_hash,
            role="admin", is_active=1, email_verified=1
        )
        db.session.add(emp)
        db.session.commit()

        # Create Category
        cat = Category(name="Mains", is_active=1)
        db.session.add(cat)
        db.session.commit()

        # Create Ingredient
        ing_patty = Ingredient(
            name="Beef Patty", unit="pcs", qty_in_stock=2.0,
            cost_per_unit_cents=150, reorder_level=1.0, branch_id=b.branch_id
        )
        ing_lettuce = Ingredient(
            name="Lettuce", unit="kg", qty_in_stock=10.0,
            cost_per_unit_cents=50, reorder_level=1.0, branch_id=b.branch_id
        )
        db.session.add_all([ing_patty, ing_lettuce])
        db.session.commit()

        # Create Menu Item
        burger = MenuItem(
            name="Burger", category_id=cat.category_id,
            price_cents=1000, branch_id=b.branch_id, is_active=1, is_available=1
        )
        db.session.add(burger)
        db.session.commit()

        # Create Recipe Version active since yesterday
        yesterday = datetime.datetime.utcnow() - datetime.timedelta(days=1)
        rv = RecipeVersion(
            item_id=burger.item_id, version_number=1,
            effective_from=yesterday, effective_to=None, created_by=emp.employee_id
        )
        db.session.add(rv)
        db.session.commit()

        # Add recipe ingredients (Burger uses 1 Patty, 0.1 Lettuce)
        ii1 = ItemIngredient(version_id=rv.version_id, ingredient_id=ing_patty.ingredient_id, qty_used=1.0)
        ii2 = ItemIngredient(version_id=rv.version_id, ingredient_id=ing_lettuce.ingredient_id, qty_used=0.1)
        db.session.add_all([ii1, ii2])
        db.session.commit()

    yield


def test_stock_check_before_order(app_context):
    app, client = app_context
    client.post('/auth/login', data={'email': 'admin@pos.com', 'password': 'password123'})

    with app.app_context():
        # Get ids
        burger = MenuItem.query.filter_by(name="Burger").first()
        emp = Employee.query.filter_by(email="admin@pos.com").first()
        
        # Create an order
        order = order_service.create_order(branch_id=burger.branch_id, table_id=None, employee_id=emp.employee_id, order_type="takeaway", pax=1, notes="")
        
        # Add 2 burgers (needs 2 patties, stock has 2.0). This should succeed!
        item = order_service.add_item(order_id=order.order_id, item_id=burger.item_id, quantity=2, notes=None, seat_number=None, modifiers=[])
        assert item.quantity == 2
        
        # Adding 1 more burger (total 3, needs 3 patties, stock is 2.0). Should raise ValueError!
        with pytest.raises(ValueError) as exc:
            order_service.add_item(order_id=order.order_id, item_id=burger.item_id, quantity=1, notes=None, seat_number=None, modifiers=[])
        assert "shortage" in str(exc.value).lower() or "insufficient" in str(exc.value).lower()


def test_stock_check_route_rejection(app_context):
    app, client = app_context
    client.post('/auth/login', data={'email': 'admin@pos.com', 'password': 'password123'})

    with app.app_context():
        burger = MenuItem.query.filter_by(name="Burger").first()
        emp = Employee.query.filter_by(email="admin@pos.com").first()
        order = order_service.create_order(branch_id=burger.branch_id, table_id=None, employee_id=emp.employee_id, order_type="takeaway", pax=1, notes="")
        order_id = order.order_id
        item_id = burger.item_id

    # Order 3 burgers (fails because we only have 2 patties in stock)
    rv = client.post(f'/pos/api/orders/{order_id}/items', json={
        'item_id': item_id,
        'quantity': 3
    })
    assert rv.status_code == 400
    import json
    data = json.loads(rv.data)
    assert data['status'] == 'error'
    assert 'shortage' in data['message'].lower() or 'insufficient' in data['message'].lower()


def test_stock_check_send_to_kitchen(app_context):
    app, client = app_context
    client.post('/auth/login', data={'email': 'admin@pos.com', 'password': 'password123'})

    with app.app_context():
        burger = MenuItem.query.filter_by(name="Burger").first()
        emp = Employee.query.filter_by(email="admin@pos.com").first()
        
        # Create an order and add 2 burgers (succeeds, stock is 2.0)
        order = order_service.create_order(branch_id=burger.branch_id, table_id=None, employee_id=emp.employee_id, order_type="takeaway", pax=1, notes="")
        order_item = order_service.add_item(order_id=order.order_id, item_id=burger.item_id, quantity=2, notes=None, seat_number=None, modifiers=[])
        
        # Let's manually decrease stock of Patty to 1.0 (so order is now unfulfillable)
        patty = Ingredient.query.filter_by(name="Beef Patty").first()
        patty.qty_in_stock = 1.0
        db.session.commit()
        
        # Send to kitchen should fail because stock changed!
        with pytest.raises(ValueError) as exc:
            order_service.send_to_kitchen(order.order_id, [order_item.order_item_id])
        assert "stock changed" in str(exc.value).lower() or "insufficient" in str(exc.value).lower()


def test_recipe_linking_route(app_context):
    app, client = app_context
    client.post('/auth/login', data={'email': 'admin@pos.com', 'password': 'password123'})

    with app.app_context():
        burger = MenuItem.query.filter_by(name="Burger").first()
        patty = Ingredient.query.filter_by(name="Beef Patty").first()
        lettuce = Ingredient.query.filter_by(name="Lettuce").first()
        burger_id = burger.item_id
        patty_id = patty.ingredient_id
        lettuce_id = lettuce.ingredient_id

    # POST to recipe route to update the recipe (e.g. 2 patties, 0.2 lettuce)
    rv = client.post(f'/menu/items/{burger_id}/recipe', json={
        'ingredients': [
            {'ingredient_id': patty_id, 'qty_used': 2.0},
            {'ingredient_id': lettuce_id, 'qty_used': 0.2}
        ]
    })
    assert rv.status_code == 200
    
    with app.app_context():
        # Retrieve the new recipe version
        latest_version = RecipeVersion.query.filter_by(item_id=burger_id).order_by(RecipeVersion.version_number.desc()).first()
        assert latest_version.version_number == 2
        
        ing_map = {ii.ingredient_id: float(ii.qty_used) for ii in latest_version.ingredients}
        assert ing_map[patty_id] == 2.0
        assert ing_map[lettuce_id] == 0.2


def test_apply_discount(app_context):
    app, client = app_context
    client.post('/auth/login', data={'email': 'admin@pos.com', 'password': 'password123'})

    with app.app_context():
        burger = MenuItem.query.filter_by(name="Burger").first()
        emp = Employee.query.filter_by(email="admin@pos.com").first()
        order = order_service.create_order(branch_id=burger.branch_id, table_id=None, employee_id=emp.employee_id, order_type="takeaway", pax=1, notes="")
        order_service.add_item(order_id=order.order_id, item_id=burger.item_id, quantity=2, notes=None, seat_number=None, modifiers=[]) # 2 * 1000 = 2000 cents
        order_id = order.order_id
        
    # Percent discount: apply 10%
    rv = client.post(f'/pos/api/orders/{order_id}/discount', json={
        'discount_type': 'percent',
        'discount_value': 10.0,
        'reason': 'Special discount'
    })
    assert rv.status_code == 200
    
    with app.app_context():
        ord_db = db.session.get(Order, order_id)
        # 10% of 2000 cents is 200 cents
        assert ord_db.discount_cents == 200
        
        # Check audit log
        audit = AuditLog.query.filter_by(table_name='orders', action='UPDATE', record_id=order_id).first()
        assert audit is not None
        assert "discount_cents=200" in audit.new_values


def test_auto_restore_availability(app_context):
    app, client = app_context
    client.post('/auth/login', data={'email': 'admin@pos.com', 'password': 'password123'})

    with app.app_context():
        burger = MenuItem.query.filter_by(name="Burger").first()
        patty = Ingredient.query.filter_by(name="Beef Patty").first()
        emp = Employee.query.filter_by(email="admin@pos.com").first()
        
        # Set patty stock to 0, which makes burger unfulfillable
        patty.qty_in_stock = 0.0
        burger.is_available = 0
        db.session.commit()
        
        assert burger.is_available == 0
        
        # Adjust stock back to 5.0 (which is > 0)
        from app.services.inventory_service import adjust_stock
        adjust_stock(
            ingredient_id=patty.ingredient_id,
            new_qty=5.0,
            adjusted_by=emp.employee_id,
            reason='restock patties'
        )
        
        # MenuItem is_available should be restored to 1!
        db.session.refresh(burger)
        assert burger.is_available == 1


def test_food_cost_calculation(app_context):
    app, client = app_context
    with app.app_context():
        burger = MenuItem.query.filter_by(name="Burger").first()
        
        # Burger has 1 Patty (cost 150) and 0.1 Lettuce (cost 50 per unit => 0.1 * 50 = 5)
        # Total food cost = 155 cents
        # Price = 1000 cents
        # Gross margin = (1000 - 155) / 1000 = 84.5%
        res = inventory_service.calculate_food_cost(burger.item_id)
        assert res['ingredient_cost_cents'] == 155
        assert res['sale_price_cents'] == 1000
        assert res['gross_margin_pct'] == 84.5


def test_profit_tracking(app_context):
    app, client = app_context
    client.post('/auth/login', data={'email': 'admin@pos.com', 'password': 'password123'})

    with app.app_context():
        burger = MenuItem.query.filter_by(name="Burger").first()
        emp = Employee.query.filter_by(email="admin@pos.com").first()
        order = order_service.create_order(branch_id=burger.branch_id, table_id=None, employee_id=emp.employee_id, order_type="takeaway", pax=1, notes="")
        
        # Add 2 burgers (total price = 2000 cents, total food cost = 2 * 155 = 310 cents)
        item = order_service.add_item(order_id=order.order_id, item_id=burger.item_id, quantity=2, notes=None, seat_number=None, modifiers=[])
        
        # Send to kitchen to deduct stock and freeze ingredient requirements
        order_service.send_to_kitchen(order.order_id, [item.order_item_id])
        
        # Apply 10% discount: total price is 2000 - 200 = 1800, plus tax (10% on subtotal, wait, let's process payment)
        # Subtotal: 2000, discount: 200, tax: 200, total amount paid: 2000 cents
        # Let's pay 2000 cents (with 10% discount applied)
        order_service.apply_discount(order.order_id, 'percent', 10.0, 'Discount', emp.employee_id)
        
        # Calculate payment amount: subtotal = 2000, discount = 200, tax = 200. Total = 2000 cents.
        # Let's call process_payment
        payment = order_service.process_payment(order.order_id, 'cash', 2000, 2000, None, emp.employee_id)
        
        db.session.refresh(order)
        # Check that total ingredient cost is snapshot'd
        assert order.ingredient_cost_cents == 310
        # Paid: 2000 cents. Gross Profit: 2000 - 310 = 1690 cents.
        assert order.gross_profit_cents == 1690


def test_backend_item_coalescing(app_context):
    app, client = app_context
    client.post('/auth/login', data={'email': 'admin@pos.com', 'password': 'password123'})

    with app.app_context():
        burger = MenuItem.query.filter_by(name="Burger").first()
        emp = Employee.query.filter_by(email="admin@pos.com").first()
        
        # Increase stock to prevent stock limit rejections
        patty = Ingredient.query.filter_by(name="Beef Patty").first()
        patty.qty_in_stock = 10.0
        db.session.commit()

        order = order_service.create_order(branch_id=burger.branch_id, table_id=None, employee_id=emp.employee_id, order_type="takeaway", pax=1, notes="")
        
        # Add 1 burger
        item1 = order_service.add_item(order_id=order.order_id, item_id=burger.item_id, quantity=1, notes=None, seat_number=None, modifiers=[])
        # Add another 1 burger (same menu item, same price, same notes, same seat)
        item2 = order_service.add_item(order_id=order.order_id, item_id=burger.item_id, quantity=1, notes=None, seat_number=None, modifiers=[])
        
        # They should return the same OrderItem record
        assert item1.order_item_id == item2.order_item_id
        assert item1.quantity == 2
        
        # Add a burger with a note (should NOT coalesce with the first one)
        item3 = order_service.add_item(order_id=order.order_id, item_id=burger.item_id, quantity=1, notes="No onions", seat_number=None, modifiers=[])
        assert item3.order_item_id != item1.order_item_id
        assert item3.quantity == 1


def test_login_every_seeded_role(app_context):
    app, client = app_context
    
    with app.app_context():
        from app.models import Role, Employee, Branch
        b = Branch.query.first()
        if not b:
            b = Branch(name="Seeded Test Branch", is_active=1)
            db.session.add(b)
            db.session.commit()
            
        pw_hash = bcrypt.generate_password_hash("password123").decode('utf-8')
        
        roles = Role.query.all()
        for role in roles:
            email = f"{role.role_slug}@pos.com"
            emp = Employee.query.filter_by(email=email).first()
            if not emp:
                emp = Employee(
                    branch_id=b.branch_id,
                    full_name=f"{role.role_name} User",
                    email=email,
                    password_hash=pw_hash,
                    role_id=role.role_id,
                    is_active=1,
                    email_verified=1
                )
                db.session.add(emp)
        db.session.commit()
        
        slugs = [r.role_slug for r in Role.query.all()]
        
    for slug in slugs:
        email = f"{slug}@pos.com"
        client.get('/auth/logout')  # Ensure logged out
        
        rv = client.post('/auth/login', data={'email': email, 'password': 'password123'})
        assert rv.status_code == 302
        
        if slug == 'cashier':
            pos_res = client.get('/pos')
            assert pos_res.status_code == 200
        elif slug == 'admin':
            dash_res = client.get('/dashboard')
            assert dash_res.status_code == 200


