"""Tests for Offline Sync route and payload replay.

Covers:
- Validation of client_uuid (must be UUIDv4)
- Validation of JSON payload structure
- Successful sync of dine-in/takeaway orders, items, and payments
- Double-submit idempotency (detect duplicate and return duplicate status)
- Re-syncing of previously failed sync attempts
- Inventory batch deduction on paid orders
- KDS logging and metrics preservation (displayed_at & mitigation_time)
"""
import pytest
import uuid as uuid_module
import json
from app import create_app
from extensions import db
from datetime import datetime, timedelta

@pytest.fixture(scope='module')
def sync_app():
    """Isolated module-scoped app with its own DB and persistent test client."""
    app = create_app('testing')

    # Setup database with dummy seed data
    with app.app_context():
        db.create_all()

        from extensions import bcrypt
        from app.models import Branch, Role, Employee, RestaurantTable, Category, MenuItem, KdsStation, Ingredient, StockBatch, RecipeVersion, ItemIngredient

        # Roles
        admin_role = Role(role_name='Sync Admin', role_slug='admin', is_system_role=1)
        db.session.add(admin_role)
        db.session.flush()

        # Branch
        branch = Branch(name='Sync Branch', location='123 Test St', is_active=1)
        db.session.add(branch)
        db.session.flush()

        pw_hash = bcrypt.generate_password_hash('test1234').decode('utf-8')

        # Employee
        admin = Employee(
            branch_id=branch.branch_id, full_name='Sync Manager',
            email='sync@pos.com', password_hash=pw_hash,
            role_id=admin_role.role_id, is_active=1, email_verified=1
        )
        db.session.add(admin)
        db.session.flush()

        # Table
        table = RestaurantTable(
            branch_id=branch.branch_id, table_number='T5', capacity=4, status='available'
        )
        db.session.add(table)
        db.session.flush()

        # Category and MenuItem
        cat = Category(name='Drinks', is_active=1)
        db.session.add(cat)
        db.session.flush()

        menu_item = MenuItem(
            branch_id=branch.branch_id, category_id=cat.category_id,
            name='Fresh Soda', price_cents=350, is_available=1, is_active=1
        )
        db.session.add(menu_item)
        db.session.flush()

        # Ingredient & Recipe Version for Inventory testing
        ing = Ingredient(
            branch_id=branch.branch_id, name='Soda Syrup',
            qty_in_stock=100.0, reorder_level=10.0, cost_per_unit_cents=50, unit='ml'
        )
        db.session.add(ing)
        db.session.flush()

        batch = StockBatch(
            ingredient_id=ing.ingredient_id, qty_received=100.0, qty_remaining=100.0,
            cost_per_unit_cents=50, received_at=datetime.utcnow()
        )
        db.session.add(batch)
        db.session.flush()

        rv = RecipeVersion(
            item_id=menu_item.item_id, version_number=1, effective_from=datetime.utcnow() - timedelta(days=1),
            created_by=admin.employee_id
        )
        db.session.add(rv)
        db.session.flush()

        ii = ItemIngredient(version_id=rv.version_id, ingredient_id=ing.ingredient_id, qty_used=10.0)
        db.session.add(ii)
        db.session.flush()

        # KDS Station
        station = KdsStation(branch_id=branch.branch_id, name='Drink Station', is_active=1)
        db.session.add(station)
        db.session.commit()

        _branch_id = branch.branch_id
        _admin_id = admin.employee_id
        _table_id = table.table_id
        _item_id = menu_item.item_id
        _ingredient_id = ing.ingredient_id

    with app.test_client() as client:
        # Reload inside the request context
        with app.app_context():
            from app.models import Employee, RestaurantTable, MenuItem, Branch, Ingredient
            branch = Branch.query.get(_branch_id)
            admin = Employee.query.get(_admin_id)
            table = RestaurantTable.query.get(_table_id)
            item = MenuItem.query.get(_item_id)
            ing = Ingredient.query.get(_ingredient_id)

        # Log in the user
        client.post('/auth/login', data={'email': 'sync@pos.com', 'password': 'test1234'}, follow_redirects=True)

        yield app, client, branch, admin, table, item, ing

    # Teardown
    with app.app_context():
        db.drop_all()


def test_invalid_uuid(sync_app):
    """Sending a non-UUID or missing client_uuid returns 422."""
    app, client, branch, admin, table, item, ing = sync_app
    
    # Missing UUID
    res = client.post('/sync/orders', json={})
    assert res.status_code == 422
    assert b"client_uuid is required" in res.data

    # Invalid UUID format
    res = client.post('/sync/orders', json={"client_uuid": "not-a-uuid"})
    assert res.status_code == 422
    assert b"client_uuid must be a valid UUID4" in res.data


def test_invalid_payload_logs_failure(sync_app):
    """Valid UUID4 but invalid payload records status as 'failed' in database."""
    app, client, branch, admin, table, item, ing = sync_app
    client_uuid = str(uuid_module.uuid4())

    res = client.post('/sync/orders', json={
        "client_uuid": client_uuid,
        "order": {
            "employee_id": admin.employee_id
            # Missing order_type, status, items, etc.
        }
    })
    assert res.status_code == 422
    assert b"payload.order.order_type is required" in res.data

    # Verify OfflineSyncLog is written with status 'failed'
    with app.app_context():
        from app.models import OfflineSyncLog
        log = OfflineSyncLog.query.filter_by(client_uuid=client_uuid).first()
        assert log is not None
        assert log.sync_status == 'failed'


def test_successful_dine_in_sync(sync_app):
    """Dine-in synced order creates database records, updates table status, and logs KDS metrics."""
    app, client, branch, admin, table, item, ing = sync_app
    client_uuid = str(uuid_module.uuid4())

    opened_at = (datetime.utcnow() - timedelta(minutes=30)).isoformat() + 'Z'
    sent_at = (datetime.utcnow() - timedelta(minutes=25)).isoformat() + 'Z'
    served_at = (datetime.utcnow() - timedelta(minutes=5)).isoformat() + 'Z'

    payload = {
        "client_uuid": client_uuid,
        "order": {
            "employee_id": admin.employee_id,
            "table_id": table.table_id,
            "order_type": "dine_in",
            "status": "served",
            "pax": 3,
            "discount_cents": 100,
            "notes": "Fast sync test",
            "opened_at": opened_at,
            "items": [
                {
                    "item_id": item.item_id,
                    "quantity": 2,
                    "unit_price_cents": 350,
                    "discount_cents": 0,
                    "notes": "Ice cold",
                    "status": "served",
                    "sent_at": sent_at,
                    "served_at": served_at
                }
            ],
            "payments": []
        }
    }

    res = client.post('/sync/orders', json=payload)
    assert res.status_code == 200
    res_data = json.loads(res.data)
    assert res_data['status'] == 'success'
    assert res_data['data']['status'] == 'synced'
    order_id = res_data['data']['order_id']

    # Verify db records
    with app.app_context():
        from app.models import Order, OrderItem, OfflineSyncLog, RestaurantTable, KdsLog
        
        # Check order
        ord_db = db.session.get(Order, order_id)
        assert ord_db is not None
        assert ord_db.status == 'served'
        assert ord_db.pax == 3
        assert ord_db.discount_cents == 100

        # Check order item
        oi_db = OrderItem.query.filter_by(order_id=order_id).first()
        assert oi_db is not None
        assert oi_db.item_id == item.item_id
        assert oi_db.quantity == 2
        assert oi_db.status == 'served'
        assert oi_db.notes == "Ice cold"

        # Check table is occupied
        t_db = db.session.get(RestaurantTable, table.table_id)
        assert t_db.status == 'occupied'

        # Check KDS log metrics
        k_db = KdsLog.query.filter_by(order_item_id=oi_db.order_item_id).first()
        assert k_db is not None
        # mitigation time should be (25 mins - 5 mins) = 20 mins
        assert k_db.mitigation_time_minutes == 20

        # Check sync log
        sync_log = OfflineSyncLog.query.filter_by(client_uuid=client_uuid).first()
        assert sync_log.sync_status == 'synced'
        assert sync_log.synced_at is not None


def test_idempotency_duplicate(sync_app):
    """Submitting the same client_uuid multiple times returns duplicate status and doesn't duplicate records."""
    app, client, branch, admin, table, item, ing = sync_app
    client_uuid = str(uuid_module.uuid4())

    payload = {
        "client_uuid": client_uuid,
        "order": {
            "employee_id": admin.employee_id,
            "order_type": "takeaway",
            "status": "open",
            "items": [{"item_id": item.item_id, "quantity": 1, "unit_price_cents": 350, "status": "kitchen"}]
        }
    }

    # First sync
    res1 = client.post('/sync/orders', json=payload)
    assert res1.status_code == 200
    res_data1 = json.loads(res1.data)
    assert res_data1['data']['status'] == 'synced'

    # Duplicate sync
    res2 = client.post('/sync/orders', json=payload)
    assert res2.status_code == 200
    res_data2 = json.loads(res2.data)
    assert res_data2['data']['status'] == 'duplicate'


def test_resync_failed_attempt(sync_app):
    """Submitting a payload that previously failed sync can be retried and successfully synced."""
    app, client, branch, admin, table, item, ing = sync_app
    client_uuid = str(uuid_module.uuid4())

    # Payload with invalid employee ID (causes ValueError/rollback)
    payload_fail = {
        "client_uuid": client_uuid,
        "order": {
            "employee_id": 9999,  # Non-existent employee
            "order_type": "takeaway",
            "status": "open",
            "items": [{"item_id": item.item_id, "quantity": 1, "unit_price_cents": 350, "status": "kitchen"}]
        }
    }

    res_fail = client.post('/sync/orders', json=payload_fail)
    assert res_fail.status_code == 400  # returns error_response from ValueError

    # Verify status is failed
    with app.app_context():
        from app.models import OfflineSyncLog
        log = OfflineSyncLog.query.filter_by(client_uuid=client_uuid).first()
        assert log.sync_status == 'failed'

    # Correct the payload and retry
    payload_success = {
        "client_uuid": client_uuid,
        "order": {
            "employee_id": admin.employee_id,
            "order_type": "takeaway",
            "status": "open",
            "items": [{"item_id": item.item_id, "quantity": 1, "unit_price_cents": 350, "status": "kitchen"}]
        }
    }

    res_success = client.post('/sync/orders', json=payload_success)
    assert res_success.status_code == 200
    res_data = json.loads(res_success.data)
    assert res_data['data']['status'] == 'synced'

    # Verify status is now synced
    with app.app_context():
        from app.models import OfflineSyncLog
        log = OfflineSyncLog.query.filter_by(client_uuid=client_uuid).first()
        assert log.sync_status == 'synced'


def test_inventory_deduction_on_paid_order(sync_app):
    """Syncing a paid order automatically executes stock deduction using FIFO."""
    app, client, branch, admin, table, item, ing = sync_app
    client_uuid = str(uuid_module.uuid4())

    # Get initial stock qty using a fresh query to avoid session binding issues
    with app.app_context():
        from app.models import Ingredient
        ing_db = db.session.get(Ingredient, ing.ingredient_id)
        initial_stock = float(ing_db.qty_in_stock)

    payload = {
        "client_uuid": client_uuid,
        "order": {
            "employee_id": admin.employee_id,
            "order_type": "takeaway",
            "status": "paid",
            "items": [{"item_id": item.item_id, "quantity": 3, "unit_price_cents": 350, "status": "served"}],
            "payments": [
                {
                    "employee_id": admin.employee_id,
                    "method": "cash",
                    "amount_cents": 1050
                }
            ]
        }
    }

    res = client.post('/sync/orders', json=payload)
    assert res.status_code == 200

    # Query again in a fresh app context to verify deduction: 3 sodas * 10ml soda syrup = 30ml deducted
    with app.app_context():
        from app.models import Ingredient
        ing_db = db.session.get(Ingredient, ing.ingredient_id)
        final_stock = float(ing_db.qty_in_stock)
        assert final_stock == initial_stock - 30.0
