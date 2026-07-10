from flask import Blueprint, render_template
from flask_login import login_required, current_user
from app.decorators import role_required, permission_required
from app.services import kds_service
from app.utils.response import success_response, error_response

kitchen_bp = Blueprint('kitchen', __name__, url_prefix='/kitchen')


@kitchen_bp.before_request
@login_required
@permission_required('kds', 'view')
def limit_kitchen_access():
    pass


@kitchen_bp.route('', methods=['GET'])
@login_required
@permission_required('kds', 'view')
def index():
    """Kitchen screen — shows active kitchen/preparing/ready tickets grouped by order."""
    from app.models import Order, OrderItem
    from app.models.menu_inventory import OrderItemModifier
    from sqlalchemy.orm import joinedload
    from datetime import datetime

    kitchen_orders = Order.query.filter(
        Order.branch_id == current_user.branch_id,
        Order.status.in_(['open', 'confirmed', 'served'])
    ).options(
        joinedload(Order.items).joinedload(OrderItem.menu_item),
        joinedload(Order.items).joinedload(OrderItem.applied_modifiers).joinedload(OrderItemModifier.modifier),
        joinedload(Order.table)
    ).all()

    orders = []
    for o in kitchen_orders:
        active_items = [
            i for i in o.items
            if i.status in kds_service.KDS_ACTIVE_STATUSES
        ]
        if active_items:
            elapsed = int((datetime.utcnow() - o.opened_at).total_seconds() / 60) if o.opened_at else 0
            orders.append({
                'order': o,
                'table': o.table,
                'items': active_items,
                'elapsed_min': elapsed
            })
    return render_template('app/kitchen.html', orders=orders)


@kitchen_bp.route('/api/tickets', methods=['GET'])
@login_required
def get_tickets():
    """Returns full serialisable ticket data for all active items (kitchen/preparing/ready).
    Used by the KDS JS DOM-patch to rebuild ticket cards for new orders.
    """
    try:
        tickets = kds_service.get_active_tickets(current_user.branch_id)
        data = [
            {
                'item_id':      t['item_id'],
                'order_id':     t['order_id'],
                'item_name':    t['item_name'],
                'quantity':     t['quantity'],
                'notes':        t['notes'],
                'status':       t['status'],
                'table_number': t['table_number'],
                'order_type':   t['order_type'],
                'elapsed_min':  t['elapsed_min'],
                'modifier_list': [
                    {
                        'name': m.modifier_name,
                        'price_cents': m.price_cents,
                        'type': m.modifier.modifier_type if m.modifier else 'add'
                    }
                    for m in t['item'].applied_modifiers
                ] if 'item' in t and hasattr(t['item'], 'applied_modifiers') else []
            }
            for t in tickets
        ]
        return success_response(data)
    except Exception as e:
        return error_response(str(e))


@kitchen_bp.route('/api/serve/<int:item_id>', methods=['POST'])
@login_required
def serve(item_id):
    """Marks a kitchen item as 'served'. Branch-validated."""
    from app.models import OrderItem, Order
    item = OrderItem.query.join(Order).filter(
        OrderItem.order_item_id == item_id,
        Order.branch_id == current_user.branch_id
    ).first()
    if not item:
        return error_response("Unauthorized", 403)
    try:
        kds_service.mark_ticket_served(item_id)
        return success_response()
    except ValueError as e:
        return error_response(str(e), 400)
    except Exception as e:
        return error_response(str(e))


@kitchen_bp.route('/api/preparing/<int:item_id>', methods=['POST'])
@login_required
def mark_preparing(item_id):
    """Marks a kitchen item as 'preparing'. Branch-validated."""
    from app.models import OrderItem, Order
    item = OrderItem.query.join(Order).filter(
        OrderItem.order_item_id == item_id,
        Order.branch_id == current_user.branch_id
    ).first()
    if not item:
        return error_response("Unauthorized", 403)
    try:
        kds_service.mark_ticket_preparing(item_id)
        return success_response()
    except ValueError as e:
        return error_response(str(e), 400)
    except Exception as e:
        return error_response(str(e))


@kitchen_bp.route('/api/ready/<int:item_id>', methods=['POST'])
@login_required
def mark_ready(item_id):
    """Marks a kitchen item as 'ready'. Branch-validated."""
    from app.models import OrderItem, Order
    item = OrderItem.query.join(Order).filter(
        OrderItem.order_item_id == item_id,
        Order.branch_id == current_user.branch_id
    ).first()
    if not item:
        return error_response("Unauthorized", 403)
    try:
        kds_service.mark_ticket_ready(item_id)
        return success_response()
    except ValueError as e:
        return error_response(str(e), 400)
    except Exception as e:
        return error_response(str(e))


@kitchen_bp.route('/api/warnings', methods=['GET'])
@login_required
def warnings():
    """Returns tickets over 15 minutes in the kitchen."""
    try:
        warns = kds_service.get_timing_warnings(current_user.branch_id)
        return success_response([
            {
                'item_id':     w['item_id'],
                'order_id':    w['order_id'],
                'item_name':   w['item_name'],
                'elapsed_min': w['elapsed_min'],
                'status':      w['status'],
            }
            for w in warns
        ])
    except Exception as e:
        return error_response(str(e))
