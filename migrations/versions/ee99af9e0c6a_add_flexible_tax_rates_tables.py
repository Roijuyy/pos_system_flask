"""add flexible tax rates tables

Revision ID: ee99af9e0c6a
Revises: a7471985d43e
Create Date: 2026-07-10 22:41:54.081523

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'ee99af9e0c6a'
down_revision = 'a7471985d43e'
branch_labels = None
depends_on = None


def upgrade():
    # Create tax_rates table
    op.create_table('tax_rates',
    sa.Column('tax_rate_id', sa.Integer(), sa.Identity(always=False), nullable=False),
    sa.Column('name', sa.String(length=50), nullable=False),
    sa.Column('rate_pct', sa.Numeric(precision=5, scale=2), nullable=False),
    sa.Column('is_active', sa.SmallInteger(), nullable=True),
    sa.PrimaryKeyConstraint('tax_rate_id')
    )
    with op.batch_alter_table('branches', schema=None) as batch_op:
        batch_op.add_column(sa.Column('tax_mode', sa.String(length=15), nullable=True))
        batch_op.add_column(sa.Column('default_tax_rate_id', sa.Integer(), nullable=True))
        batch_op.create_foreign_key('fk_branch_default_tax', 'tax_rates', ['default_tax_rate_id'], ['tax_rate_id'])

    with op.batch_alter_table('menu_items', schema=None) as batch_op:
        batch_op.add_column(sa.Column('tax_rate_id', sa.Integer(), nullable=True))
        batch_op.create_foreign_key('fk_menuitem_tax', 'tax_rates', ['tax_rate_id'], ['tax_rate_id'])


def downgrade():
    with op.batch_alter_table('menu_items', schema=None) as batch_op:
        batch_op.drop_constraint('fk_menuitem_tax', type_='foreignkey')
        batch_op.drop_column('tax_rate_id')

    with op.batch_alter_table('branches', schema=None) as batch_op:
        batch_op.drop_constraint('fk_branch_default_tax', type_='foreignkey')
        batch_op.drop_column('default_tax_rate_id')
        batch_op.drop_column('tax_mode')

    op.drop_table('tax_rates')
