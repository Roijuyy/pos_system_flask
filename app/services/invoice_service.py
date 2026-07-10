"""Invoice Service — generates, retrieves, lists, and voids invoices.

An invoice is created automatically when an order is fully paid.
It snapshots order totals and line-item details at billing time.
"""
from datetime import datetime, timedelta
from extensions import db
from app.models import Invoice, InvoiceDetail, Order, OrderItem, AuditLog


def _generate_invoice_number(branch_id: int) -> str:
    """Generates a unique, human-readable invoice number.

    Format: INV-BB-YYYYMMDD-NNNN  (BB is branch_id, NNNN is a daily sequential counter per branch)
    """
    today = datetime.utcnow().date()
    today_start = datetime.combine(today, datetime.min.time())
    today_end = datetime.combine(today, datetime.max.time())

    count = Invoice.query.filter(
        Invoice.branch_id == branch_id,
        Invoice.issued_at >= today_start,
        Invoice.issued_at <= today_end,
    ).count()

    seq = count + 1
    return f"INV-{branch_id:02d}-{today.strftime('%Y%m%d')}-{seq:04d}"


def generate_invoice(order_id: int, employee_id: int) -> Invoice:
    """Creates an Invoice + InvoiceDetail rows from a paid order.

    Idempotent — if an invoice already exists for this order, returns it.
    """
    # Idempotency check
    existing = Invoice.query.filter_by(order_id=order_id).first()
    if existing:
        return existing

    order = db.session.get(Order, order_id)
    if not order:
        raise ValueError("Order not found")

    # Fetch branch settings
    from app.models import Branch
    branch = db.session.get(Branch, order.branch_id)
    tax_mode = branch.tax_mode if (branch and branch.tax_mode) else 'inclusive'

    # Calculate totals from order items
    subtotal_cents = 0
    tax_cents = 0
    details = []

    for item in order.items:
        if item.status == 'cancelled':
            continue

        line_subtotal = item.unit_price_cents * item.quantity
        line_discount = item.discount_cents or 0
        taxable_amount = line_subtotal - line_discount

        # Determine tax percentage
        rate_pct = 0.0
        if item.menu_item:
            if item.menu_item.tax_rate:
                rate_pct = float(item.menu_item.tax_rate.rate_pct)
            elif item.menu_item.tax_pct:
                rate_pct = float(item.menu_item.tax_pct)
            elif branch and branch.default_tax_rate:
                rate_pct = float(branch.default_tax_rate.rate_pct)

        # Calculate tax amount
        line_tax = 0
        if rate_pct > 0:
            if tax_mode == 'inclusive':
                # Tax is inside the price
                line_tax = int(round(taxable_amount - (taxable_amount / (1 + (rate_pct / 100.0)))))
            else:
                # Tax is added on top
                line_tax = int(round(taxable_amount * (rate_pct / 100.0)))

        # If tax mode is exclusive, we add tax to line total. If inclusive, tax is already part of it.
        line_total = taxable_amount + (line_tax if tax_mode == 'exclusive' else 0)

        # Build modifier notes string
        modifier_notes = ''
        if hasattr(item, 'applied_modifiers') and item.applied_modifiers:
            mod_names = [m.modifier_name for m in item.applied_modifiers]
            modifier_notes = ', '.join(mod_names)

        item_notes_parts = []
        if item.notes:
            item_notes_parts.append(item.notes)
        if modifier_notes:
            item_notes_parts.append(f"Mods: {modifier_notes}")

        detail = InvoiceDetail(
            order_item_id=item.order_item_id,
            item_name=item.menu_item.name if item.menu_item else 'Unknown Item',
            quantity=item.quantity,
            unit_price_cents=item.unit_price_cents,
            discount_cents=line_discount,
            tax_cents=line_tax,
            line_total_cents=line_total,
            notes='; '.join(item_notes_parts) if item_notes_parts else None,
        )
        details.append(detail)
        subtotal_cents += taxable_amount
        tax_cents += line_tax

    # Order-level discounts (manual + promo)
    order_discount = order.discount_cents or 0
    promo_discount = 0
    if order.promo_code_id:
        from app.models.promotion import PromoCode
        promo = db.session.get(PromoCode, order.promo_code_id)
        if promo:
            if promo.discount_type == 'percent':
                promo_discount = int(round(subtotal_cents * (float(promo.discount_value) / 100.0)))
            elif promo.discount_type == 'fixed':
                promo_discount = int(round(float(promo.discount_value) * 100))
            if promo_discount > subtotal_cents:
                promo_discount = subtotal_cents

    total_discount = order_discount + promo_discount
    
    # Calculate final total_cents
    if tax_mode == 'exclusive':
        total_cents = max(0, subtotal_cents - total_discount + tax_cents)
    else:
        total_cents = max(0, subtotal_cents - total_discount)

    paid_cents = sum(p.amount_cents for p in order.payments if not p.is_voided)

    # Determine primary payment method
    payment_method = None
    if order.payments:
        valid_payments = [p for p in order.payments if not p.is_voided]
        if valid_payments:
            valid_payments.sort(key=lambda p: p.amount_cents, reverse=True)
            payment_method = valid_payments[0].method

    try:
        invoice_number = _generate_invoice_number(order.branch_id)
        invoice = Invoice(
            invoice_number=invoice_number,
            order_id=order_id,
            branch_id=order.branch_id,
            customer_id=order.customer_id,
            employee_id=employee_id,
            subtotal_cents=subtotal_cents,
            discount_cents=total_discount,
            tax_cents=tax_cents,
            total_cents=total_cents,
            paid_cents=paid_cents,
            payment_method=payment_method,
            status='paid' if paid_cents >= total_cents else 'issued',
            issued_at=datetime.utcnow(),
        )
        db.session.add(invoice)
        db.session.flush()

        for detail in details:
            detail.invoice_id = invoice.invoice_id
            db.session.add(detail)

        audit = AuditLog(
            table_name='invoices',
            record_id=invoice.invoice_id,
            action='INSERT',
            changed_by=employee_id,
            new_values=f"invoice_number={invoice_number}, order_id={order_id}",
        )
        db.session.add(audit)

        # Don't commit here — let the caller (process_payment) commit the full transaction
        db.session.flush()
        return invoice
    except Exception:
        db.session.rollback()
        raise


def get_invoice(invoice_id: int) -> dict:
    """Fetches an invoice with its details."""
    invoice = db.session.get(Invoice, invoice_id)
    if not invoice:
        raise ValueError("Invoice not found")

    data = invoice.to_dict()
    data['details'] = [d.to_dict() for d in invoice.details]
    data['cashier_name'] = invoice.cashier.full_name if invoice.cashier else None
    data['customer_name'] = invoice.customer.name if invoice.customer else None
    data['branch_name'] = invoice.branch.name if invoice.branch else None

    return data


def list_invoices(branch_id: int, page: int = 1, per_page: int = 20,
                  status: str = None, date_from: str = None,
                  date_to: str = None, search: str = None) -> dict:
    """Paginated invoice listing with filters."""
    query = Invoice.query.filter_by(branch_id=branch_id)

    if status:
        query = query.filter(Invoice.status == status)

    if date_from:
        try:
            d = datetime.strptime(date_from, '%Y-%m-%d')
            query = query.filter(Invoice.issued_at >= d)
        except ValueError:
            pass

    if date_to:
        try:
            d = datetime.strptime(date_to, '%Y-%m-%d')
            d_end = d + timedelta(days=1)
            query = query.filter(Invoice.issued_at < d_end)
        except ValueError:
            pass

    if search:
        search_term = f"%{search}%"
        from app.models import Customer
        query = query.filter(
            db.or_(
                Invoice.invoice_number.ilike(search_term),
                Invoice.customer.has(Customer.name.ilike(search_term)),
            )
        )

    query = query.order_by(Invoice.issued_at.desc())
    pagination = query.paginate(page=page, per_page=per_page, error_out=False)

    invoices = []
    for inv in pagination.items:
        d = inv.to_dict()
        d['customer_name'] = inv.customer.name if inv.customer else None
        d['cashier_name'] = inv.cashier.full_name if inv.cashier else None
        d['detail_count'] = len(inv.details)
        invoices.append(d)

    return {
        'invoices': invoices,
        'total': pagination.total,
        'page': pagination.page,
        'pages': pagination.pages,
        'per_page': per_page,
    }


def void_invoice(invoice_id: int, employee_id: int) -> Invoice:
    """Marks an invoice as void with audit trail."""
    invoice = db.session.get(Invoice, invoice_id)
    if not invoice:
        raise ValueError("Invoice not found")
    if invoice.status == 'void':
        raise ValueError("Invoice is already voided")

    try:
        old_status = invoice.status
        invoice.status = 'void'

        audit = AuditLog(
            table_name='invoices',
            record_id=invoice.invoice_id,
            action='UPDATE',
            changed_by=employee_id,
            old_values=f"status={old_status}",
            new_values="status=void",
        )
        db.session.add(audit)
        db.session.commit()
        return invoice
    except Exception:
        db.session.rollback()
        raise
