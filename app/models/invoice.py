import datetime
from extensions import db
from sqlalchemy import CheckConstraint, Index, UniqueConstraint

# DOMAIN 4 — Finance (Invoicing)


class Invoice(db.Model):
    __tablename__ = 'invoices'
    invoice_id = db.Column(db.Integer, db.Identity(), primary_key=True)
    invoice_number = db.Column(db.String(30), nullable=False, unique=True)
    order_id = db.Column(db.Integer, db.ForeignKey('orders.order_id', name='fk_invoice_order'))
    branch_id = db.Column(db.Integer, db.ForeignKey('branches.branch_id', name='fk_invoice_branch'))
    customer_id = db.Column(db.Integer, db.ForeignKey('customers.customer_id', name='fk_invoice_customer'), nullable=True)
    employee_id = db.Column(db.Integer, db.ForeignKey('employees.employee_id', name='fk_invoice_employee'))
    subtotal_cents = db.Column(db.Integer, nullable=False, default=0)
    discount_cents = db.Column(db.Integer, nullable=False, default=0)
    tax_cents = db.Column(db.Integer, nullable=False, default=0)
    total_cents = db.Column(db.Integer, nullable=False, default=0)
    paid_cents = db.Column(db.Integer, nullable=False, default=0)
    payment_method = db.Column(db.String(20), nullable=True)
    status = db.Column(
        db.String(15),
        CheckConstraint("status IN ('issued','paid','void','refunded')", name='chk_invoice_status'),
        default='paid'
    )
    notes = db.Column(db.String(500), nullable=True)
    issued_at = db.Column(db.DateTime, default=datetime.datetime.utcnow)
    created_at = db.Column(db.DateTime, default=datetime.datetime.utcnow)

    # Relationships
    order = db.relationship('Order', backref=db.backref('invoice', uselist=False))
    branch = db.relationship('Branch', backref='invoices')
    customer = db.relationship('Customer', backref='invoices')
    cashier = db.relationship('Employee', foreign_keys=[employee_id])
    details = db.relationship('InvoiceDetail', backref='invoice', cascade='all, delete-orphan',
                              order_by='InvoiceDetail.invoice_detail_id')

    __table_args__ = (
        Index('ix_invoices_branch_issued', 'branch_id', 'issued_at'),
        Index('ix_invoices_order_id', 'order_id'),
        Index('ix_invoices_status', 'status'),
    )

    def to_dict(self):
        return {
            'invoice_id': self.invoice_id,
            'invoice_number': self.invoice_number,
            'order_id': self.order_id,
            'branch_id': self.branch_id,
            'customer_id': self.customer_id,
            'employee_id': self.employee_id,
            'subtotal_cents': self.subtotal_cents,
            'discount_cents': self.discount_cents,
            'tax_cents': self.tax_cents,
            'total_cents': self.total_cents,
            'paid_cents': self.paid_cents,
            'payment_method': self.payment_method,
            'status': self.status,
            'notes': self.notes,
            'issued_at': self.issued_at.isoformat() if self.issued_at else None,
            'created_at': self.created_at.isoformat() if self.created_at else None,
        }

    def __repr__(self):
        return f'<Invoice {self.invoice_number}>'


class InvoiceDetail(db.Model):
    __tablename__ = 'invoice_details'
    invoice_detail_id = db.Column(db.Integer, db.Identity(), primary_key=True)
    invoice_id = db.Column(db.Integer, db.ForeignKey('invoices.invoice_id', name='fk_invdetail_invoice', ondelete='CASCADE'))
    order_item_id = db.Column(db.Integer, db.ForeignKey('order_items.order_item_id', name='fk_invdetail_oi'), nullable=True)
    item_name = db.Column(db.String(150), nullable=False)
    quantity = db.Column(db.Integer, nullable=False, default=1)
    unit_price_cents = db.Column(db.Integer, nullable=False, default=0)
    discount_cents = db.Column(db.Integer, nullable=False, default=0)
    tax_cents = db.Column(db.Integer, nullable=False, default=0)
    line_total_cents = db.Column(db.Integer, nullable=False, default=0)
    notes = db.Column(db.String(255), nullable=True)

    # Relationships
    order_item = db.relationship('OrderItem', foreign_keys=[order_item_id])

    __table_args__ = (
        Index('ix_invoice_details_invoice_id', 'invoice_id'),
    )

    def to_dict(self):
        return {
            'invoice_detail_id': self.invoice_detail_id,
            'invoice_id': self.invoice_id,
            'order_item_id': self.order_item_id,
            'item_name': self.item_name,
            'quantity': self.quantity,
            'unit_price_cents': self.unit_price_cents,
            'discount_cents': self.discount_cents,
            'tax_cents': self.tax_cents,
            'line_total_cents': self.line_total_cents,
            'notes': self.notes,
        }

    def __repr__(self):
        return f'<InvoiceDetail {self.invoice_detail_id} — {self.item_name}>'
