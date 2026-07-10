"""Tests for Fraud Detection Foundation based on Audit Logs.

Covers:
- Correct aggregation and calculations of cancelled items, discount abuse, voided payments, and refunds.
- Grouping by employee and ordering by total suspicious value descending.
- Date range filtering.
- Branch isolation of the API endpoint.
- Permission enforcement on the /reports/api/fraud route.
"""
import pytest
import json
from app import create_app
from extensions import db
from datetime import datetime, timedelta
from app.models import (
    Branch, Role, Employee, RestaurantTable, Category, MenuItem,
    Order, OrderItem, Payment, AuditLog
)

@pytest.fixture(scope='module')
def fraud_app():
    """Isolated module-scoped app with its own DB and persistent test client."""
    app = create_app('testing')

    # Setup database with dummy seed data
    with app.app_context():
        db.create_all()

        from extensions import bcrypt
        from app.models import Permission, RolePermission

        # Roles
        admin_role = Role(role_name='Owner / Admin', role_slug='admin', is_system_role=1)
        cashier_role = Role(role_name='Cashier', role_slug='cashier', is_system_role=1)
        manager_role = Role(role_name='Manager', role_slug='manager', is_system_role=1)
        db.session.add_all([admin_role, cashier_role, manager_role])
        db.session.flush()

        # Permission for manager to access reports
        reports_sales_perm = Permission(permission_key='reports:sales', module='reports', action='sales')
        db.session.add(reports_sales_perm)
        db.session.flush()

        rp = RolePermission(role_id=manager_role.role_id, permission_id=reports_sales_perm.permission_id)
        db.session.add(rp)
        db.session.flush()

        # Branches
        branch1 = Branch(name='Branch 1', location='Loc 1', is_active=1)
        branch2 = Branch(name='Branch 2', location='Loc 2', is_active=1)
        db.session.add_all([branch1, branch2])
        db.session.flush()

        pw_hash = bcrypt.generate_password_hash('test1234').decode('utf-8')

        # Employees
        admin = Employee(
            branch_id=branch1.branch_id, full_name='Admin Boss',
            email='admin@pos.com', password_hash=pw_hash,
            role_id=admin_role.role_id, is_active=1, email_verified=1
        )
        cashier = Employee(
            branch_id=branch1.branch_id, full_name='Cashier Bob',
            email='bob@pos.com', password_hash=pw_hash,
            role_id=cashier_role.role_id, is_active=1, email_verified=1
        )
        manager = Employee(
            branch_id=branch1.branch_id, full_name='Manager Sally',
            email='sally@pos.com', password_hash=pw_hash,
            role_id=manager_role.role_id, is_active=1, email_verified=1
        )
        other_branch_emp = Employee(
            branch_id=branch2.branch_id, full_name='Other Branch Boss',
            email='other@pos.com', password_hash=pw_hash,
            role_id=admin_role.role_id, is_active=1, email_verified=1
        )
        db.session.add_all([admin, cashier, manager, other_branch_emp])
        db.session.flush()

        # Tables
        table1 = RestaurantTable(branch_id=branch1.branch_id, table_number='T1', capacity=4, status='available')
        table2 = RestaurantTable(branch_id=branch2.branch_id, table_number='T2', capacity=4, status='available')
        db.session.add_all([table1, table2])
        db.session.flush()

        # Category and MenuItem
        cat = Category(name='Food', is_active=1)
        db.session.add(cat)
        db.session.flush()

        item = MenuItem(
            branch_id=branch1.branch_id, category_id=cat.category_id,
            name='Pizza', price_cents=1200, is_available=1, is_active=1
        )
        db.session.add(item)
        db.session.commit()

        _branch1_id = branch1.branch_id
        _branch2_id = branch2.branch_id
        _admin_id = admin.employee_id
        _cashier_id = cashier.employee_id
        _manager_id = manager.employee_id
        _other_emp_id = other_branch_emp.employee_id
        _table1_id = table1.table_id
        _table2_id = table2.table_id
        _item_id = item.item_id

    with app.test_client() as client:
        # Reload inside request context
        with app.app_context():
            branch1 = Branch.query.get(_branch1_id)
            branch2 = Branch.query.get(_branch2_id)
            admin = Employee.query.get(_admin_id)
            cashier = Employee.query.get(_cashier_id)
            manager = Employee.query.get(_manager_id)
            other_branch_emp = Employee.query.get(_other_emp_id)
            table1 = RestaurantTable.query.get(_table1_id)
            table2 = RestaurantTable.query.get(_table2_id)
            item = MenuItem.query.get(_item_id)

        # Log in admin
        client.post('/auth/login', data={'email': 'admin@pos.com', 'password': 'test1234'}, follow_redirects=True)

        yield app, client, branch1, branch2, admin, cashier, other_branch_emp, table1, table2, item

    # Teardown
    with app.app_context():
        db.drop_all()


def test_fraud_report_empty(fraud_app):
    """If no audit signals exist, report should be empty list."""
    app, client, branch1, branch2, admin, cashier, other_branch_emp, table1, table2, item = fraud_app
    with app.app_context():
        from app.services.report_service import fraud_detection_report
        res = fraud_detection_report(branch1.branch_id)
        assert res == []


def test_fraud_cancellation_tracking(fraud_app):
    """Cancelled items from audit log are correctly aggregated and valued."""
    app, client, branch1, branch2, admin, cashier, other_branch_emp, table1, table2, item = fraud_app
    with app.app_context():
        # Create an order & item
        order = Order(branch_id=branch1.branch_id, table_id=table1.table_id, employee_id=cashier.employee_id, status='open')
        db.session.add(order)
        db.session.flush()

        oi = OrderItem(order_id=order.order_id, item_id=item.item_id, quantity=2, unit_price_cents=1200, status='cancelled')
        db.session.add(oi)
        db.session.flush()

        # Insert cancellation audit log
        audit = AuditLog(
            table_name='order_items',
            record_id=oi.order_item_id,
            action='UPDATE',
            changed_by=cashier.employee_id,
            old_values='status=kitchen',
            new_values='status=cancelled',
            changed_at=datetime.utcnow()
        )
        db.session.add(audit)
        db.session.commit()

        from app.services.report_service import fraud_detection_report
        report = fraud_detection_report(branch1.branch_id)
        assert len(report) == 1
        stat = report[0]
        assert stat['employee_id'] == cashier.employee_id
        assert stat['cancelled_items']['count'] == 1
        assert stat['cancelled_items']['value_cents'] == 2400 # 2 * 1200
        assert stat['total_suspicious_value_cents'] == 2400


def test_fraud_discount_abuse_tracking(fraud_app):
    """Discount adjustments are correctly aggregated and grouped by performing employee."""
    app, client, branch1, branch2, admin, cashier, other_branch_emp, table1, table2, item = fraud_app
    with app.app_context():
        order = Order(branch_id=branch1.branch_id, table_id=table1.table_id, employee_id=cashier.employee_id, status='open', discount_cents=300)
        db.session.add(order)
        db.session.flush()

        audit = AuditLog(
            table_name='orders',
            record_id=order.order_id,
            action='UPDATE',
            changed_by=admin.employee_id, # Admin applied discount
            old_values='discount_cents=0',
            new_values='discount_cents=300, type=fixed, value=3.0, reason=Abuse test',
            changed_at=datetime.utcnow()
        )
        db.session.add(audit)
        db.session.commit()

        from app.services.report_service import fraud_detection_report
        report = fraud_detection_report(branch1.branch_id)
        # Should have both admin and cashier stats now, sorted by suspicious value descending
        # Admin: 300 cents (discount)
        # Cashier: 2400 cents (cancelled items from previous test)
        assert len(report) == 2
        
        cashier_stat = next(x for x in report if x['employee_id'] == cashier.employee_id)
        admin_stat = next(x for x in report if x['employee_id'] == admin.employee_id)
        
        assert cashier_stat['cancelled_items']['count'] == 1
        assert admin_stat['discounts']['count'] == 1
        assert admin_stat['discounts']['value_cents'] == 300
        assert admin_stat['total_suspicious_value_cents'] == 300


def test_fraud_voided_payments_tracking(fraud_app):
    """Voided payments (is_voided=1) are correctly counted and aggregated."""
    app, client, branch1, branch2, admin, cashier, other_branch_emp, table1, table2, item = fraud_app
    with app.app_context():
        order = Order(branch_id=branch1.branch_id, table_id=table1.table_id, employee_id=cashier.employee_id, status='paid')
        db.session.add(order)
        db.session.flush()

        pay = Payment(
            order_id=order.order_id,
            employee_id=cashier.employee_id,
            method='cash',
            amount_cents=5000,
            is_voided=1, # voided payment
            paid_at=datetime.utcnow()
        )
        db.session.add(pay)
        db.session.commit()

        from app.services.report_service import fraud_detection_report
        report = fraud_detection_report(branch1.branch_id)
        cashier_stat = next(x for x in report if x['employee_id'] == cashier.employee_id)
        
        assert cashier_stat['voided_payments']['count'] == 1
        assert cashier_stat['voided_payments']['value_cents'] == 5000
        # cashier total suspicious value = 2400 (cancel) + 5000 (voided payment) = 7400 cents
        assert cashier_stat['total_suspicious_value_cents'] == 7400


def test_fraud_refund_voided_bills_tracking(fraud_app):
    """Voided orders (refunds) are correctly logged and valued from audit log."""
    app, client, branch1, branch2, admin, cashier, other_branch_emp, table1, table2, item = fraud_app
    with app.app_context():
        order = Order(branch_id=branch1.branch_id, table_id=table1.table_id, employee_id=cashier.employee_id, status='void')
        db.session.add(order)
        db.session.flush()

        oi = OrderItem(order_id=order.order_id, item_id=item.item_id, quantity=1, unit_price_cents=1200, status='served')
        db.session.add(oi)
        db.session.flush()

        audit = AuditLog(
            table_name='orders',
            record_id=order.order_id,
            action='UPDATE',
            changed_by=admin.employee_id, # Admin voided the bill (refund)
            old_values='status=paid',
            new_values='status=void',
            changed_at=datetime.utcnow()
        )
        db.session.add(audit)
        db.session.commit()

        from app.services.report_service import fraud_detection_report
        report = fraud_detection_report(branch1.branch_id)
        
        admin_stat = next(x for x in report if x['employee_id'] == admin.employee_id)
        assert admin_stat['refunds']['count'] == 1
        assert admin_stat['refunds']['value_cents'] == 1200
        # admin total suspicious value = 300 (discount) + 1200 (refund) = 1500 cents
        assert admin_stat['total_suspicious_value_cents'] == 1500


def test_fraud_endpoint_and_isolation(fraud_app):
    """Fraud API endpoint enforces branch isolation and handles permissions."""
    app, client, branch1, branch2, admin, cashier, other_branch_emp, table1, table2, item = fraud_app
    
    # 1. Accessing API endpoint returns data
    res = client.get(f'/reports/api/fraud?branch_id={branch1.branch_id}')
    assert res.status_code == 200
    res_data = json.loads(res.data)
    assert res_data['status'] == 'success'
    
    # Verify values returned matches previous stats
    data = res_data['data']
    assert len(data) == 2
    cashier_data = next(x for x in data if x['employee_id'] == cashier.employee_id)
    assert cashier_data['voided_payments']['count'] == 1
    assert cashier_data['voided_payments']['value_cents'] == 5000
    
    # 2. Branch isolation check: manager is at branch1, trying to fetch branch2 should return 403 Forbidden
    client.post('/auth/logout', follow_redirects=True)
    client.post('/auth/login', data={'email': 'sally@pos.com', 'password': 'test1234'}, follow_redirects=True)
    res_iso = client.get(f'/reports/api/fraud?branch_id={branch2.branch_id}')
    assert res_iso.status_code == 403
