from flask import Blueprint, render_template, Response, jsonify, abort
from flask_login import login_required, current_user
from app.services import kds_service
from app.models.menu_inventory import OrderItemModifier, Modifier
from extensions import db
import time

from app.decorators import role_required, permission_required
from app.utils.response import success_response, error_response

kds_bp = Blueprint('kds', __name__, url_prefix='/kds')


@kds_bp.before_request
@login_required
@permission_required('kds', 'view')
def limit_kds_access():
    pass


@kds_bp.route('', methods=['GET'])
@login_required
def index():
    """KDS main screen — shows active kitchen/preparing/ready tickets grouped by order."""
    from app.models import Order, OrderItem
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

    ticket_count = sum(len(o['items']) for o in orders)
    return render_template('app/kds.html', orders=orders, ticket_count=ticket_count)


@kds_bp.route('/<int:station_id>', methods=['GET'])
@login_required
def station(station_id):
    """KDS station-specific screen — filtered by station with branch isolation."""
    from app.models import KdsStation
    from datetime import datetime

    stn = db.session.get(KdsStation, station_id)
    if not stn or stn.branch_id != current_user.branch_id:
        abort(403)

    tickets = kds_service.get_active_tickets(current_user.branch_id, station_id)

    # Group tickets by order
    order_map = {}
    for t in tickets:
        oid = t['order'].order_id
        if oid not in order_map:
            o = t['order']
            elapsed = int((datetime.utcnow() - o.opened_at).total_seconds() / 60) if o.opened_at else 0
            order_map[oid] = {
                'order': o,
                'table': t['table'],
                'items': [],
                'elapsed_min': elapsed
            }
        order_map[oid]['items'].append(t['item'])

    orders = list(order_map.values())
    ticket_count = sum(len(o['items']) for o in orders)
    station_name = stn.name
    return render_template(
        'app/kds.html',
        orders=orders,
        station_id=station_id,
        station_name=station_name,
        ticket_count=ticket_count
    )


@kds_bp.route('/api/tickets', methods=['GET'])
@login_required
def tickets_api():
    """JSON endpoint returning current active ticket IDs (for KDS diff check).
    Optionally scoped to a station: ?station_id=<int>
    """
    from flask import request
    station_id = request.args.get('station_id', type=int)
    ticket_ids = kds_service.get_ticket_summary(current_user.branch_id, station_id)
    return jsonify({'success': True, 'data': ticket_ids, 'count': len(ticket_ids)})


@kds_bp.route('/api/tickets/full', methods=['GET'])
@login_required
def tickets_full_api():
    """JSON endpoint returning full serialisable ticket data.
    Used by DOM-patch JS to build ticket cards for new orders.
    Optionally scoped to a station: ?station_id=<int>
    """
    from flask import request
    station_id = request.args.get('station_id', type=int)
    try:
        tickets = kds_service.get_active_tickets(current_user.branch_id, station_id)
        # Return the serialisable subset of fields only
        data = []
        for t in tickets:
            item_data = {
                'item_id':      t['item_id'],
                'order_id':     t['order_id'],
                'item_name':    t['item_name'],
                'quantity':     t['quantity'],
                'notes':        t['notes'],
                'status':       t['status'],
                'table_number': t['table_number'],
                'order_type':   t['order_type'],
                'elapsed_min':  t['elapsed_min'],
                'modifier_list': [],
            }
            # Include applied modifiers if the item object is available
            if 'item' in t and hasattr(t['item'], 'applied_modifiers'):
                item_data['modifier_list'] = [
                    {
                        'name': m.modifier_name,
                        'price_cents': m.price_cents,
                        'type': m.modifier.modifier_type if m.modifier else 'add'
                    }
                    for m in t['item'].applied_modifiers
                ]
            data.append(item_data)
        return success_response(data)
    except Exception as e:
        return error_response(str(e))


@kds_bp.route('/api/item/<int:item_id>/preparing', methods=['POST'])
@login_required
def mark_preparing(item_id):
    """Marks an item as 'preparing'. Validates branch ownership."""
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


@kds_bp.route('/api/item/<int:item_id>/ready', methods=['POST'])
@login_required
def mark_ready(item_id):
    """Marks an item as 'ready'. Validates branch ownership."""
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


@kds_bp.route('/api/item/<int:item_id>/served', methods=['POST'])
@login_required
def mark_served(item_id):
    """Marks an item as 'served'. Validates branch ownership."""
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


@kds_bp.route('/api/stats/prep-time', methods=['GET'])
@login_required
@permission_required('kds', 'view_stats')
def prep_time_stats():
    """Returns average prep time per menu item for this branch."""
    try:
        data = kds_service.get_prep_time_stats(current_user.branch_id)
        return success_response(data)
    except Exception as e:
        return error_response(str(e))


@kds_bp.route('/api/stream', methods=['GET'])
@login_required
def stream():
    """Server-Sent Events stream for real-time KDS heartbeat.
    Sends a heartbeat every 5 seconds, max 120 pulses (10 min) before closing.
    Client should reconnect automatically via EventSource API.
    """
    def event_stream():
        max_beats = 120  # 10 minutes, then client reconnects
        for _ in range(max_beats):
            time.sleep(5)
            yield "data: heartbeat\n\n"
    return Response(event_stream(), mimetype="text/event-stream")
