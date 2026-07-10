from flask import Blueprint, render_template, request, make_response
from flask_login import login_required, current_user
from app.forms.order_forms import CreateOrderForm, AddItemForm, PaymentForm, ApplyDiscountForm, CancelItemForm
from app.services import order_service
from app.utils.response import success_response, error_response
from app.utils.money import display_to_cents
from app.models import RestaurantTable, MenuItem
from extensions import db

from app.decorators import role_required, permission_required

pos_bp = Blueprint('pos', __name__, url_prefix='/pos')


@pos_bp.before_request
@login_required
@permission_required('pos', 'view')
def limit_pos_access():
    if request.is_json and request.json:
        for key in list(request.json.keys()):
            if request.json[key] is None:
                request.json.pop(key)

@pos_bp.route('', methods=['GET'])
@login_required
@permission_required('pos', 'view')
def pos_index():
    """POS screen — passes tables, categories, items for the order interface."""
    tables = RestaurantTable.query.filter_by(
        branch_id=current_user.branch_id,
        is_active=1
    ).order_by(RestaurantTable.table_number).all()
    
    from app.models import Reservation, Order
    from datetime import datetime, timedelta
    now = datetime.now()
    
    today_start = datetime.combine(now.date(), datetime.min.time())
    tomorrow_end = datetime.combine(now.date() + timedelta(days=1), datetime.max.time())
    
    for t in tables:
        t.reservation_count = Reservation.query.filter(
            Reservation.table_id == t.table_id,
            Reservation.status.in_(['confirmed', 'pending']),
            Reservation.reserved_at >= today_start,
            Reservation.reserved_at <= tomorrow_end
        ).count()
        
        t.upcoming_reservations = Reservation.query.filter(
            Reservation.table_id == t.table_id,
            Reservation.status.in_(['confirmed', 'pending']),
            Reservation.reserved_at >= now - timedelta(hours=2)
        ).order_by(Reservation.reserved_at.asc()).limit(3).all()
        
        t.next_reservation_time = t.upcoming_reservations[0].reserved_at if t.upcoming_reservations else None
        
        # Attach active order details for occupied tables
        t.active_order = Order.query.filter_by(
            table_id=t.table_id,
            status='open'
        ).first()
        
        if t.status == 'occupied' and t.active_order:
            elapsed = int((now - t.active_order.opened_at).total_seconds() / 60)
            t.active_order_elapsed_minutes = max(0, elapsed)
        else:
            t.active_order_elapsed_minutes = None
            
    from app.models import Category
    from app.services.promotion_service import get_active_item_promotion
    categories = Category.query.filter_by(is_active=1).order_by(Category.display_order).all()
    items = MenuItem.query.filter_by(is_active=1, is_available_manual=1).filter(
        (MenuItem.branch_id == current_user.branch_id) | (MenuItem.branch_id.is_(None))
    ).all()
    
    for item in items:
        discount_pct = item.discount if item.discount is not None else 0
        if discount_pct == 0 and item.category and item.category.discount is not None:
            discount_pct = item.category.discount
            
        if discount_pct > 0:
            discount_amount = int(round(item.price_cents * (float(discount_pct) / 100.0)))
            item.discounted_price_cents = max(0, item.price_cents - discount_amount)
        else:
            promo = get_active_item_promotion(item, current_user.branch_id)
            if promo:
                if promo.discount_type == 'percent':
                    discount_amount = int(round(item.price_cents * (float(promo.discount_value) / 100.0)))
                    item.discounted_price_cents = max(0, item.price_cents - discount_amount)
                elif promo.discount_type == 'fixed':
                    discount_amount = int(round(float(promo.discount_value) * 100))
                    item.discounted_price_cents = max(0, item.price_cents - discount_amount)
            else:
                item.discounted_price_cents = None
            
    response = make_response(render_template('app/pos.html',
                           tables=tables,
                           categories=categories,
                           items=items))
    response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, post-check=0, pre-check=0, max-age=0'
    response.headers['Pragma'] = 'no-cache'
    response.headers['Expires'] = '-1'
    return response

@pos_bp.route('/api/orders', methods=['POST'])
@login_required
@permission_required('pos', 'create_sale')
def create_order():
    form = CreateOrderForm(data=request.json)
    if form.validate():
        try:
            order = order_service.create_order(current_user.branch_id, form.table_id.data, current_user.employee_id, form.order_type.data, form.pax.data, form.notes.data)
            return success_response({"order_id": order.order_id})
        except Exception as e:
            return error_response(str(e))
    return error_response("Validation failed", 422, form.errors)

@pos_bp.route('/api/orders/<int:id>', methods=['GET'])
@login_required
@permission_required('pos', 'view')
def get_order(id):
    from app.models import Order
    order = db.session.get(Order, id)
    if not order or order.branch_id != current_user.branch_id:
        return error_response("Unauthorized", 403)
    try:
        data = order_service.get_order_summary(id)
        return success_response({"order_id": id, "total": data['total_cents']})
    except Exception as e:
        return error_response(str(e))

@pos_bp.route('/api/orders/<int:id>/items', methods=['POST'])
@login_required
@permission_required('pos', 'create_sale')
def add_item(id):
    from app.models import Order
    order = db.session.get(Order, id)
    if not order or order.branch_id != current_user.branch_id:
        return error_response("Unauthorized", 403)
    form = AddItemForm(data=request.json)
    if form.validate():
        try:
            modifier_ids = request.json.get('modifier_ids', [])
            item = order_service.add_item(id, form.item_id.data, form.quantity.data, form.notes.data, form.seat_number.data, modifier_ids)
            return success_response({"order_item_id": item.order_item_id})
        except Exception as e:
            return error_response(str(e))
    return error_response("Validation failed", 422, form.errors)

@pos_bp.route('/api/orders/<int:id>/send-kitchen', methods=['POST'])
@login_required
@permission_required('pos', 'create_sale')
def send_kitchen(id):
    from app.models import Order
    order = db.session.get(Order, id)
    if not order or order.branch_id != current_user.branch_id:
        return error_response("Unauthorized", 403)
    item_ids = request.json.get('order_item_ids', [])
    try:
        items = order_service.send_to_kitchen(id, item_ids)
        return success_response({"sent": len(items)})
    except Exception as e:
        return error_response(str(e))

@pos_bp.route('/api/orders/<int:id>/pay', methods=['POST'])
@login_required
@permission_required('pos', 'create_sale')
def pay(id):
    from app.models import Order
    order = db.session.get(Order, id)
    if not order or order.branch_id != current_user.branch_id:
        return error_response("Unauthorized", 403)
    form = PaymentForm(data=request.json)
    if form.validate():
        try:
            amount = display_to_cents(form.amount.data)
            tendered = display_to_cents(form.tendered.data) if form.tendered.data else amount
            pay = order_service.process_payment(id, form.method.data, amount, tendered, form.reference_no.data, current_user.employee_id)
            return success_response({"payment_id": pay.payment_id})
        except Exception as e:
            return error_response(str(e))
    return error_response("Validation failed", 422, form.errors)

@pos_bp.route('/api/orders/<int:id>/cancel', methods=['POST'])
@login_required
@permission_required('pos', 'void_bill')
def cancel(id):
    from app.models import Order
    order = db.session.get(Order, id)
    if not order or order.branch_id != current_user.branch_id:
        return error_response("Unauthorized", 403)
    try:
        order_service.cancel_order(id, request.json.get('reason'), current_user.employee_id)
        return success_response()
    except Exception as e:
        return error_response(str(e))

@pos_bp.route('/api/orders/<int:id>/discount', methods=['POST'])
@login_required
@permission_required('pos', 'apply_discount')
def discount(id):
    from app.models import Order
    order = db.session.get(Order, id)
    if not order or order.branch_id != current_user.branch_id:
        return error_response("Unauthorized", 403)
    form = ApplyDiscountForm(data=request.json)
    if form.validate():
        try:
            reason = request.json.get('reason', 'POS Discount')
            order_service.apply_discount(id, form.discount_type.data, form.discount_value.data, reason, current_user.employee_id)
            return success_response()
        except Exception as e:
            return error_response(str(e))
    return error_response("Validation failed", 422, form.errors)

@pos_bp.route('/api/orders/<int:id>/apply-promo', methods=['POST'])
@login_required
@permission_required('pos', 'apply_discount')
def apply_promo(id):
    from app.models import Order
    order = db.session.get(Order, id)
    if not order or order.branch_id != current_user.branch_id:
        return error_response("Unauthorized", 403)
    if order.status != 'open':
        return error_response("Can only apply promo code to open orders")

    code = request.json.get('code')
    if not code:
        try:
            order.promo_code_id = None
            db.session.commit()
            return success_response({"message": "Promo code removed successfully"})
        except Exception as e:
            db.session.rollback()
            return error_response(str(e))

    from app.services.promotion_service import validate_promo_code
    from app.services.order_service import get_order_summary

    summary = get_order_summary(id)
    subtotal_cents = summary['subtotal_cents']

    valid, message, promo = validate_promo_code(
        code=code,
        customer_id=order.customer_id,
        order_subtotal_cents=subtotal_cents,
        branch_id=current_user.branch_id
    )

    if not valid:
        return error_response(message, 422)

    try:
        order.promo_code_id = promo.id
        db.session.commit()
        return success_response({
            "message": "Promo code applied successfully",
            "code": promo.code,
            "discount_type": promo.discount_type,
            "discount_value": float(promo.discount_value)
        })
    except Exception as e:
        db.session.rollback()
        return error_response(str(e))

@pos_bp.route('/api/orders/<int:id>/items/<int:item_id>', methods=['DELETE'])
@login_required
@permission_required('pos', 'void_bill')
def delete_item(id, item_id):
    from app.models import Order, OrderItem
    order = db.session.get(Order, id)
    if not order or order.branch_id != current_user.branch_id:
        return error_response("Unauthorized", 403)
    form = CancelItemForm(data=request.json)
    if form.validate():
        # Verify order item belongs to this order
        oi = db.session.get(OrderItem, form.order_item_id.data)
        if not oi or oi.order_id != id:
            return error_response("Item does not belong to this order", 400)
        try:
            order_service.cancel_item(form.order_item_id.data, form.reason.data, current_user.employee_id)
            return success_response()
        except Exception as e:
            return error_response(str(e))
    return error_response("Validation failed", 422, form.errors)

@pos_bp.route('/api/tables', methods=['GET'])
@login_required
@permission_required('pos', 'view')
def tables():
    tables = RestaurantTable.query.filter_by(branch_id=current_user.branch_id).all()
    return success_response([{"id": t.table_id, "status": t.status} for t in tables])


@pos_bp.route('/api/tables/<int:table_id>/active-order', methods=['GET'])
@login_required
@permission_required('pos', 'view')
def active_order(table_id):
    """Retrieves the open order for a given table."""
    table = db.session.get(RestaurantTable, table_id)
    if not table or table.branch_id != current_user.branch_id:
        return error_response("Unauthorized", 403)
    from app.models import Order
    order = Order.query.filter_by(table_id=table_id, status='open').first()
    if not order:
        return success_response(None)
    
    items_data = []
    for item in order.items:
        if item.status != 'cancelled':
            items_data.append({
                'order_item_id': item.order_item_id,
                'item_id': item.item_id,
                'name': item.menu_item.name if item.menu_item else 'Unknown',
                'quantity': item.quantity,
                'unit_price_cents': item.unit_price_cents,
                'original_unit_price_cents': item.original_unit_price_cents if item.original_unit_price_cents is not None else item.unit_price_cents,
                'discounted_unit_price_cents': item.discounted_unit_price_cents,
                'status': item.status,
                'notes': item.notes,
                'modifier_list': [m.to_dict() for m in item.applied_modifiers] if hasattr(item, 'applied_modifiers') else []
            })
        
    summary = order_service.get_order_summary(order.order_id)
    return success_response({
        'order_id': order.order_id,
        'table_id': order.table_id,
        'order_type': order.order_type,
        'pax': order.pax,
        'status': order.status,
        'discount_cents': order.discount_cents,
        'promo_code_id': order.promo_code_id,
        'promo_code': order.promo_code.code if order.promo_code else None,
        'promo_discount_cents': summary['promo_discount_cents'],
        'subtotal_cents': summary['subtotal_cents'],
        'paid_cents': summary['paid_cents'],
        'balance_cents': summary['balance_cents'],
        'items': items_data
    })


@pos_bp.route('/api/menu', methods=['GET'])
@login_required
@permission_required('pos', 'view')
def menu():
    """Returns menu items for the current user's branch."""
    items = MenuItem.query.filter_by(is_active=1, is_available_manual=1).filter(
        (MenuItem.branch_id == current_user.branch_id) | (MenuItem.branch_id.is_(None))
    ).all()
    return success_response([{"id": i.item_id, "name": i.name, "price_cents": i.price_cents} for i in items])


@pos_bp.route('/api/delivery/ingest', methods=['POST'])
@login_required
@permission_required('pos', 'create_sale')
def ingest_delivery():
    """Endpoint for external platforms to push delivery orders."""
    data = request.json or {}
    platform = data.get('platform')
    external_order_id = data.get('external_order_id')
    customer_name = data.get('customer_name')
    customer_phone = data.get('customer_phone')
    delivery_address = data.get('delivery_address')
    delivery_fee = data.get('delivery_fee_cents', 0)
    items = data.get('items', [])
    raw_payload = data.get('raw_payload')

    if not platform or not external_order_id or not items:
        return error_response("Missing required integration fields", 400)

    try:
        order = order_service.ingest_delivery_order(
            branch_id=current_user.branch_id,
            platform=platform,
            external_order_id=external_order_id,
            customer_name=customer_name,
            customer_phone=customer_phone,
            delivery_address=delivery_address,
            items=items,
            delivery_fee_cents=delivery_fee,
            raw_payload=raw_payload
        )
        return success_response({
            "order_id": order.order_id,
            "status": "synced",
            "message": "Delivery order ingested successfully"
        })
    except Exception as e:
        return error_response(f"Ingestion failed: {str(e)}", 400)


@pos_bp.route('/api/orders/active-deliveries', methods=['GET'])
@login_required
@permission_required('pos', 'view')
def active_deliveries():
    """Retrieves all open delivery orders."""
    from app.models import Order
    orders = Order.query.filter_by(branch_id=current_user.branch_id, order_type='delivery', status='open').all()
    
    result = []
    for order in orders:
        platform = 'Delivery'
        external_id = ''
        if order.delivery_details:
            platform = order.delivery_details.platform
            external_id = order.delivery_details.external_order_id
            
        result.append({
            'order_id': order.order_id,
            'platform': platform,
            'external_order_id': external_id,
            'notes': order.notes,
            'opened_at': order.opened_at.isoformat() if order.opened_at else None,
            'item_count': sum(item.quantity for item in order.items if item.status != 'cancelled')
        })
    return success_response(result)


@pos_bp.route('/api/orders/<int:id>/details', methods=['GET'])
@login_required
@permission_required('pos', 'view')
def get_order_details(id):
    from app.models import Order
    order = db.session.get(Order, id)
    if not order or order.branch_id != current_user.branch_id:
        return error_response("Unauthorized", 403)
    
    items_data = []
    for item in order.items:
        if item.status != 'cancelled':
            items_data.append({
                'order_item_id': item.order_item_id,
                'item_id': item.item_id,
                'name': item.menu_item.name if item.menu_item else 'Unknown',
                'quantity': item.quantity,
                'unit_price_cents': item.unit_price_cents,
                'original_unit_price_cents': item.original_unit_price_cents if item.original_unit_price_cents is not None else item.unit_price_cents,
                'discounted_unit_price_cents': item.discounted_unit_price_cents,
                'status': item.status,
                'notes': item.notes,
                'modifier_list': [m.to_dict() for m in item.applied_modifiers] if hasattr(item, 'applied_modifiers') else []
            })
        
    summary = order_service.get_order_summary(order.order_id)
    return success_response({
        'order_id': order.order_id,
        'table_id': order.table_id,
        'order_type': order.order_type,
        'pax': order.pax,
        'status': order.status,
        'discount_cents': order.discount_cents,
        'promo_code_id': order.promo_code_id,
        'promo_code': order.promo_code.code if order.promo_code else None,
        'promo_discount_cents': summary['promo_discount_cents'],
        'subtotal_cents': summary['subtotal_cents'],
        'paid_cents': summary['paid_cents'],
        'balance_cents': summary['balance_cents'],
        'items': items_data
    })



