import pytest
import datetime
from app.models import Ingredient, StockBatch, WasteLog, Branch, Employee
from extensions import db, bcrypt
from app.services import inventory_service

@pytest.fixture(autouse=True)
def setup_waste_test_data(app_context):
    app, client = app_context
    with app.app_context():
        # Clean data
        db.session.query(WasteLog).delete()
        db.session.query(StockBatch).delete()
        db.session.query(Ingredient).delete()
        db.session.query(Employee).delete()
        db.session.query(Branch).delete()
        db.session.commit()
        
        # 1. Create Branch
        b = Branch(name="Waste Test Branch", is_active=1)
        db.session.add(b)
        db.session.commit()
        
        # 2. Create Employee
        pw_hash = bcrypt.generate_password_hash("password123").decode('utf-8')
        admin = Employee(
            branch_id=b.branch_id, full_name="Admin User",
            email="admin@pos.com", password_hash=pw_hash,
            role="admin", is_active=1, email_verified=1
        )
        db.session.add(admin)
        db.session.commit()
        
        # 3. Create Ingredient & Stock Batches
        ing = Ingredient(
            name="Tomato Sauce", unit="kg", qty_in_stock=10.0,
            cost_per_unit_cents=100, reorder_level=2.0, branch_id=b.branch_id
        )
        db.session.add(ing)
        db.session.commit()
        
        # 2 batches of 5kg each
        batch1 = StockBatch(
            ingredient_id=ing.ingredient_id, qty_received=5.0, qty_remaining=5.0,
            cost_per_unit_cents=100, received_at=datetime.datetime.utcnow() - datetime.timedelta(days=2)
        )
        batch2 = StockBatch(
            ingredient_id=ing.ingredient_id, qty_received=5.0, qty_remaining=5.0,
            cost_per_unit_cents=120, received_at=datetime.datetime.utcnow() - datetime.timedelta(days=1)
        )
        db.session.add_all([batch1, batch2])
        db.session.commit()

    yield


def test_log_waste_service_validation_and_fifo(app_context):
    app, client = app_context
    with app.app_context():
        ing = Ingredient.query.filter_by(name="Tomato Sauce").first()
        admin = Employee.query.filter_by(email="admin@pos.com").first()
        
        # 1. Deduct 6kg of waste (should consume all 5kg of batch1, and 1kg of batch2)
        waste = inventory_service.log_waste(
            ingredient_id=ing.ingredient_id,
            qty=6.0,
            reason="expiry",
            recorded_by=admin.employee_id,
            branch_id=admin.branch_id
        )
        
        assert waste.qty == 6.0
        assert float(ing.qty_in_stock) == 4.0
        
        batches = StockBatch.query.filter_by(ingredient_id=ing.ingredient_id).order_by(StockBatch.received_at).all()
        assert batches[0].qty_remaining == 0.0
        assert batches[1].qty_remaining == 4.0


def test_log_waste_exceeds_available_stock_rejection(app_context):
    app, client = app_context
    with app.app_context():
        ing = Ingredient.query.filter_by(name="Tomato Sauce").first()
        admin = Employee.query.filter_by(email="admin@pos.com").first()
        
        # Trying to waste 11kg when stock is 10kg
        with pytest.raises(ValueError) as exc:
            inventory_service.log_waste(
                ingredient_id=ing.ingredient_id,
                qty=11.0,
                reason="damage",
                recorded_by=admin.employee_id,
                branch_id=admin.branch_id
            )
        assert "cannot exceed available stock" in str(exc.value)


def test_log_waste_invalid_quantity_rejection(app_context):
    app, client = app_context
    with app.app_context():
        ing = Ingredient.query.filter_by(name="Tomato Sauce").first()
        admin = Employee.query.filter_by(email="admin@pos.com").first()
        
        # Try to log 0 waste
        with pytest.raises(ValueError) as exc:
            inventory_service.log_waste(
                ingredient_id=ing.ingredient_id,
                qty=0.0,
                reason="expiry",
                recorded_by=admin.employee_id,
                branch_id=admin.branch_id
            )
        assert "greater than zero" in str(exc.value)
        
        # Try to log negative waste
        with pytest.raises(ValueError) as exc:
            inventory_service.log_waste(
                ingredient_id=ing.ingredient_id,
                qty=-2.5,
                reason="expiry",
                recorded_by=admin.employee_id,
                branch_id=admin.branch_id
            )
        assert "greater than zero" in str(exc.value)


def test_waste_route_validation_and_note_merging(app_context):
    app, client = app_context
    client.post('/auth/login', data={'email': 'admin@pos.com', 'password': 'password123'})
    
    with app.app_context():
        ing = Ingredient.query.filter_by(name="Tomato Sauce").first()
        ing_id = ing.ingredient_id
    
    # Post with valid reason and business note
    rv = client.post('/inventory/waste', data={
        'ingredient_id': ing_id,
        'qty': '3.000',
        'reason': 'expiry',
        'note': 'spilled by kitchen chef'
    })
    assert rv.status_code == 302
    
    with app.app_context():
        # Retrieve waste log
        waste = WasteLog.query.filter_by(ingredient_id=ing_id).first()
        assert waste is not None
        assert waste.reason == 'expiry: spilled by kitchen chef'
        assert float(waste.qty) == 3.0
        
        ing = db.session.get(Ingredient, ing_id)
        assert float(ing.qty_in_stock) == 7.0


def test_waste_route_invalid_reason_rejection(app_context):
    app, client = app_context
    client.post('/auth/login', data={'email': 'admin@pos.com', 'password': 'password123'})
    
    with app.app_context():
        ing = Ingredient.query.filter_by(name="Tomato Sauce").first()
        ing_id = ing.ingredient_id
        
    # Post with an arbitrary invalid reason not in UI selectable reasons list
    rv = client.post('/inventory/waste', data={
        'ingredient_id': ing_id,
        'qty': '2.000',
        'reason': 'not_a_real_reason',
        'note': 'unauthorized change'
    })
    
    # Should redirect, but flash an error and reject creation
    assert rv.status_code == 302
    with app.app_context():
        waste = WasteLog.query.filter_by(ingredient_id=ing_id).first()
        assert waste is None
        
        ing = db.session.get(Ingredient, ing_id)
        assert float(ing.qty_in_stock) == 10.0
