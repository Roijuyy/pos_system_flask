"""Tests for RBAC and Permissions Hardening.

Covers:
- Anonymous access to public menu (/menu/public).
- Restricted access to menu management (/menu) for cashiers/staff.
- Access to helper menu APIs (/menu/api/categories and /menu/api/items/availability) for cashiers.
- Access to employees admin views (/admin/employees) for manager vs cashier.
- Access to changing employee roles (Owner / Admin only).
- Access to tables management (/admin/tables) for manager vs cashier.
- Granular reports API access (sales reports vs inventory reports).
"""
import pytest
import json
from app import create_app
from extensions import db
from app.models import Branch, Role, Employee, RestaurantTable, Category, MenuItem

@pytest.fixture(scope='module')
def rbac_app():
    app = create_app('testing')
    with app.app_context():
        db.create_all()

        from extensions import bcrypt
        from app.models import Permission, RolePermission

        # Seed roles & permissions
        permissions_data = [
            ("dashboard:view", "dashboard", "view"),
            ("pos:view", "pos", "view"),
            ("menu:view", "menu", "view"),
            ("menu:manage", "menu", "manage"),
            ("tables:manage", "tables", "manage"),
            ("kds:view", "kds", "view"),
            ("kds:view_stats", "kds", "view_stats"),
            ("users:manage", "users", "manage"),
            ("roles:manage", "roles", "manage"),
            ("settings:manage", "settings", "manage"),
            ("reports:sales", "reports", "sales"),
            ("reports:inventory", "reports", "inventory"),
            ("inventory:view", "inventory", "view"),
            ("inventory:add_stock", "inventory", "add_stock"),
            ("inventory:adjust_stock", "inventory", "adjust_stock"),
            ("inventory:count_stock", "inventory", "count_stock"),
        ]

        permissions_dict = {}
        for key, mod, act in permissions_data:
            perm = Permission(permission_key=key, module=mod, action=act)
            db.session.add(perm)
            db.session.flush()
            permissions_dict[key] = perm

        admin_role = Role(role_name='Owner / Admin', role_slug='admin', is_system_role=1)
        manager_role = Role(role_name='Branch Manager', role_slug='manager', is_system_role=1)
        cashier_role = Role(role_name='Cashier', role_slug='cashier', is_system_role=1)
        purchaser_role = Role(role_name='Inventory Clerk / Purchaser', role_slug='purchaser', is_system_role=1)

        db.session.add_all([admin_role, manager_role, cashier_role, purchaser_role])
        db.session.flush()

        # Manager perms
        manager_perms = [
            "dashboard:view", "menu:view", "menu:manage", "tables:manage", 
            "kds:view", "kds:view_stats", "users:manage", "reports:sales", 
            "reports:inventory", "inventory:view", "inventory:adjust_stock"
        ]
        for pk in manager_perms:
            rp = RolePermission(role_id=manager_role.role_id, permission_id=permissions_dict[pk].permission_id)
            db.session.add(rp)

        # Cashier perms
        cashier_perms = ["pos:view", "menu:view", "kds:view"]
        for pk in cashier_perms:
            rp = RolePermission(role_id=cashier_role.role_id, permission_id=permissions_dict[pk].permission_id)
            db.session.add(rp)

        # Purchaser perms
        purchaser_perms = ["menu:view", "inventory:view", "reports:inventory"]
        for pk in purchaser_perms:
            rp = RolePermission(role_id=purchaser_role.role_id, permission_id=permissions_dict[pk].permission_id)
            db.session.add(rp)

        # Admin gets all perms
        for p in permissions_dict.values():
            rp = RolePermission(role_id=admin_role.role_id, permission_id=p.permission_id)
            db.session.add(rp)

        db.session.flush()

        branch = Branch(name='Main Branch', location='Loc 1', is_active=1)
        db.session.add(branch)
        db.session.flush()

        pw_hash = bcrypt.generate_password_hash('test1234').decode('utf-8')

        admin = Employee(branch_id=branch.branch_id, full_name='Admin Boss', email='admin@pos.com', password_hash=pw_hash, role_id=admin_role.role_id, is_active=1, email_verified=1)
        manager = Employee(branch_id=branch.branch_id, full_name='Manager Sally', email='sally@pos.com', password_hash=pw_hash, role_id=manager_role.role_id, is_active=1, email_verified=1)
        cashier = Employee(branch_id=branch.branch_id, full_name='Cashier Bob', email='bob@pos.com', password_hash=pw_hash, role_id=cashier_role.role_id, is_active=1, email_verified=1)
        purchaser = Employee(branch_id=branch.branch_id, full_name='Purchaser Pete', email='pete@pos.com', password_hash=pw_hash, role_id=purchaser_role.role_id, is_active=1, email_verified=1)

        db.session.add_all([admin, manager, cashier, purchaser])
        db.session.flush()

        table = RestaurantTable(branch_id=branch.branch_id, table_number='T1', capacity=4, status='available')
        db.session.add(table)
        db.session.commit()

        _branch_id = branch.branch_id
        _admin_id = admin.employee_id
        _manager_id = manager.employee_id
        _cashier_id = cashier.employee_id
        _purchaser_id = purchaser.employee_id
        _table_id = table.table_id

    with app.test_client() as client:
        yield app, client, _branch_id, _admin_id, _manager_id, _cashier_id, _purchaser_id, _table_id

    with app.app_context():
        db.drop_all()


def test_public_menu_unauthenticated(rbac_app):
    """Anonymous customers can view the public menu without login."""
    app, client, branch_id, admin_id, manager_id, cashier_id, purchaser_id, table_id = rbac_app
    # Logout first to ensure anonymous
    client.post('/auth/logout', follow_redirects=True)
    res = client.get('/menu/public')
    assert res.status_code == 200
    assert b'Menu' in res.data


def test_menu_management_restricted(rbac_app):
    """Cashiers cannot access the admin menu view, but managers can."""
    app, client, branch_id, admin_id, manager_id, cashier_id, purchaser_id, table_id = rbac_app
    
    # Login as cashier
    client.post('/auth/logout', follow_redirects=True)
    client.post('/auth/login', data={'email': 'bob@pos.com', 'password': 'test1234'}, follow_redirects=True)
    res = client.get('/menu')
    assert res.status_code == 403

    # Login as manager
    client.post('/auth/logout', follow_redirects=True)
    client.post('/auth/login', data={'email': 'sally@pos.com', 'password': 'test1234'}, follow_redirects=True)
    res = client.get('/menu')
    assert res.status_code == 200


def test_menu_api_helper_allowed_for_cashier(rbac_app):
    """Cashiers can access helper menu endpoints for order taking."""
    app, client, branch_id, admin_id, manager_id, cashier_id, purchaser_id, table_id = rbac_app
    
    client.post('/auth/logout', follow_redirects=True)
    client.post('/auth/login', data={'email': 'bob@pos.com', 'password': 'test1234'}, follow_redirects=True)
    
    res1 = client.get('/menu/api/categories')
    assert res1.status_code == 200
    res1_data = json.loads(res1.data)
    assert res1_data['status'] == 'success'

    res2 = client.get('/menu/api/items/availability')
    assert res2.status_code == 200
    res2_data = json.loads(res2.data)
    assert res2_data['status'] == 'success'


def test_tables_management_restricted(rbac_app):
    """Managers can access tables management, cashiers cannot."""
    app, client, branch_id, admin_id, manager_id, cashier_id, purchaser_id, table_id = rbac_app
    
    # Cashier
    client.post('/auth/logout', follow_redirects=True)
    client.post('/auth/login', data={'email': 'bob@pos.com', 'password': 'test1234'}, follow_redirects=True)
    res = client.get('/admin/tables')
    assert res.status_code == 403

    # Manager
    client.post('/auth/logout', follow_redirects=True)
    client.post('/auth/login', data={'email': 'sally@pos.com', 'password': 'test1234'}, follow_redirects=True)
    res = client.get('/admin/tables')
    assert res.status_code == 200


def test_employee_role_change_restricted(rbac_app):
    """Only admins (roles:manage) can update employee roles, managers cannot."""
    app, client, branch_id, admin_id, manager_id, cashier_id, purchaser_id, table_id = rbac_app

    # Manager attempts to edit role -> Forbidden
    client.post('/auth/logout', follow_redirects=True)
    client.post('/auth/login', data={'email': 'sally@pos.com', 'password': 'test1234'}, follow_redirects=True)
    res = client.post(f'/admin/employees/{cashier_id}/role', data={'new_role_id': 1}, follow_redirects=True)
    assert res.status_code == 403

    # Admin attempts to edit role -> Allowed / Redirects (302/200)
    client.post('/auth/logout', follow_redirects=True)
    client.post('/auth/login', data={'email': 'admin@pos.com', 'password': 'test1234'}, follow_redirects=True)
    res = client.post(f'/admin/employees/{cashier_id}/role', data={'new_role_id': 2}, follow_redirects=True)
    assert res.status_code == 200


def test_granular_reports_access(rbac_app):
    """Granular check: Purchaser can access inventory reports but not sales reports."""
    app, client, branch_id, admin_id, manager_id, cashier_id, purchaser_id, table_id = rbac_app

    client.post('/auth/logout', follow_redirects=True)
    client.post('/auth/login', data={'email': 'pete@pos.com', 'password': 'test1234'}, follow_redirects=True)

    # 1. Inventory reports api -> success
    res_inv = client.get('/reports/api/inventory')
    assert res_inv.status_code == 200

    # 2. Sales reports api -> forbidden
    res_sales = client.get('/reports/api/daily')
    assert res_sales.status_code == 403
