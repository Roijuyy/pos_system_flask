"""Tests for KDS (Kitchen Display System) workflow.

Covers:
- Full status transition lifecycle: pending → kitchen → preparing → ready → served
- Invalid transition rejection
- Branch isolation on KDS endpoints
- KDS service helper functions
- Timestamps are recorded at the right transition
"""
import pytest
from app import create_app
from extensions import db


@pytest.fixture(scope='module')
def kds_app():
    """Isolated module-scoped app with its own DB and persistent test client.

    DB setup runs in one app_context block, which is closed before yielding
    the test client. This avoids Flask context-var corruption where login_user()
    fails to persist because two app contexts are stacked.
    """
    app = create_app('testing')

    # --- Setup phase: run all DB work in a dedicated context, then close it ---
    with app.app_context():
        db.create_all()

        from extensions import bcrypt
        from app.models import Branch, Role, Employee, RestaurantTable, Category, MenuItem, KdsStation

        admin_role = Role(role_name='KDS Admin', role_slug='admin', is_system_role=1)
        kitchen_role = Role(role_name='KDS Kitchen', role_slug='kitchen', is_system_role=1)
        db.session.add_all([admin_role, kitchen_role])
        db.session.flush()

        from app.models import Permission, RolePermission
        kds_view_perm = Permission(permission_key='kds:view', module='kds', action='view')
        kds_view_stats_perm = Permission(permission_key='kds:view_stats', module='kds', action='view_stats')
        db.session.add_all([kds_view_perm, kds_view_stats_perm])
        db.session.flush()

        rp_kitchen = RolePermission(role_id=kitchen_role.role_id, permission_id=kds_view_perm.permission_id)
        rp_admin_view = RolePermission(role_id=admin_role.role_id, permission_id=kds_view_perm.permission_id)
        rp_admin_stats = RolePermission(role_id=admin_role.role_id, permission_id=kds_view_stats_perm.permission_id)
        db.session.add_all([rp_kitchen, rp_admin_view, rp_admin_stats])
        db.session.flush()

        branch = Branch(name='KDS Test Branch', location='1 Test St', is_active=1)
        db.session.add(branch)
        db.session.flush()

        pw_hash = bcrypt.generate_password_hash('test1234').decode('utf-8')

        admin = Employee(
            branch_id=branch.branch_id, full_name='KDS Admin',
            email='admin@pos.com', password_hash=pw_hash,
            role_id=admin_role.role_id, is_active=1, email_verified=1
        )
        kitchen_staff = Employee(
            branch_id=branch.branch_id, full_name='KDS Kitchen',
            email='kitchen@pos.com', password_hash=pw_hash,
            role_id=kitchen_role.role_id, is_active=1, email_verified=1
        )
        db.session.add_all([admin, kitchen_staff])
        db.session.flush()

        table = RestaurantTable(
            branch_id=branch.branch_id, table_number=99, capacity=4, status='available'
        )
        cat = Category(name='KDS Food', is_active=1)
        db.session.add_all([table, cat])
        db.session.flush()

        item = MenuItem(
            branch_id=branch.branch_id, category_id=cat.category_id,
            name='Test Burger', price_cents=1000, is_available=1, is_active=1
        )
        db.session.add(item)
        db.session.flush()

        station = KdsStation(branch_id=branch.branch_id, name='KDS Grill', is_active=1)
        db.session.add(station)
        db.session.commit()

        # Capture plain-int IDs before context closes
        _branch_id   = branch.branch_id
        _admin_id    = admin.employee_id
        _kitchen_id  = kitchen_staff.employee_id
        _table_id    = table.table_id
        _item_id     = item.item_id
        _station_id  = station.station_id
    # app_context exits here — DB committed, no stacked contexts

    # --- Yield phase: fresh test_client, no outer app_context ---
    with app.test_client() as client:
        # Reload ORM objects inside this client's per-request app_context
        with app.app_context():
            from app.models import Employee, RestaurantTable, MenuItem, KdsStation, Branch
            branch        = Branch.query.get(_branch_id)
            admin         = Employee.query.get(_admin_id)
            kitchen_staff = Employee.query.get(_kitchen_id)
            item          = MenuItem.query.get(_item_id)
            table         = RestaurantTable.query.get(_table_id)
            station       = KdsStation.query.get(_station_id)

        yield app, client, branch, admin, kitchen_staff, item, table, station

    # --- Teardown ---
    with app.app_context():
        db.drop_all()


def login(client, email, password):
    return client.post('/auth/login', data={'email': email, 'password': password}, follow_redirects=True)


# ─── Unit: status transition state machine ───────────────────────────────────

class TestStatusTransitions:

    def test_full_lifecycle_pending_to_served(self, kds_app):
        """pending → kitchen → preparing → ready → served should all succeed."""
        app, client, branch, admin, kitchen_staff, item, table, station = kds_app
        with app.app_context():
            from app.services.order_service import (
                create_order, add_item, send_to_kitchen, update_item_status
            )

            order = create_order(branch.branch_id, table.table_id, admin.employee_id,
                                  'dine_in', 2, None)
            oi = add_item(order.order_id, item.item_id, 1, None, 1, [])
            assert oi.status == 'pending'

            sent = send_to_kitchen(order.order_id, [oi.order_item_id])
            assert len(sent) == 1
            assert sent[0].status == 'kitchen'
            assert sent[0].sent_at is not None

            from extensions import db as _db
            _db.session.refresh(oi)
            assert oi.status == 'kitchen'

            update_item_status(oi.order_item_id, 'preparing')
            _db.session.refresh(oi)
            assert oi.status == 'preparing'
            assert oi.started_at is not None

            update_item_status(oi.order_item_id, 'ready')
            _db.session.refresh(oi)
            assert oi.status == 'ready'
            assert oi.ready_at is not None

            update_item_status(oi.order_item_id, 'served')
            _db.session.refresh(oi)
            assert oi.status == 'served'
            assert oi.served_at is not None

    def test_skip_preparing_kitchen_to_ready(self, kds_app):
        """kitchen → ready (skipping preparing) is allowed."""
        app, client, branch, admin, _, item, table, station = kds_app
        with app.app_context():
            from app.services.order_service import create_order, add_item, send_to_kitchen, update_item_status
            from extensions import db as _db

            order = create_order(branch.branch_id, table.table_id, admin.employee_id,
                                  'dine_in', 1, None)
            oi = add_item(order.order_id, item.item_id, 1, None, 1, [])
            send_to_kitchen(order.order_id, [oi.order_item_id])
            update_item_status(oi.order_item_id, 'ready')
            _db.session.refresh(oi)
            assert oi.status == 'ready'

    def test_skip_to_served_from_kitchen(self, kds_app):
        """kitchen → served directly (legacy compat) is allowed."""
        app, client, branch, admin, _, item, table, station = kds_app
        with app.app_context():
            from app.services.order_service import create_order, add_item, send_to_kitchen, update_item_status
            from extensions import db as _db

            order = create_order(branch.branch_id, table.table_id, admin.employee_id,
                                  'dine_in', 1, None)
            oi = add_item(order.order_id, item.item_id, 1, None, 1, [])
            send_to_kitchen(order.order_id, [oi.order_item_id])
            update_item_status(oi.order_item_id, 'served')
            _db.session.refresh(oi)
            assert oi.status == 'served'

    def test_invalid_transition_pending_to_served(self, kds_app):
        """pending → served is invalid and should raise."""
        app, client, branch, admin, _, item, table, station = kds_app
        with app.app_context():
            from app.services.order_service import create_order, add_item, update_item_status
            order = create_order(branch.branch_id, table.table_id, admin.employee_id,
                                  'dine_in', 1, None)
            oi = add_item(order.order_id, item.item_id, 1, None, 1, [])
            with pytest.raises(ValueError, match="Invalid transition"):
                update_item_status(oi.order_item_id, 'served')

    def test_invalid_transition_served_to_kitchen(self, kds_app):
        """served → kitchen is invalid (no going back)."""
        app, client, branch, admin, _, item, table, station = kds_app
        with app.app_context():
            from app.services.order_service import create_order, add_item, send_to_kitchen, update_item_status
            order = create_order(branch.branch_id, table.table_id, admin.employee_id,
                                  'dine_in', 1, None)
            oi = add_item(order.order_id, item.item_id, 1, None, 1, [])
            send_to_kitchen(order.order_id, [oi.order_item_id])
            update_item_status(oi.order_item_id, 'served')
            with pytest.raises(ValueError, match="Invalid transition"):
                update_item_status(oi.order_item_id, 'kitchen')

    def test_cancel_from_preparing(self, kds_app):
        """preparing → cancelled is allowed."""
        app, client, branch, admin, _, item, table, station = kds_app
        with app.app_context():
            from app.services.order_service import create_order, add_item, send_to_kitchen, update_item_status
            from extensions import db as _db
            order = create_order(branch.branch_id, table.table_id, admin.employee_id,
                                  'dine_in', 1, None)
            oi = add_item(order.order_id, item.item_id, 1, None, 1, [])
            send_to_kitchen(order.order_id, [oi.order_item_id])
            update_item_status(oi.order_item_id, 'preparing')
            update_item_status(oi.order_item_id, 'cancelled')
            _db.session.refresh(oi)
            assert oi.status == 'cancelled'

    def test_cancel_from_ready(self, kds_app):
        """ready → cancelled is allowed."""
        app, client, branch, admin, _, item, table, station = kds_app
        with app.app_context():
            from app.services.order_service import create_order, add_item, send_to_kitchen, update_item_status
            from extensions import db as _db
            order = create_order(branch.branch_id, table.table_id, admin.employee_id,
                                  'dine_in', 1, None)
            oi = add_item(order.order_id, item.item_id, 1, None, 1, [])
            send_to_kitchen(order.order_id, [oi.order_item_id])
            update_item_status(oi.order_item_id, 'ready')
            update_item_status(oi.order_item_id, 'cancelled')
            _db.session.refresh(oi)
            assert oi.status == 'cancelled'


# ─── Unit: KDS service helpers ────────────────────────────────────────────────

class TestKdsServiceHelpers:

    def test_get_active_tickets_includes_preparing_ready(self, kds_app):
        """get_active_tickets must include kitchen, preparing, and ready items."""
        app, client, branch, admin, _, item, table, station = kds_app
        with app.app_context():
            from app.services.order_service import create_order, add_item, send_to_kitchen, update_item_status
            from app.services.kds_service import get_active_tickets

            order = create_order(branch.branch_id, table.table_id, admin.employee_id,
                                  'dine_in', 2, None)
            oi1 = add_item(order.order_id, item.item_id, 1, None, 1, [])
            oi2 = add_item(order.order_id, item.item_id, 2, None, 2, [])
            send_to_kitchen(order.order_id, [oi1.order_item_id, oi2.order_item_id])
            update_item_status(oi1.order_item_id, 'preparing')

            tickets = get_active_tickets(branch.branch_id)
            item_ids = [t['item_id'] for t in tickets]
            assert oi1.order_item_id in item_ids   # preparing
            assert oi2.order_item_id in item_ids   # kitchen

    def test_get_active_tickets_excludes_served(self, kds_app):
        """get_active_tickets must NOT return served items."""
        app, client, branch, admin, _, item, table, station = kds_app
        with app.app_context():
            from app.services.order_service import create_order, add_item, send_to_kitchen, update_item_status
            from app.services.kds_service import get_active_tickets

            order = create_order(branch.branch_id, table.table_id, admin.employee_id,
                                  'dine_in', 1, None)
            oi = add_item(order.order_id, item.item_id, 1, None, 1, [])
            send_to_kitchen(order.order_id, [oi.order_item_id])
            update_item_status(oi.order_item_id, 'served')

            tickets = get_active_tickets(branch.branch_id)
            item_ids = [t['item_id'] for t in tickets]
            assert oi.order_item_id not in item_ids

    def test_get_ticket_summary_counts_active_statuses(self, kds_app):
        """get_ticket_summary returns item IDs for kitchen/preparing/ready, not served."""
        app, client, branch, admin, _, item, table, station = kds_app
        with app.app_context():
            from app.services.order_service import create_order, add_item, send_to_kitchen, update_item_status
            from app.services.kds_service import get_ticket_summary

            order = create_order(branch.branch_id, table.table_id, admin.employee_id,
                                  'dine_in', 1, None)
            oi = add_item(order.order_id, item.item_id, 1, None, 1, [])
            send_to_kitchen(order.order_id, [oi.order_item_id])
            update_item_status(oi.order_item_id, 'preparing')

            summary = get_ticket_summary(branch.branch_id)
            assert oi.order_item_id in [t['id'] for t in summary]

    def test_kds_log_mitigation_time_recorded_on_served(self, kds_app):
        """KdsLog.mitigation_time_minutes should be set when item is marked served."""
        app, client, branch, admin, _, item, table, station = kds_app
        with app.app_context():
            from app.services.order_service import create_order, add_item, send_to_kitchen, update_item_status
            from app.models import KdsLog

            order = create_order(branch.branch_id, table.table_id, admin.employee_id,
                                  'dine_in', 1, None)
            oi = add_item(order.order_id, item.item_id, 1, None, 1, [])
            send_to_kitchen(order.order_id, [oi.order_item_id])
            update_item_status(oi.order_item_id, 'served')

            log = KdsLog.query.filter_by(order_item_id=oi.order_item_id).first()
            assert log is not None
            assert log.mitigation_time_minutes is not None
            assert log.mitigation_time_minutes >= 0


# ─── Route: KDS API endpoints ─────────────────────────────────────────────────

class TestKdsRoutes:
    """Route-level tests using the kds_app fixture (isolated DB + persistent client).

    login() is called at the start of each test. Data is created in a fresh
    app_context() *after* login so the route handler sees the same DB state.
    """

    def test_kds_bump_preparing_route(self, kds_app):
        """POST /kds/api/item/<id>/preparing should succeed for a kitchen item."""
        app, client, branch, admin, _, item, table, station = kds_app
        login(client, admin.email, 'test1234')

        with app.app_context():
            from app.services.order_service import create_order, add_item, send_to_kitchen
            order = create_order(branch.branch_id, table.table_id, admin.employee_id,
                                  'dine_in', 1, None)
            oi = add_item(order.order_id, item.item_id, 1, None, 1, [])
            send_to_kitchen(order.order_id, [oi.order_item_id])
            item_id = oi.order_item_id

        res = client.post(f'/kds/api/item/{item_id}/preparing',
                          content_type='application/json')
        assert res.status_code == 200, res.get_data(as_text=True)
        assert res.get_json()['status'] == 'success'

    def test_kds_bump_ready_route(self, kds_app):
        """POST /kds/api/item/<id>/ready from preparing should succeed."""
        app, client, branch, admin, _, item, table, station = kds_app
        login(client, admin.email, 'test1234')

        with app.app_context():
            from app.services.order_service import create_order, add_item, send_to_kitchen, update_item_status
            order = create_order(branch.branch_id, table.table_id, admin.employee_id,
                                  'dine_in', 1, None)
            oi = add_item(order.order_id, item.item_id, 1, None, 1, [])
            send_to_kitchen(order.order_id, [oi.order_item_id])
            update_item_status(oi.order_item_id, 'preparing')
            item_id = oi.order_item_id

        res = client.post(f'/kds/api/item/{item_id}/ready',
                          content_type='application/json')
        assert res.status_code == 200, res.get_data(as_text=True)
        assert res.get_json()['status'] == 'success'

    def test_kds_bump_served_route(self, kds_app):
        """POST /kds/api/item/<id>/served from ready should succeed."""
        app, client, branch, admin, _, item, table, station = kds_app
        login(client, admin.email, 'test1234')

        with app.app_context():
            from app.services.order_service import create_order, add_item, send_to_kitchen, update_item_status
            order = create_order(branch.branch_id, table.table_id, admin.employee_id,
                                  'dine_in', 1, None)
            oi = add_item(order.order_id, item.item_id, 1, None, 1, [])
            send_to_kitchen(order.order_id, [oi.order_item_id])
            update_item_status(oi.order_item_id, 'ready')
            item_id = oi.order_item_id

        res = client.post(f'/kds/api/item/{item_id}/served',
                          content_type='application/json')
        assert res.status_code == 200, res.get_data(as_text=True)
        assert res.get_json()['status'] == 'success'

    def test_kds_invalid_transition_returns_400(self, kds_app):
        """Bumping a pending item (never sent to kitchen) directly to served → 400."""
        app, client, branch, admin, _, item, table, station = kds_app
        login(client, admin.email, 'test1234')

        with app.app_context():
            from app.services.order_service import create_order, add_item
            order = create_order(branch.branch_id, table.table_id, admin.employee_id,
                                  'dine_in', 1, None)
            oi = add_item(order.order_id, item.item_id, 1, None, 1, [])
            item_id = oi.order_item_id

        res = client.post(f'/kds/api/item/{item_id}/served',
                          content_type='application/json')
        assert res.status_code == 400, res.get_data(as_text=True)

    def test_kds_tickets_api_returns_active_items(self, kds_app):
        """GET /kds/api/tickets should return IDs for active kitchen items."""
        app, client, branch, admin, _, item, table, station = kds_app
        login(client, admin.email, 'test1234')

        with app.app_context():
            from app.services.order_service import create_order, add_item, send_to_kitchen
            order = create_order(branch.branch_id, table.table_id, admin.employee_id,
                                  'dine_in', 1, None)
            oi = add_item(order.order_id, item.item_id, 1, None, 1, [])
            send_to_kitchen(order.order_id, [oi.order_item_id])
            item_id = oi.order_item_id

        res = client.get('/kds/api/tickets')
        assert res.status_code == 200, res.get_data(as_text=True)
        data = res.get_json()
        assert data['success'] is True
        assert item_id in [t['id'] for t in data['data']]

    def test_kds_tickets_full_api_returns_serialisable_data(self, kds_app):
        """GET /kds/api/tickets/full should return full ticket data."""
        app, client, branch, admin, _, item, table, station = kds_app
        login(client, admin.email, 'test1234')

        with app.app_context():
            from app.services.order_service import create_order, add_item, send_to_kitchen
            order = create_order(branch.branch_id, table.table_id, admin.employee_id,
                                  'dine_in', 1, None)
            oi = add_item(order.order_id, item.item_id, 1, None, 1, [])
            send_to_kitchen(order.order_id, [oi.order_item_id])
            item_id = oi.order_item_id

        res = client.get('/kds/api/tickets/full')
        assert res.status_code == 200, res.get_data(as_text=True)
        data = res.get_json()
        assert data['status'] == 'success'
        assert isinstance(data['data'], list)
        ticket = next((t for t in data['data'] if t['item_id'] == item_id), None)
        assert ticket is not None, f"item_id {item_id} not in response"
        assert 'item_name' in ticket
        assert 'order_id' in ticket
        assert 'status' in ticket
        assert ticket['status'] in ('kitchen', 'preparing', 'ready')

    def test_kitchen_serve_legacy_route_still_works(self, kds_app):
        """POST /kitchen/api/serve/<id> (legacy endpoint) should still work."""
        app, client, branch, admin, _, item, table, station = kds_app
        login(client, admin.email, 'test1234')

        with app.app_context():
            from app.services.order_service import create_order, add_item, send_to_kitchen
            order = create_order(branch.branch_id, table.table_id, admin.employee_id,
                                  'dine_in', 1, None)
            oi = add_item(order.order_id, item.item_id, 1, None, 1, [])
            send_to_kitchen(order.order_id, [oi.order_item_id])
            item_id = oi.order_item_id

        res = client.post(f'/kitchen/api/serve/{item_id}',
                          content_type='application/json')
        assert res.status_code == 200, res.get_data(as_text=True)
        assert res.get_json()['status'] == 'success'
