import datetime
from extensions import db
from app.models.promotion import PromoCode, ScheduledPromotion

def validate_promo_code(code: str, customer_id: int, order_subtotal_cents: int, branch_id: int = None):
    """
    Validates a promo code against its validation rules:
      - active
      - starts_at / ends_at
      - max_total_uses
      - min_order_cents
      - max_uses_per_customer
    Returns (is_valid, message, promo_object)
    """
    if not code:
        return False, "Promo code cannot be empty.", None

    code_clean = code.strip().upper()
    
    # Query promo code case-insensitively
    promo = PromoCode.query.filter(db.func.upper(PromoCode.code) == code_clean).first()
    if not promo:
        return False, "Invalid promo code.", None

    if not promo.is_active:
        return False, "Promo code is inactive.", None

    # Check branch constraint if set
    if promo.branch_id is not None and branch_id is not None and promo.branch_id != branch_id:
        return False, "Promo code is not valid for this branch.", None

    now = datetime.datetime.utcnow()
    if promo.starts_at and now < promo.starts_at:
        return False, "Promo campaign has not started yet.", None
    if promo.ends_at and now > promo.ends_at:
        return False, "Promo code has expired.", None

    if promo.max_total_uses is not None and promo.total_uses >= promo.max_total_uses:
        return False, "Promo code is fully exhausted.", None

    if promo.min_order_cents is not None and order_subtotal_cents < promo.min_order_cents:
        return False, f"Minimum order amount of ${promo.min_order_cents/100:.2f} not met.", None

    if promo.max_uses_per_customer is not None and customer_id is not None:
        from app.models import Order
        uses = Order.query.filter_by(
            customer_id=customer_id,
            promo_code_id=promo.id,
            status='paid'
        ).count()
        if uses >= promo.max_uses_per_customer:
            return False, "You have already reached the maximum uses for this promo code.", None

    return True, "Valid.", promo

def get_active_item_promotion(menu_item, branch_id: int = None):
    """
    Finds the active scheduled promotion for a given menu item.
    Follows priority:
      - Item-level over Category-level
      - Newest active rule (highest ID)
    """
    now = datetime.datetime.now()
    current_date = now.date()
    current_time = now.time()
    current_weekday = now.strftime('%A')  # e.g. "Monday"

    # Query candidate scheduled promotions for this date/branch
    promos = ScheduledPromotion.query.filter(
        ScheduledPromotion.is_active == 1,
        ScheduledPromotion.start_date <= current_date,
        ScheduledPromotion.end_date >= current_date
    ).filter(
        (ScheduledPromotion.branch_id == branch_id) | (ScheduledPromotion.branch_id.is_(None))
    ).all()

    matching_promos = []
    for p in promos:
        # Check time window if provided
        if p.start_time and p.end_time:
            if not (p.start_time <= current_time <= p.end_time):
                continue
        # Check weekday if provided
        if p.days_of_week:
            days = [d.strip().lower() for d in p.days_of_week.split(',')]
            if current_weekday.lower() not in days:
                continue

        # Check target matches
        if p.applies_to_type == 'item' and p.item_id == menu_item.item_id:
            matching_promos.append(p)
        elif p.applies_to_type == 'category' and p.category_id == menu_item.category_id:
            matching_promos.append(p)

    if not matching_promos:
        return None

    # Sort matching promotions: item level (0) first, then newest (highest ID)
    matching_promos.sort(key=lambda x: (0 if x.applies_to_type == 'item' else 1, -x.id))
    return matching_promos[0]

def get_active_category_promotion(category, branch_id: int = None):
    """
    Finds the active category-level promotion for a given category.
    """
    now = datetime.datetime.now()
    current_date = now.date()
    current_time = now.time()
    current_weekday = now.strftime('%A')

    # Query category level active scheduled promotions
    promos = ScheduledPromotion.query.filter(
        ScheduledPromotion.is_active == 1,
        ScheduledPromotion.applies_to_type == 'category',
        ScheduledPromotion.category_id == category.category_id,
        ScheduledPromotion.start_date <= current_date,
        ScheduledPromotion.end_date >= current_date
    ).filter(
        (ScheduledPromotion.branch_id == branch_id) | (ScheduledPromotion.branch_id.is_(None))
    ).all()

    matching_promos = []
    for p in promos:
        if p.start_time and p.end_time:
            if not (p.start_time <= current_time <= p.end_time):
                continue
        if p.days_of_week:
            days = [d.strip().lower() for d in p.days_of_week.split(',')]
            if current_weekday.lower() not in days:
                continue
        matching_promos.append(p)

    if not matching_promos:
        return None

    # Sort matching promotions: newest (highest ID) first
    matching_promos.sort(key=lambda x: -x.id)
    return matching_promos[0]

