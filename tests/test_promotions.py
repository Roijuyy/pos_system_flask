import pytest
import datetime
from app.models import (
    Ingredient, MenuItem, ItemIngredient, RecipeVersion,
    Order, OrderItem, Branch, Employee, Category, Payment
)
from app.models.promotion import PromoCode, ScheduledPromotion
from extensions import db, bcrypt
from app.services import order_service
from app.services.promotion_service import validate_promo_code, get_active_item_promotion

@pytest.fixture(autouse=True)
def setup_promo_test_data(app_context):
    app, client = app_context
    # Clean data to avoid conflicts
    db.session.query(Payment).delete()
    db.session.query(OrderItem).delete()
    db.session.query(Order).delete()
    db.session.query(ItemIngredient).delete()
    db.session.query(RecipeVersion).delete()
    db.session.query(MenuItem).delete()
    db.session.query(Category).delete()
    db.session.query(Ingredient).delete()
    db.session.query(PromoCode).delete()
    db.session.query(ScheduledPromotion).delete()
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

    # Create Categories
    cat_mains = Category(name="Mains", is_active=1)
    cat_drinks = Category(name="Drinks", is_active=1)
    db.session.add_all([cat_mains, cat_drinks])
    db.session.commit()

    # Create Menu Items
    burger = MenuItem(
        name="Classic Burger", category_id=cat_mains.category_id,
        price_cents=1200, branch_id=b.branch_id, is_active=1, is_available=1
    )
    soda = MenuItem(
        name="Soda", category_id=cat_drinks.category_id,
        price_cents=250, branch_id=b.branch_id, is_active=1, is_available=1
    )
    db.session.add_all([burger, soda])
    db.session.commit()

    # Create Recipe Version and Ingredients to satisfy stock checker
    ing = Ingredient(
        name="Beef Patty", unit="pcs", qty_in_stock=100.0,
        cost_per_unit_cents=150, reorder_level=1.0, branch_id=b.branch_id
    )
    db.session.add(ing)
    db.session.commit()
    
    yesterday = datetime.datetime.utcnow() - datetime.timedelta(days=1)
    rv = RecipeVersion(
        item_id=burger.item_id, version_number=1,
        effective_from=yesterday, effective_to=None, created_by=emp.employee_id
    )
    db.session.add(rv)
    db.session.commit()
    
    ii = ItemIngredient(version_id=rv.version_id, ingredient_id=ing.ingredient_id, qty_used=1.0)
    db.session.add(ii)
    db.session.commit()

    yield


def test_validate_promo_code_logic(app_context):
    app, client = app_context
    emp = Employee.query.first()
    b = Branch.query.first()

    # 1. Create a valid promo code
    promo = PromoCode(
        code="FIRST100",
        description="First 100 successful uses",
        discount_type="percent",
        discount_value=10,
        max_total_uses=100,
        max_uses_per_customer=1,
        is_active=True,
        branch_id=b.branch_id,
        created_by=emp.employee_id
    )
    db.session.add(promo)
    db.session.commit()

    # Valid promo check (case-insensitive & trim whitespace)
    is_valid, msg, obj = validate_promo_code("  first100  ", customer_id=99, order_subtotal_cents=1500, branch_id=b.branch_id)
    assert is_valid is True
    assert obj.code == "FIRST100"

    # Invalid promo code check
    is_valid, msg, obj = validate_promo_code("INVALIDCODE", customer_id=99, order_subtotal_cents=1500, branch_id=b.branch_id)
    assert is_valid is False
    assert msg == "Invalid promo code."

    # Inactive promo check
    promo.is_active = False
    db.session.commit()
    is_valid, msg, obj = validate_promo_code("FIRST100", customer_id=99, order_subtotal_cents=1500, branch_id=b.branch_id)
    assert is_valid is False
    assert msg == "Promo code is inactive."
    promo.is_active = True
    db.session.commit()

    # Minimum order cents check
    promo.min_order_cents = 2000
    db.session.commit()
    is_valid, msg, obj = validate_promo_code("FIRST100", customer_id=99, order_subtotal_cents=1500, branch_id=b.branch_id)
    assert is_valid is False
    assert "Minimum order amount of $20.00 not met." in msg

    promo.min_order_cents = None
    db.session.commit()

    # Expired promo check (ends_at has passed)
    promo.ends_at = datetime.datetime.utcnow() - datetime.timedelta(hours=1)
    db.session.commit()
    is_valid, msg, obj = validate_promo_code("FIRST100", customer_id=99, order_subtotal_cents=1500, branch_id=b.branch_id)
    assert is_valid is False
    assert msg == "Promo code has expired."

    # Reset ends_at
    promo.ends_at = datetime.datetime.utcnow() + datetime.timedelta(days=1)
    db.session.commit()

    # Exhausted promo check (total_uses >= max_total_uses)
    promo.total_uses = 100
    db.session.commit()
    is_valid, msg, obj = validate_promo_code("FIRST100", customer_id=99, order_subtotal_cents=1500, branch_id=b.branch_id)
    assert is_valid is False
    assert msg == "Promo code is fully exhausted."

    # Reset total_uses
    promo.total_uses = 0
    db.session.commit()


def test_scheduled_promotions_validation_and_priority(app_context):
    app, client = app_context
    emp = Employee.query.first()
    b = Branch.query.first()
    burger = MenuItem.query.filter_by(name="Classic Burger").first()
    cat_mains = Category.query.filter_by(name="Mains").first()

    today = datetime.datetime.now().date()

    # Create Category Scheduled promotion (Mains - 10% off)
    promo_cat = ScheduledPromotion(
        name="Mains Category Promo",
        discount_type="percent",
        discount_value=10,
        applies_to_type="category",
        category_id=cat_mains.category_id,
        start_date=today,
        end_date=today,
        is_active=True,
        branch_id=b.branch_id,
        created_by=emp.employee_id
    )
    db.session.add(promo_cat)
    db.session.commit()

    # Test Category Promo matches item
    match = get_active_item_promotion(burger, b.branch_id)
    assert match is not None
    assert match.name == "Mains Category Promo"

    # Create Item level scheduled promotion (Burger - 15% off)
    promo_item = ScheduledPromotion(
        name="Burger Special Promo",
        discount_type="percent",
        discount_value=15,
        applies_to_type="item",
        item_id=burger.item_id,
        start_date=today,
        end_date=today,
        is_active=True,
        branch_id=b.branch_id,
        created_by=emp.employee_id
    )
    db.session.add(promo_item)
    db.session.commit()

    # Test priority (Item-level takes absolute precedence over Category-level)
    match = get_active_item_promotion(burger, b.branch_id)
    assert match is not None
    assert match.name == "Burger Special Promo"
    assert int(match.discount_value) == 15


def test_pos_apply_promo_flow(app_context):
    app, client = app_context
    # Login as admin
    client.post('/auth/login', data={'email': 'admin@pos.com', 'password': 'password123'})

    emp = Employee.query.first()
    b = Branch.query.first()
    burger = MenuItem.query.filter_by(name="Classic Burger").first()

    # Seed valid promo code
    promo = PromoCode(
        code="FIRST100",
        description="First 100 promo",
        discount_type="percent",
        discount_value=10,
        max_total_uses=100,
        max_uses_per_customer=1,
        is_active=True,
        branch_id=b.branch_id,
        created_by=emp.employee_id
    )
    db.session.add(promo)
    db.session.commit()
    promo_id = promo.id

    # Create order
    order = order_service.create_order(branch_id=b.branch_id, table_id=None, employee_id=emp.employee_id, order_type="takeaway", pax=1, notes="")
    # Add 2 burgers (2 * 1200 = 2400 subtotal)
    order_service.add_item(order.order_id, burger.item_id, 2, None, None, [])
    order_id = order.order_id

    # Apply promo FIRST100 via endpoint
    rv = client.post(f'/pos/api/orders/{order_id}/apply-promo', json={'code': '  first100  '})
    assert rv.status_code == 200

    # Verify promo applied to order
    o = db.session.get(Order, order_id)
    assert o.promo_code.code == "FIRST100"

    # Check total / discount summary calculations
    summary = order_service.get_order_summary(order_id)
    assert summary['subtotal_cents'] == 2400
    # 10% of 2400 is 240 cents
    assert summary['promo_discount_cents'] == 240
    # total = 2400 - 240 = 2160 cents (no tax in DB order total)
    assert summary['total_cents'] == 2160

    # Process successful payment to consume code usage
    rv_pay = client.post(f'/pos/api/orders/{order_id}/pay', json={
        'method': 'cash',
        'amount': 21.60,
        'tendered': 25.00
    })
    assert rv_pay.status_code == 200

    # Verify order paid and usage count incremented
    o = db.session.get(Order, order_id)
    assert o.status == 'paid'
    p_db = db.session.get(PromoCode, promo_id)
    assert p_db.total_uses == 1
    assert p_db.last_used_at is not None

    # Try to pay again or use code to ensure double consumption checks and limit checks work
    # Order is paid so payment endpoint will reject
    rv_pay_again = client.post(f'/pos/api/orders/{order_id}/pay', json={
        'method': 'cash',
        'amount': 21.60,
        'tendered': 25.00
    })
    assert rv_pay_again.status_code == 400
    assert p_db.total_uses == 1


def test_pos_scheduled_promotion_autodiscount_flow(app_context):
    app, client = app_context
    client.post('/auth/login', data={'email': 'admin@pos.com', 'password': 'password123'})

    emp = Employee.query.first()
    b = Branch.query.first()
    burger = MenuItem.query.filter_by(name="Classic Burger").first()

    today = datetime.datetime.now().date()

    # Seed scheduled promotion today (Classic Burger - $2.00 off fixed discount)
    promo = ScheduledPromotion(
        name="Burger Off Today",
        discount_type="fixed",
        discount_value=2.00,
        applies_to_type="item",
        item_id=burger.item_id,
        start_date=today,
        end_date=today,
        is_active=True,
        branch_id=b.branch_id,
        created_by=emp.employee_id
    )
    db.session.add(promo)
    db.session.commit()

    # Create order
    order = order_service.create_order(branch_id=b.branch_id, table_id=None, employee_id=emp.employee_id, order_type="takeaway", pax=1, notes="")
    order_id = order.order_id
    item_id = burger.item_id

    # Add Classic Burger (Original price 12.00, should automatically be discounted by $2.00 to 10.00)
    rv = client.post(f'/pos/api/orders/{order_id}/items', json={
        'item_id': item_id,
        'quantity': 1
    })
    assert rv.status_code == 200

    # Verify item added with proper original and discounted unit prices
    o = db.session.get(Order, order_id)
    assert len(o.items) == 1
    item = o.items[0]
    assert item.original_unit_price_cents == 1200
    assert item.discounted_unit_price_cents == 1000
    assert item.unit_price_cents == 1000

    # Verify summary reflects the correct pricing
    summary = order_service.get_order_summary(order_id)
    assert summary['subtotal_cents'] == 1000
    assert summary['total_cents'] == 1000

def test_get_active_category_promotion(app_context):
    app, client = app_context
    emp = Employee.query.first()
    b = Branch.query.first()
    cat_mains = Category.query.filter_by(name="Mains").first()

    from app.services.promotion_service import get_active_category_promotion
    
    today = datetime.datetime.now().date()
    
    # 1. Initially no active promotion specifically targeting category
    match = get_active_category_promotion(cat_mains, b.branch_id)
    assert match is None

    # 2. Add category scheduled promotion
    promo = ScheduledPromotion(
        name="Mains Today 20%",
        discount_type="percent",
        discount_value=20,
        applies_to_type="category",
        category_id=cat_mains.category_id,
        start_date=today,
        end_date=today,
        is_active=True,
        branch_id=b.branch_id,
        created_by=emp.employee_id
    )
    db.session.add(promo)
    db.session.commit()

    match = get_active_category_promotion(cat_mains, b.branch_id)
    assert match is not None
    assert match.name == "Mains Today 20%"


def test_direct_discount_default_to_zero(app_context):
    app, client = app_context
    client.post('/auth/login', data={'email': 'admin@pos.com', 'password': 'password123'})
    
    # 1. Create category without discount
    rv_cat = client.post('/menu/categories', data={'name': 'NewCat'})
    assert rv_cat.status_code == 302
    cat = Category.query.filter_by(name='NewCat').first()
    assert cat is not None
    assert cat.discount == 0

    # 2. Create item without discount
    rv_item = client.post('/menu/items', data={
        'name': 'NewItem',
        'category_id': cat.category_id,
        'price': '10.00'
    })
    assert rv_item.status_code == 302
    item = MenuItem.query.filter_by(name='NewItem').first()
    assert item is not None
    assert item.discount == 0


def test_direct_discount_calculation_flow(app_context):
    app, client = app_context
    client.post('/auth/login', data={'email': 'admin@pos.com', 'password': 'password123'})
    
    emp = Employee.query.first()
    b = Branch.query.first()
    cat_mains = Category.query.filter_by(name="Mains").first()
    burger = MenuItem.query.filter_by(name="Classic Burger").first()
    
    # 1. Test direct item discount (e.g. 20%)
    burger.discount = 20
    db.session.commit()
    
    # Create order
    order = order_service.create_order(branch_id=b.branch_id, table_id=None, employee_id=emp.employee_id, order_type="takeaway", pax=1, notes="")
    # Add burger (Original price 1200, should be discounted by 20% to 960)
    order_item = order_service.add_item(order.order_id, burger.item_id, 1, None, None, [])
    assert order_item.unit_price_cents == 960
    assert order_item.discounted_unit_price_cents == 960
    
    # 2. Test direct category discount fallback
    burger.discount = 0
    cat_mains.discount = 15
    db.session.commit()
    
    order2 = order_service.create_order(branch_id=b.branch_id, table_id=None, employee_id=emp.employee_id, order_type="takeaway", pax=1, notes="")
    order_item2 = order_service.add_item(order2.order_id, burger.item_id, 1, None, None, [])
    # 1200 * 0.85 = 1020
    assert order_item2.unit_price_cents == 1020


def test_delete_promotions(app_context):
    app, client = app_context
    client.post('/auth/login', data={'email': 'admin@pos.com', 'password': 'password123'})
    
    emp = Employee.query.first()
    b = Branch.query.first()
    
    # 1. Create a promo code and verify deletion
    promo = PromoCode(
        code="DELETEME",
        discount_type="percent",
        discount_value=10,
        is_active=True,
        branch_id=b.branch_id,
        created_by=emp.employee_id
    )
    db.session.add(promo)
    db.session.commit()
    promo_id = promo.id
    
    rv_del_promo = client.post(f'/admin/promotions/promo/{promo_id}/delete')
    assert rv_del_promo.status_code == 302
    assert db.session.get(PromoCode, promo_id) is None
    
    # 2. Create a scheduled promotion and verify deletion
    today = datetime.datetime.now().date()
    sched = ScheduledPromotion(
        name="Delete Sched",
        discount_type="fixed",
        discount_value=5.0,
        applies_to_type="item",
        item_id=MenuItem.query.first().item_id,
        start_date=today,
        end_date=today,
        is_active=True,
        branch_id=b.branch_id,
        created_by=emp.employee_id
    )
    db.session.add(sched)
    db.session.commit()
    sched_id = sched.id
    
    rv_del_sched = client.post(f'/admin/promotions/scheduled/{sched_id}/delete')
    assert rv_del_sched.status_code == 302
    assert db.session.get(ScheduledPromotion, sched_id) is None


def test_edit_promo_code(app_context):
    app, client = app_context
    client.post('/auth/login', data={'email': 'admin@pos.com', 'password': 'password123'})
    
    emp = Employee.query.first()
    b = Branch.query.first()
    
    # 1. Create a promo code
    promo = PromoCode(
        code="ORIGINALCODE",
        discount_type="percent",
        discount_value=10,
        is_active=True,
        branch_id=b.branch_id,
        created_by=emp.employee_id
    )
    db.session.add(promo)
    db.session.commit()
    promo_id = promo.id
    
    # 2. Edit promo code
    rv = client.post(f'/admin/promotions/promo/{promo_id}/edit', data={
        'code': 'UPDATEDCODE',
        'description': 'Updated Description',
        'discount_type': 'fixed',
        'discount_value': '5.50',
        'min_order_cents': '20.00',
        'starts_at': '2026-06-20T10:00',
        'ends_at': '2026-06-25T18:00',
        'max_total_uses': '50',
        'max_uses_per_customer': '2',
        'is_active': '1'
    })
    assert rv.status_code == 302
    
    # Verify updated values in database
    p_db = db.session.get(PromoCode, promo_id)
    assert p_db.code == 'UPDATEDCODE'
    assert p_db.description == 'Updated Description'
    assert p_db.discount_type == 'fixed'
    assert float(p_db.discount_value) == 5.50
    assert p_db.min_order_cents == 2000
    assert p_db.starts_at == datetime.datetime(2026, 6, 20, 10, 0)
    assert p_db.ends_at == datetime.datetime(2026, 6, 25, 18, 0)
    assert p_db.max_total_uses == 50
    assert p_db.max_uses_per_customer == 2
    assert p_db.is_active is True


def test_edit_scheduled_promotion(app_context):
    app, client = app_context
    client.post('/auth/login', data={'email': 'admin@pos.com', 'password': 'password123'})
    
    emp = Employee.query.first()
    b = Branch.query.first()
    burger = MenuItem.query.filter_by(name="Classic Burger").first()
    cat_mains = Category.query.filter_by(name="Mains").first()
    
    today = datetime.datetime.now().date()
    
    # 1. Create a scheduled promotion
    sched = ScheduledPromotion(
        name="Orig Sched",
        discount_type="percent",
        discount_value=10,
        applies_to_type="item",
        item_id=burger.item_id,
        start_date=today,
        end_date=today,
        is_active=True,
        branch_id=b.branch_id,
        created_by=emp.employee_id
    )
    db.session.add(sched)
    db.session.commit()
    sched_id = sched.id
    
    # 2. Edit scheduled promotion to target category instead
    rv = client.post(f'/admin/promotions/scheduled/{sched_id}/edit', data={
        'name': 'Updated Sched',
        'description': 'Updated Description',
        'discount_type': 'fixed',
        'discount_value': '3.00',
        'applies_to_type': 'category',
        'category_id': str(cat_mains.category_id),
        'start_date': '2026-06-21',
        'end_date': '2026-06-22',
        'start_time': '12:00',
        'end_time': '14:00',
        'days_of_week': ['Monday', 'Wednesday'],
        'is_active': '0'
    })
    assert rv.status_code == 302
    
    # Verify updated values in database
    s_db = db.session.get(ScheduledPromotion, sched_id)
    assert s_db.name == 'Updated Sched'
    assert s_db.description == 'Updated Description'
    assert s_db.discount_type == 'fixed'
    assert float(s_db.discount_value) == 3.00
    assert s_db.applies_to_type == 'category'
    assert s_db.category_id == cat_mains.category_id
    assert s_db.item_id is None
    assert s_db.start_date == datetime.date(2026, 6, 21)
    assert s_db.end_date == datetime.date(2026, 6, 22)
    assert s_db.start_time == datetime.time(12, 0)
    assert s_db.end_time == datetime.time(14, 0)
    assert s_db.days_of_week == 'Monday,Wednesday'
    assert s_db.is_active is False




