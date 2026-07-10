import pytest
from app.models import Branch, Employee, MenuItem, Order, OrderItem, TaxRate, Category
from extensions import db
from app.services import order_service, invoice_service

@pytest.fixture
def tax_setup(app_context):
    app, client = app_context
    with app.app_context():
        # Setup branches
        branch_inc = Branch(name="VAT 7% Branch", location="Bangkok", tax_mode="inclusive", is_active=1)
        branch_exc = Branch(name="US Tax 10% Branch", location="New York", tax_mode="exclusive", is_active=1)
        db.session.add_all([branch_inc, branch_exc])
        db.session.commit()

        # Setup tax rates
        vat_7 = TaxRate(name="VAT 7%", rate_pct=7.00)
        sales_10 = TaxRate(name="Sales Tax 10%", rate_pct=10.00)
        db.session.add_all([vat_7, sales_10])
        db.session.commit()

        # Link default tax rates to branches
        branch_inc.default_tax_rate_id = vat_7.tax_rate_id
        branch_exc.default_tax_rate_id = sales_10.tax_rate_id
        db.session.commit()

        # Add item categories
        cat = Category(name="Food", is_active=1)
        db.session.add(cat)
        db.session.commit()

        # Setup menu items
        item_no_tax = MenuItem(name="Standard Soda", price_cents=1000, category_id=cat.category_id, branch_id=branch_inc.branch_id) # Inherits 7% VAT or 10% Sales
        item_specific_tax = MenuItem(name="Alcohol Duty 15%", price_cents=2000, category_id=cat.category_id, branch_id=branch_inc.branch_id)
        db.session.add_all([item_no_tax, item_specific_tax])
        db.session.commit()

        # Override item_specific_tax rate
        duty_15 = TaxRate(name="Duty 15%", rate_pct=15.00)
        db.session.add(duty_15)
        db.session.commit()
        item_specific_tax.tax_rate_id = duty_15.tax_rate_id
        db.session.commit()

        yield {
            'branch_inc': branch_inc,
            'branch_exc': branch_exc,
            'vat_7': vat_7,
            'sales_10': sales_10,
            'duty_15': duty_15,
            'item_no_tax': item_no_tax,
            'item_specific_tax': item_specific_tax
        }


def test_inclusive_tax_vat_calculation(app_context, tax_setup):
    app, client = app_context
    with app.app_context():
        b_id = tax_setup['branch_inc'].branch_id

        # 1. Create order
        order = Order(branch_id=b_id, employee_id=1, status='open')
        db.session.add(order)
        db.session.commit()

        # 2. Add an item ($10.00 base, VAT 7% included in price)
        item = OrderItem(
            order_id=order.order_id,
            item_id=tax_setup['item_no_tax'].item_id,
            quantity=1,
            unit_price_cents=1000,
            status='served'
        )
        db.session.add(item)
        db.session.commit()

        # 3. Check summary
        summary = order_service.get_order_summary(order.order_id)
        assert summary['subtotal_cents'] == 1000
        # Tax should be: 1000 - (1000 / 1.07) = 65 cents
        assert summary['tax_cents'] == 65
        assert summary['tax_mode'] == 'inclusive'
        # Total should remain $10.00 (since tax is inclusive)
        assert summary['total_cents'] == 1000


def test_exclusive_tax_sales_calculation(app_context, tax_setup):
    app, client = app_context
    with app.app_context():
        # Setup order for branch with exclusive 10% Sales Tax
        b_id = tax_setup['branch_exc'].branch_id

        order = Order(branch_id=b_id, employee_id=1, status='open')
        db.session.add(order)
        db.session.commit()

        # Add item ($10.00 base, Sales Tax 10% added on top)
        item = OrderItem(
            order_id=order.order_id,
            item_id=tax_setup['item_no_tax'].item_id,
            quantity=1,
            unit_price_cents=1000,
            status='served'
        )
        db.session.add(item)
        db.session.commit()

        # Check summary
        summary = order_service.get_order_summary(order.order_id)
        assert summary['subtotal_cents'] == 1000
        # Tax should be: 1000 * 0.10 = 100 cents
        assert summary['tax_cents'] == 100
        assert summary['tax_mode'] == 'exclusive'
        # Total should be: subtotal + tax = 1100 cents ($11.00)
        assert summary['total_cents'] == 1100


def test_item_specific_tax_override(app_context, tax_setup):
    app, client = app_context
    with app.app_context():
        b_id = tax_setup['branch_exc'].branch_id # 10% exclusive default

        order = Order(branch_id=b_id, employee_id=1, status='open')
        db.session.add(order)
        db.session.commit()

        # Add specific item which has 15% override
        item = OrderItem(
            order_id=order.order_id,
            item_id=tax_setup['item_specific_tax'].item_id,
            quantity=1,
            unit_price_cents=2000,
            status='served'
        )
        db.session.add(item)
        db.session.commit()

        # Check summary
        summary = order_service.get_order_summary(order.order_id)
        assert summary['subtotal_cents'] == 2000
        # Tax should be: 2000 * 0.15 = 300 cents (15% rate) instead of 200 cents (10% rate)
        assert summary['tax_cents'] == 300
        assert summary['total_cents'] == 2300


def test_generate_invoice_with_branch_taxes(app_context, tax_setup):
    app, client = app_context
    with app.app_context():
        b_id = tax_setup['branch_exc'].branch_id # 10% exclusive default

        order = Order(branch_id=b_id, employee_id=1, status='open')
        db.session.add(order)
        db.session.commit()

        item = OrderItem(
            order_id=order.order_id,
            item_id=tax_setup['item_no_tax'].item_id,
            quantity=1,
            unit_price_cents=1000,
            status='served'
        )
        db.session.add(item)
        db.session.commit()

        # Generate invoice
        invoice = invoice_service.generate_invoice(order.order_id, employee_id=1)
        assert invoice.tax_cents == 100
        assert invoice.total_cents == 1100
        
        # Verify invoice detail line total is exclusive-inclusive
        detail = invoice.details[0]
        assert detail.tax_cents == 100
        assert detail.line_total_cents == 1100
