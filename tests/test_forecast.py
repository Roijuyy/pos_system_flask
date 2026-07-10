import pytest
from app.models import (
    Order, OrderItem, MenuItem, Ingredient, RecipeVersion,
    ItemIngredient, Branch, Employee, Category
)
from extensions import db, bcrypt
from datetime import datetime, timedelta
from decimal import Decimal
from app.services.forecast_service import generate_demand_forecast

@pytest.fixture(autouse=True)
def setup_forecast_test_data(app_context):
    app, client = app_context
    with app.app_context():
        # Clear existing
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
        
        # 1. Create Branches
        b1 = Branch(name="Forecast Branch A", is_active=1)
        b2 = Branch(name="Forecast Branch B", is_active=1)
        db.session.add_all([b1, b2])
        db.session.commit()
        
        # 2. Create Employee
        pw_hash = bcrypt.generate_password_hash("password123").decode('utf-8')
        manager = Employee(
            branch_id=b1.branch_id, full_name="Manager User",
            email="manager@pos.com", password_hash=pw_hash,
            role="manager", is_active=1, email_verified=1
        )
        db.session.add(manager)
        db.session.commit()
        
        # 3. Create Categories & Menu Items
        cat = Category(name="Burgers", is_active=1)
        db.session.add(cat)
        db.session.commit()
        
        item1 = MenuItem(category_id=cat.category_id, name="Double Cheeseburger", price_cents=850, is_available=1, is_active=1, branch_id=b1.branch_id)
        item2 = MenuItem(category_id=cat.category_id, name="Veggie Burger", price_cents=750, is_available=1, is_active=1, branch_id=b1.branch_id)
        db.session.add_all([item1, item2])
        db.session.commit()
        
        # 4. Create Ingredients & Recipes
        beef = Ingredient(name="Beef Patty", unit="pcs", qty_in_stock=Decimal("10.0"), cost_per_unit_cents=100, branch_id=b1.branch_id)
        bun = Ingredient(name="Burger Bun", unit="pcs", qty_in_stock=Decimal("2.0"), cost_per_unit_cents=20, branch_id=b1.branch_id)
        db.session.add_all([beef, bun])
        db.session.commit()
        
        # Recipe for double cheeseburger (2 beef patties, 1 bun)
        rv = RecipeVersion(item_id=item1.item_id, version_number=1, effective_from=datetime.utcnow() - timedelta(days=30))
        db.session.add(rv)
        db.session.commit()
        
        ii1 = ItemIngredient(version_id=rv.version_id, ingredient_id=beef.ingredient_id, qty_used=Decimal("2.0"))
        ii2 = ItemIngredient(version_id=rv.version_id, ingredient_id=bun.ingredient_id, qty_used=Decimal("1.0"))
        db.session.add_all([ii1, ii2])
        db.session.commit()
        
    yield


def test_forecast_math_calculation(app_context):
    app, client = app_context
    
    with app.app_context():
        b1 = Branch.query.filter_by(name="Forecast Branch A").first()
        item1 = MenuItem.query.filter_by(name="Double Cheeseburger").first()
        manager = Employee.query.filter_by(email="manager@pos.com").first()
        
        # Create historical sales:
        # Let's say target day is tomorrow (which has weekday W).
        # We place sales on matching weekdays in the past (e.g. 1 week ago and 2 weeks ago).
        # We will run 4 weeks back forecast.
        tomorrow = datetime.utcnow() + timedelta(days=1)
        target_weekday = tomorrow.weekday()
        
        # 1 week ago: same weekday
        date_1w_ago = tomorrow - timedelta(weeks=1)
        # Afternoon order: quantity = 3
        order1 = Order(branch_id=b1.branch_id, employee_id=manager.employee_id, status='paid', opened_at=date_1w_ago.replace(hour=14, minute=0))
        db.session.add(order1)
        db.session.commit()
        
        oi1 = OrderItem(order_id=order1.order_id, item_id=item1.item_id, quantity=3, unit_price_cents=850, status='served')
        db.session.add(oi1)
        db.session.commit()
        
        # 2 weeks ago: same weekday
        date_2w_ago = tomorrow - timedelta(weeks=2)
        # Night order: quantity = 5
        order2 = Order(branch_id=b1.branch_id, employee_id=manager.employee_id, status='paid', opened_at=date_2w_ago.replace(hour=19, minute=0))
        db.session.add(order2)
        db.session.commit()
        
        oi2 = OrderItem(order_id=order2.order_id, item_id=item1.item_id, quantity=5, unit_price_cents=850, status='served')
        db.session.add(oi2)
        db.session.commit()
        
        # Forecast! We look back 4 weeks.
        # So occurrences of target_weekday in the last 4 weeks is exactly 4.
        # Average afternoon: 3 / 4 = 0.75
        # Average night: 5 / 4 = 1.25
        # Daily total average: (3 + 5) / 4 = 2.00
        forecast = generate_demand_forecast(b1.branch_id, tomorrow.date(), weeks_back=4)
        
        assert forecast["target_weekday"] == tomorrow.strftime('%A')
        assert forecast["weeks_back"] == 4
        assert forecast["occurrences"] == 4
        
        item_forecast = next((x for x in forecast["item_forecasts"] if x["item_id"] == item1.item_id), None)
        assert item_forecast is not None
        assert item_forecast["shifts"]["afternoon"] == 0.75
        assert item_forecast["shifts"]["night"] == 1.25
        assert item_forecast["shifts"]["morning"] == 0.0
        assert item_forecast["daily_total"] == 2.00
        
        # Ingredient demands:
        # Beef Patty needed per double cheeseburger = 2.0. So 2.0 * 2.00 = 4.0 patties.
        # Burger Bun needed per double cheeseburger = 1.0. So 1.0 * 2.00 = 2.0 buns.
        beef_patty = next((x for x in forecast["ingredient_forecasts"] if x["ingredient_name"] == "Beef Patty"), None)
        assert beef_patty is not None
        assert beef_patty["qty_demanded"] == 4.0
        assert beef_patty["qty_in_stock"] == 10.0
        assert beef_patty["shortage"] == 0.0
        
        burger_bun = next((x for x in forecast["ingredient_forecasts"] if x["ingredient_name"] == "Burger Bun"), None)
        assert burger_bun is not None
        assert burger_bun["qty_demanded"] == 2.0
        assert burger_bun["qty_in_stock"] == 2.0
        assert burger_bun["shortage"] == 0.0


def test_forecast_branch_isolation(app_context):
    app, client = app_context
    
    with app.app_context():
        b1 = Branch.query.filter_by(name="Forecast Branch A").first()
        b2 = Branch.query.filter_by(name="Forecast Branch B").first()
        item1 = MenuItem.query.filter_by(name="Double Cheeseburger").first()
        manager = Employee.query.filter_by(email="manager@pos.com").first()
        
        tomorrow = datetime.utcnow() + timedelta(days=1)
        date_1w_ago = tomorrow - timedelta(weeks=1)
        
        # Order on branch B (should be ignored for branch A forecast)
        order_b2 = Order(branch_id=b2.branch_id, employee_id=manager.employee_id, status='paid', opened_at=date_1w_ago.replace(hour=14, minute=0))
        db.session.add(order_b2)
        db.session.commit()
        
        oi = OrderItem(order_id=order_b2.order_id, item_id=item1.item_id, quantity=10, unit_price_cents=850, status='served')
        db.session.add(oi)
        db.session.commit()
        
        # Forecast for branch A should be zero
        forecast_a = generate_demand_forecast(b1.branch_id, tomorrow.date(), weeks_back=4)
        assert len(forecast_a["item_forecasts"]) == 0
        
        # Forecast for branch B should be 10 / 4 = 2.5
        forecast_b = generate_demand_forecast(b2.branch_id, tomorrow.date(), weeks_back=4)
        assert len(forecast_b["item_forecasts"]) == 1
        assert forecast_b["item_forecasts"][0]["daily_total"] == 2.50


def test_forecast_route_loads(app_context):
    app, client = app_context
    client.post('/auth/login', data={'email': 'manager@pos.com', 'password': 'password123'})
    
    rv = client.get('/reports/forecast')
    assert rv.status_code == 200
    assert b'Demand Forecasting' in rv.data
    assert b'Menu Item Forecast' in rv.data
    assert b'Ingredient Requirements' in rv.data
