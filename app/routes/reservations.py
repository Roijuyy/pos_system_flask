from flask import Blueprint, render_template, request, redirect, url_for, flash, abort
from flask_login import login_required, current_user
from app.forms.reservation_forms import ReservationForm
from app.models import Reservation, RestaurantTable, Customer, Order
from app.utils.response import success_response
from extensions import db
from datetime import datetime, timedelta
from app.decorators import permission_required

reservations_bp = Blueprint('reservations', __name__, url_prefix='/reservations')


@reservations_bp.route('', methods=['GET', 'POST'])
@login_required
@permission_required('reservation', 'view')
def index():
    """Reservations page — lists reservations and handles creation."""
    form = ReservationForm()
    tables = RestaurantTable.query.filter_by(
        branch_id=current_user.branch_id
    ).order_by(RestaurantTable.table_number).all()

    # Populate table choices for the form
    form.table_id.choices = [(0, '-- Auto Assign --')] + [
        (t.table_id, f'{t.table_number} (seats {t.capacity})')
        for t in tables
    ]

    if request.method == 'POST' and form.validate_on_submit():
        table_id = form.table_id.data if form.table_id.data else None
        reserved_at = form.reserved_at.data
        branch_id = current_user.branch_id

        if table_id and table_id != 0:
            table = db.session.get(RestaurantTable, table_id)
            if not table or table.branch_id != current_user.branch_id:
                flash('Invalid table selected', 'error')
                return redirect(url_for('reservations.index'))
            
            # Check overlap within 2 hours
            start_window = reserved_at - timedelta(hours=2)
            end_window = reserved_at + timedelta(hours=2)
            existing = Reservation.query.filter(
                Reservation.table_id == table_id,
                Reservation.branch_id == branch_id,
                Reservation.status.in_(['pending', 'confirmed', 'seated']),
                Reservation.reserved_at > start_window,
                Reservation.reserved_at < end_window
            ).first()
            if existing:
                flash('A reservation already exists for this table at the selected time.', 'warning')
                return redirect(url_for('reservations.index'))

        try:
            # Look up customer by phone or email to link if exists
            customer = None
            phone_data = form.customer_phone.data
            email_data = form.customer_email.data
            if phone_data:
                customer = Customer.query.filter_by(phone=phone_data).first()
            if not customer and email_data:
                customer = Customer.query.filter_by(email=email_data).first()
            
            customer_id = customer.customer_id if customer else None

            res = Reservation(
                branch_id=branch_id,
                customer_id=customer_id,
                customer_name=form.customer_name.data,
                customer_email=email_data,
                customer_phone=phone_data,
                party_size=form.party_size.data,
                reserved_at=reserved_at,
                table_id=table_id if table_id != 0 else None,
                notes=form.notes.data,
                status='pending'
            )

            db.session.add(res)
            db.session.commit()
            flash('Reservation created', 'success')
        except Exception as e:
            db.session.rollback()
            flash(str(e), 'error')
        return redirect(url_for('reservations.index'))

    # Query reservations for today and future
    reservations = Reservation.query.filter(
        Reservation.branch_id == current_user.branch_id,
        Reservation.reserved_at >= datetime.utcnow().replace(hour=0, minute=0, second=0)
    ).order_by(Reservation.reserved_at).all()

    return render_template('app/reservations.html',
                           reservations=reservations,
                           tables=tables,
                           form=form)


@reservations_bp.route('/<int:id>/status', methods=['POST'])
@login_required
@permission_required('reservation', 'edit')
def status(id):
    """Updates reservation status."""
    res = db.session.get(Reservation, id)
    if res is None: abort(404)
    if res.branch_id != current_user.branch_id:
        flash('Access denied', 'error')
        return redirect(url_for('reservations.index'))
    new_status = request.form.get('status')
    new_table_id = request.form.get('table_id')
    
    if new_table_id is not None:
        try:
            val = int(new_table_id)
            res.table_id = val if val != 0 else None
        except ValueError:
            pass

    if new_status in ('confirmed', 'seated', 'cancelled', 'no_show'):
        res.status = new_status
        if res.table_id:
            table = db.session.get(RestaurantTable, res.table_id)
            if table:
                if new_status == 'seated':
                    table.status = 'occupied'
                elif new_status == 'confirmed':
                    if table.status == 'available':
                        table.status = 'reserved'
                elif new_status in ('cancelled', 'no_show'):
                    if table.status in ('reserved', 'occupied'):
                        active_order = Order.query.filter(
                            Order.table_id == res.table_id,
                            Order.status.in_(['open', 'confirmed', 'served']),
                            Order.branch_id == current_user.branch_id
                        ).first()
                        if not active_order:
                            table.status = 'available'
        db.session.commit()
        flash(f'Reservation {new_status}', 'success')
    return redirect(url_for('reservations.index'))


@reservations_bp.route('/<int:id>', methods=['DELETE'])
@login_required
@permission_required('reservation', 'edit')
def delete(id):
    """Cancels a reservation."""
    res = db.session.get(Reservation, id)
    if res is None: abort(404)
    if res.branch_id != current_user.branch_id:
        return success_response({'error': 'Access denied'}, 403)
    res.status = 'cancelled'
    if res.table_id:
        table = db.session.get(RestaurantTable, res.table_id)
        if table and table.status in ('reserved', 'occupied'):
            active_order = Order.query.filter(
                Order.table_id == res.table_id,
                Order.status.in_(['open', 'confirmed', 'served']),
                Order.branch_id == current_user.branch_id
            ).first()
            if not active_order:
                table.status = 'available'
    db.session.commit()
    return success_response()
