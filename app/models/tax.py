from extensions import db

# DOMAIN 4 — Finance (Taxes)

class TaxRate(db.Model):
    __tablename__ = 'tax_rates'
    tax_rate_id = db.Column(db.Integer, db.Identity(), primary_key=True)
    name = db.Column(db.String(50), nullable=False)
    rate_pct = db.Column(db.Numeric(5, 2), nullable=False, default=0.00)
    is_active = db.Column(db.SmallInteger, default=1)

    def to_dict(self):
        return {
            'tax_rate_id': self.tax_rate_id,
            'name': self.name,
            'rate_pct': float(self.rate_pct) if self.rate_pct is not None else 0.0,
            'is_active': self.is_active
        }

    def __repr__(self):
        return f'<TaxRate {self.name} ({self.rate_pct}%)>'
