from flask import Blueprint, render_template, request, redirect, url_for, flash
from flask_login import login_required, current_user
from app.decorators import role_required, permission_required
from app.models.promotion import PromoCode, ScheduledPromotion
from app.models import MenuItem, Category
from extensions import db
from datetime import datetime

promotions_bp = Blueprint('promotions', __name__, url_prefix='/admin/promotions')

@promotions_bp.route('', methods=['GET', 'POST'])
@login_required
@permission_required('tables', 'manage')
def index():
    if request.method == 'POST':
        action = request.form.get('action')
        if action == 'create_promo':
            code = request.form.get('code', '').strip().upper()
            description = request.form.get('description')
            discount_type = request.form.get('discount_type')
            discount_value = float(request.form.get('discount_value', 0))
            min_order = request.form.get('min_order_cents')
            min_order_cents = int(float(min_order) * 100) if min_order else None
            
            starts_at_str = request.form.get('starts_at')
            starts_at = datetime.fromisoformat(starts_at_str) if starts_at_str else None
            
            ends_at_str = request.form.get('ends_at')
            ends_at = datetime.fromisoformat(ends_at_str) if ends_at_str else None
            
            max_total_uses = request.form.get('max_total_uses', type=int)
            max_uses_per_customer = request.form.get('max_uses_per_customer', type=int)
            is_active = request.form.get('is_active') == '1'
            
            if not code or not discount_type:
                flash('Code and Discount Type are required.', 'error')
            else:
                try:
                    promo = PromoCode(
                        code=code,
                        description=description,
                        discount_type=discount_type,
                        discount_value=discount_value,
                        min_order_cents=min_order_cents,
                        starts_at=starts_at,
                        ends_at=ends_at,
                        max_total_uses=max_total_uses if max_total_uses else None,
                        max_uses_per_customer=max_uses_per_customer if max_uses_per_customer else None,
                        is_active=is_active,
                        branch_id=current_user.branch_id,
                        created_by=current_user.employee_id
                    )
                    db.session.add(promo)
                    db.session.commit()
                    flash(f'Promo code {code} created successfully.', 'success')
                except Exception as e:
                    db.session.rollback()
                    flash(f'Error creating promo code: {str(e)}', 'error')

        elif action == 'create_scheduled':
            name = request.form.get('name')
            description = request.form.get('description')
            discount_type = request.form.get('discount_type')
            discount_value = float(request.form.get('discount_value', 0))
            applies_to_type = request.form.get('applies_to_type')
            item_id = request.form.get('item_id', type=int)
            category_id = request.form.get('category_id', type=int)
            
            start_date_str = request.form.get('start_date')
            start_date = datetime.strptime(start_date_str, '%Y-%m-%d').date() if start_date_str else None
            
            end_date_str = request.form.get('end_date')
            end_date = datetime.strptime(end_date_str, '%Y-%m-%d').date() if end_date_str else None
            
            start_time_str = request.form.get('start_time')
            start_time = datetime.strptime(start_time_str, '%H:%M').time() if start_time_str else None
            
            end_time_str = request.form.get('end_time')
            end_time = datetime.strptime(end_time_str, '%H:%M').time() if end_time_str else None
            
            days_of_week = request.form.getlist('days_of_week')
            days_of_week_str = ','.join(days_of_week) if days_of_week else None
            is_active = request.form.get('is_active') == '1'
            
            if not name or not discount_type or not applies_to_type or not start_date or not end_date:
                flash('Name, discount type, applies to, and start/end dates are required.', 'error')
            else:
                try:
                    sched = ScheduledPromotion(
                        name=name,
                        description=description,
                        discount_type=discount_type,
                        discount_value=discount_value,
                        applies_to_type=applies_to_type,
                        item_id=item_id if applies_to_type == 'item' else None,
                        category_id=category_id if applies_to_type == 'category' else None,
                        start_date=start_date,
                        end_date=end_date,
                        start_time=start_time,
                        end_time=end_time,
                        days_of_week=days_of_week_str,
                        is_active=is_active,
                        branch_id=current_user.branch_id,
                        created_by=current_user.employee_id
                    )
                    db.session.add(sched)
                    db.session.commit()
                    flash(f'Scheduled promotion "{name}" created successfully.', 'success')
                except Exception as e:
                    db.session.rollback()
                    flash(f'Error creating scheduled promotion: {str(e)}', 'error')

        return redirect(url_for('promotions.index'))

    promos = PromoCode.query.filter(
        (PromoCode.branch_id == current_user.branch_id) | (PromoCode.branch_id.is_(None))
    ).order_by(PromoCode.code).all()
    
    scheduled = ScheduledPromotion.query.filter(
        (ScheduledPromotion.branch_id == current_user.branch_id) | (ScheduledPromotion.branch_id.is_(None))
    ).order_by(ScheduledPromotion.id.desc()).all()
    
    now = datetime.utcnow()
    for p in promos:
        p.remaining_uses = (p.max_total_uses - p.total_uses) if p.max_total_uses is not None else None
        if not p.is_active:
            p.status = 'inactive'
        elif p.max_total_uses is not None and p.total_uses >= p.max_total_uses:
            p.status = 'exhausted'
        elif p.ends_at and now > p.ends_at:
            p.status = 'expired'
        else:
            p.status = 'active'
            
    items = MenuItem.query.filter_by(is_active=1).filter(
        (MenuItem.branch_id == current_user.branch_id) | (MenuItem.branch_id.is_(None))
    ).order_by(MenuItem.name).all()
    categories = Category.query.filter_by(is_active=1).order_by(Category.name).all()

    return render_template('admin/promotions.html', promos=promos, scheduled=scheduled, items=items, categories=categories, now=now)

@promotions_bp.route('/promo/<int:id>/toggle', methods=['POST'])
@login_required
@permission_required('tables', 'manage')
def toggle_promo(id):
    promo = db.session.get(PromoCode, id)
    if promo and (promo.branch_id == current_user.branch_id or promo.branch_id is None):
        promo.is_active = not promo.is_active
        db.session.commit()
        flash(f'Promo code {promo.code} status updated.', 'success')
    return redirect(url_for('promotions.index'))

@promotions_bp.route('/promo/<int:id>/delete', methods=['POST'])
@login_required
@permission_required('tables', 'manage')
def delete_promo(id):
    promo = db.session.get(PromoCode, id)
    if promo and (promo.branch_id == current_user.branch_id or promo.branch_id is None):
        db.session.delete(promo)
        db.session.commit()
        flash(f'Promo code {promo.code} deleted.', 'success')
    return redirect(url_for('promotions.index'))

@promotions_bp.route('/promo/<int:id>/edit', methods=['POST'])
@login_required
@permission_required('tables', 'manage')
def edit_promo(id):
    promo = db.session.get(PromoCode, id)
    if not promo or (promo.branch_id != current_user.branch_id and promo.branch_id is not None):
        abort(403)
        
    code = request.form.get('code', '').strip().upper()
    description = request.form.get('description')
    discount_type = request.form.get('discount_type')
    discount_value = float(request.form.get('discount_value', 0))
    min_order = request.form.get('min_order_cents')
    min_order_cents = int(float(min_order) * 100) if min_order else None
    
    starts_at_str = request.form.get('starts_at')
    starts_at = datetime.fromisoformat(starts_at_str) if starts_at_str else None
    
    ends_at_str = request.form.get('ends_at')
    ends_at = datetime.fromisoformat(ends_at_str) if ends_at_str else None
    
    max_total_uses = request.form.get('max_total_uses', type=int)
    max_uses_per_customer = request.form.get('max_uses_per_customer', type=int)
    is_active = request.form.get('is_active') == '1'
    
    if not code or not discount_type:
        flash('Code and Discount Type are required.', 'error')
    else:
        try:
            promo.code = code
            promo.description = description
            promo.discount_type = discount_type
            promo.discount_value = discount_value
            promo.min_order_cents = min_order_cents
            promo.starts_at = starts_at
            promo.ends_at = ends_at
            promo.max_total_uses = max_total_uses if max_total_uses else None
            promo.max_uses_per_customer = max_uses_per_customer if max_uses_per_customer else None
            promo.is_active = is_active
            db.session.commit()
            flash(f'Promo code {code} updated successfully.', 'success')
        except Exception as e:
            db.session.rollback()
            flash(f'Error updating promo code: {str(e)}', 'error')
            
    return redirect(url_for('promotions.index'))

@promotions_bp.route('/scheduled/<int:id>/toggle', methods=['POST'])
@login_required
@permission_required('tables', 'manage')
def toggle_scheduled(id):
    sched = db.session.get(ScheduledPromotion, id)
    if sched and (sched.branch_id == current_user.branch_id or sched.branch_id is None):
        sched.is_active = not sched.is_active
        db.session.commit()
        flash(f'Scheduled promotion status updated.', 'success')
    return redirect(url_for('promotions.index'))

@promotions_bp.route('/scheduled/<int:id>/delete', methods=['POST'])
@login_required
@permission_required('tables', 'manage')
def delete_scheduled(id):
    sched = db.session.get(ScheduledPromotion, id)
    if sched and (sched.branch_id == current_user.branch_id or sched.branch_id is None):
        db.session.delete(sched)
        db.session.commit()
        flash(f'Scheduled promotion "{sched.name}" deleted.', 'success')
    return redirect(url_for('promotions.index'))

@promotions_bp.route('/scheduled/<int:id>/edit', methods=['POST'])
@login_required
@permission_required('tables', 'manage')
def edit_scheduled(id):
    sched = db.session.get(ScheduledPromotion, id)
    if not sched or (sched.branch_id != current_user.branch_id and sched.branch_id is not None):
        abort(403)
        
    name = request.form.get('name')
    description = request.form.get('description')
    discount_type = request.form.get('discount_type')
    discount_value = float(request.form.get('discount_value', 0))
    applies_to_type = request.form.get('applies_to_type')
    item_id = request.form.get('item_id', type=int)
    category_id = request.form.get('category_id', type=int)
    
    start_date_str = request.form.get('start_date')
    start_date = datetime.strptime(start_date_str, '%Y-%m-%d').date() if start_date_str else None
    
    end_date_str = request.form.get('end_date')
    end_date = datetime.strptime(end_date_str, '%Y-%m-%d').date() if end_date_str else None
    
    start_time_str = request.form.get('start_time')
    start_time = datetime.strptime(start_time_str, '%H:%M').time() if start_time_str else None
    
    end_time_str = request.form.get('end_time')
    end_time = datetime.strptime(end_time_str, '%H:%M').time() if end_time_str else None
    
    days_of_week = request.form.getlist('days_of_week')
    days_of_week_str = ','.join(days_of_week) if days_of_week else None
    is_active = request.form.get('is_active') == '1'
    
    if not name or not discount_type or not applies_to_type or not start_date or not end_date:
        flash('Name, discount type, applies to, and start/end dates are required.', 'error')
    else:
        try:
            sched.name = name
            sched.description = description
            sched.discount_type = discount_type
            sched.discount_value = discount_value
            sched.applies_to_type = applies_to_type
            sched.item_id = item_id if applies_to_type == 'item' else None
            sched.category_id = category_id if applies_to_type == 'category' else None
            sched.start_date = start_date
            sched.end_date = end_date
            sched.start_time = start_time
            sched.end_time = end_time
            sched.days_of_week = days_of_week_str
            sched.is_active = is_active
            db.session.commit()
            flash(f'Scheduled promotion "{name}" updated successfully.', 'success')
        except Exception as e:
            db.session.rollback()
            flash(f'Error updating scheduled promotion: {str(e)}', 'error')
            
    return redirect(url_for('promotions.index'))
