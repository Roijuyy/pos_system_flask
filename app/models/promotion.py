import datetime
from extensions import db
from sqlalchemy import CheckConstraint, Index

class PromoCode(db.Model):
    __tablename__ = 'promo_codes'
    id = db.Column(db.Integer, db.Identity(), primary_key=True)
    code = db.Column(db.String(50), unique=True, nullable=False)
    description = db.Column(db.String(255), nullable=True)
    discount_type = db.Column(db.String(10), CheckConstraint("discount_type IN ('percent','fixed')", name='chk_promo_discount_type'), nullable=False)
    discount_value = db.Column(db.Numeric(10, 2), nullable=False)
    min_order_cents = db.Column(db.Integer, nullable=True)
    starts_at = db.Column(db.DateTime, nullable=True)
    ends_at = db.Column(db.DateTime, nullable=True)
    max_total_uses = db.Column(db.Integer, nullable=True)
    max_uses_per_customer = db.Column(db.Integer, nullable=True)
    total_uses = db.Column(db.Integer, default=0, nullable=False)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    branch_id = db.Column(db.Integer, db.ForeignKey('branches.branch_id', name='fk_promo_branch'), nullable=True)
    created_by = db.Column(db.Integer, db.ForeignKey('employees.employee_id', name='fk_promo_creator'), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow)
    last_used_at = db.Column(db.DateTime, nullable=True)

    creator = db.relationship('Employee', foreign_keys=[created_by])
    branch = db.relationship('Branch', foreign_keys=[branch_id])

    def __repr__(self):
        return f'<PromoCode {self.code}>'

class ScheduledPromotion(db.Model):
    __tablename__ = 'scheduled_promotions'
    id = db.Column(db.Integer, db.Identity(), primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    description = db.Column(db.String(255), nullable=True)
    discount_type = db.Column(db.String(10), CheckConstraint("discount_type IN ('percent','fixed')", name='chk_sched_discount_type'), nullable=False)
    discount_value = db.Column(db.Numeric(10, 2), nullable=False)
    applies_to_type = db.Column(db.String(15), CheckConstraint("applies_to_type IN ('item','category','order')", name='chk_sched_applies_to'), nullable=False)
    item_id = db.Column(db.Integer, db.ForeignKey('menu_items.item_id', name='fk_sched_item'), nullable=True)
    category_id = db.Column(db.Integer, db.ForeignKey('categories.category_id', name='fk_sched_category'), nullable=True)
    start_date = db.Column(db.Date, nullable=False)
    end_date = db.Column(db.Date, nullable=False)
    start_time = db.Column(db.Time, nullable=True)
    end_time = db.Column(db.Time, nullable=True)
    days_of_week = db.Column(db.String(100), nullable=True)  # Comma-separated weekdays: e.g. "Monday,Tuesday"
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    branch_id = db.Column(db.Integer, db.ForeignKey('branches.branch_id', name='fk_sched_branch'), nullable=True)
    created_by = db.Column(db.Integer, db.ForeignKey('employees.employee_id', name='fk_sched_creator'), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow)

    creator = db.relationship('Employee', foreign_keys=[created_by])
    branch = db.relationship('Branch', foreign_keys=[branch_id])
    item = db.relationship('MenuItem', foreign_keys=[item_id])
    category = db.relationship('Category', foreign_keys=[category_id])

    def __repr__(self):
        return f'<ScheduledPromotion {self.name}>'
