"""add invoices and invoice_details tables

Revision ID: a7471985d43e
Revises: d2df85996f79
Create Date: 2026-07-10 22:12:59.583926

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'a7471985d43e'
down_revision = 'd2df85996f79'
branch_labels = None
depends_on = None


def upgrade():
    # Create invoices table
    op.create_table('invoices',
    sa.Column('invoice_id', sa.Integer(), sa.Identity(always=False), nullable=False),
    sa.Column('invoice_number', sa.String(length=30), nullable=False),
    sa.Column('order_id', sa.Integer(), nullable=True),
    sa.Column('branch_id', sa.Integer(), nullable=True),
    sa.Column('customer_id', sa.Integer(), nullable=True),
    sa.Column('employee_id', sa.Integer(), nullable=True),
    sa.Column('subtotal_cents', sa.Integer(), nullable=False),
    sa.Column('discount_cents', sa.Integer(), nullable=False),
    sa.Column('tax_cents', sa.Integer(), nullable=False),
    sa.Column('total_cents', sa.Integer(), nullable=False),
    sa.Column('paid_cents', sa.Integer(), nullable=False),
    sa.Column('payment_method', sa.String(length=20), nullable=True),
    sa.Column('status', sa.String(length=15), nullable=True),
    sa.Column('notes', sa.String(length=500), nullable=True),
    sa.Column('issued_at', sa.DateTime(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['branch_id'], ['branches.branch_id'], name='fk_invoice_branch'),
    sa.ForeignKeyConstraint(['customer_id'], ['customers.customer_id'], name='fk_invoice_customer'),
    sa.ForeignKeyConstraint(['employee_id'], ['employees.employee_id'], name='fk_invoice_employee'),
    sa.ForeignKeyConstraint(['order_id'], ['orders.order_id'], name='fk_invoice_order'),
    sa.PrimaryKeyConstraint('invoice_id'),
    sa.UniqueConstraint('invoice_number')
    )
    with op.batch_alter_table('invoices', schema=None) as batch_op:
        batch_op.create_index('ix_invoices_branch_issued', ['branch_id', 'issued_at'], unique=False)
        batch_op.create_index('ix_invoices_order_id', ['order_id'], unique=False)
        batch_op.create_index('ix_invoices_status', ['status'], unique=False)

    # Create invoice_details table
    op.create_table('invoice_details',
    sa.Column('invoice_detail_id', sa.Integer(), sa.Identity(always=False), nullable=False),
    sa.Column('invoice_id', sa.Integer(), nullable=True),
    sa.Column('order_item_id', sa.Integer(), nullable=True),
    sa.Column('item_name', sa.String(length=150), nullable=False),
    sa.Column('quantity', sa.Integer(), nullable=False),
    sa.Column('unit_price_cents', sa.Integer(), nullable=False),
    sa.Column('discount_cents', sa.Integer(), nullable=False),
    sa.Column('tax_cents', sa.Integer(), nullable=False),
    sa.Column('line_total_cents', sa.Integer(), nullable=False),
    sa.Column('notes', sa.String(length=255), nullable=True),
    sa.ForeignKeyConstraint(['invoice_id'], ['invoices.invoice_id'], name='fk_invdetail_invoice', ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['order_item_id'], ['order_items.order_item_id'], name='fk_invdetail_oi'),
    sa.PrimaryKeyConstraint('invoice_detail_id')
    )
    with op.batch_alter_table('invoice_details', schema=None) as batch_op:
        batch_op.create_index('ix_invoice_details_invoice_id', ['invoice_id'], unique=False)


def downgrade():
    with op.batch_alter_table('invoice_details', schema=None) as batch_op:
        batch_op.drop_index('ix_invoice_details_invoice_id')

    op.drop_table('invoice_details')

    with op.batch_alter_table('invoices', schema=None) as batch_op:
        batch_op.drop_index('ix_invoices_status')
        batch_op.drop_index('ix_invoices_order_id')
        batch_op.drop_index('ix_invoices_branch_issued')

    op.drop_table('invoices')
