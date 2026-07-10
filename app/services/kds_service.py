"""KDS Service — handles kitchen display system ticket routing and status.

get_active_tickets uses a single joined query instead of N+1 per-row lookups.
Shows items in 'kitchen', 'preparing', and 'ready' states — all active for KDS.
"""
from datetime import datetime
from extensions import db
from app.models import OrderItem, KdsStation, KdsLog, MenuItem, Order, RestaurantTable
from app.models.menu_inventory import OrderItemModifier

from sqlalchemy.orm import joinedload

# Statuses that should appear on the KDS (not yet served or cancelled)
KDS_ACTIVE_STATUSES = ('kitchen', 'preparing', 'ready')


def route_to_station(order_item: OrderItem) -> KdsLog:
    """Routes an order item to the appropriate KDS station and logs displayed_at."""
    menu_item = db.session.get(MenuItem, order_item.item_id)
    if not menu_item:
        raise ValueError("Menu item not found")

    order = db.session.get(Order, order_item.order_id)
    station = KdsStation.query.filter_by(
        branch_id=order.branch_id, is_active=1
    ).first()

    try:
        log = KdsLog(
            order_item_id=order_item.order_item_id,
            station_id=station.station_id if station else None,
            displayed_at=datetime.utcnow()
        )
        db.session.add(log)
        db.session.commit()
        return log
    except Exception:
        db.session.rollback()
        raise


def get_active_tickets(branch_id: int, station_id: int = None) -> list:
    """Returns active kitchen tickets (kitchen/preparing/ready) using a single joined query.
    Loads everything needed in one query with joinedload.
    No lazy-loading allowed on this function.
    """
    query = db.session.query(OrderItem)\
        .options(
            joinedload(OrderItem.order).joinedload(Order.table),
            joinedload(OrderItem.menu_item),
            joinedload(OrderItem.applied_modifiers).joinedload(OrderItemModifier.modifier)
        )\
        .join(Order)\
        .filter(
            Order.branch_id == branch_id,
            OrderItem.status.in_(KDS_ACTIVE_STATUSES)
        )

    if station_id:
        query = query.join(KdsLog, OrderItem.order_item_id == KdsLog.order_item_id)\
            .filter(KdsLog.station_id == station_id)

    results = query.order_by(OrderItem.sent_at.asc().nullslast()).limit(200).all()
    tickets = []
    for item in results:
        elapsed = 0
        if item.sent_at:
            elapsed = int((datetime.utcnow() - item.sent_at).total_seconds() / 60)

        tickets.append({
            'order': item.order,
            'table': item.order.table if item.order else None,
            'item': item,
            'seat_number': item.seat_number,
            'modifiers': [m.to_dict() for m in item.applied_modifiers] if item.applied_modifiers else [],
            'elapsed_minutes': elapsed,
            # Serialisable fields for JSON API
            'item_id': item.order_item_id,
            'order_id': item.order_id,
            'item_name': item.menu_item.name if item.menu_item else '',
            'quantity': item.quantity,
            'notes': item.notes or '',
            'status': item.status,
            'table_number': item.order.table.table_number if item.order and item.order.table else None,
            'order_type': item.order.order_type if item.order else None,
            'elapsed_min': elapsed,
        })
    return tickets


def mark_ticket_preparing(order_item_id: int) -> OrderItem:
    """Marks a kitchen ticket as 'preparing' — kitchen has started working on it."""
    from app.services.order_service import update_item_status
    return update_item_status(order_item_id, 'preparing')


def mark_ticket_ready(order_item_id: int) -> OrderItem:
    """Marks a kitchen ticket as 'ready' — food is plated and waiting for runner."""
    from app.services.order_service import update_item_status
    return update_item_status(order_item_id, 'ready')


def mark_ticket_served(order_item_id: int) -> OrderItem:
    """Marks a kitchen ticket as 'served' via order_service state machine."""
    from app.services.order_service import update_item_status
    return update_item_status(order_item_id, 'served')


def get_timing_warnings(branch_id: int, warning_minutes: int = 15) -> list:
    """Returns tickets that have been in the kitchen for over `warning_minutes`."""
    tickets = get_active_tickets(branch_id)
    return [t for t in tickets if t['elapsed_minutes'] > warning_minutes]


def get_ticket_summary(branch_id: int, station_id: int = None) -> list:
    """Returns list of active ticket dicts (id, status) for KDS diff check.
    Used by the DOM-patch JS to detect new, removed, or changed tickets.
    Optionally scoped to a specific station.
    """
    query = db.session.query(OrderItem.order_item_id, OrderItem.status)\
        .join(Order)\
        .filter(
            Order.branch_id == branch_id,
            OrderItem.status.in_(KDS_ACTIVE_STATUSES)
        )

    if station_id:
        query = query.join(KdsLog, OrderItem.order_item_id == KdsLog.order_item_id)\
            .filter(KdsLog.station_id == station_id)

    results = query.all()
    return [{"id": r.order_item_id, "status": r.status} for r in results]


def get_prep_time_stats(branch_id: int, limit: int = 100) -> dict:
    """Returns average prep time per menu item using KdsLog.mitigation_time_minutes.
    Only counts completed (served) tickets with a recorded prep time.
    """
    rows = db.session.query(
        MenuItem.name,
        db.func.avg(KdsLog.mitigation_time_minutes).label('avg_minutes'),
        db.func.count(KdsLog.kds_log_id).label('ticket_count')
    )\
    .join(OrderItem, KdsLog.order_item_id == OrderItem.order_item_id)\
    .join(Order, OrderItem.order_id == Order.order_id)\
    .join(MenuItem, OrderItem.item_id == MenuItem.item_id)\
    .filter(
        Order.branch_id == branch_id,
        OrderItem.status == 'served',
        KdsLog.mitigation_time_minutes.isnot(None)
    )\
    .group_by(MenuItem.name)\
    .order_by(db.func.avg(KdsLog.mitigation_time_minutes).desc())\
    .limit(limit)\
    .all()

    return {
        'items': [
            {
                'item_name': r.name,
                'avg_prep_minutes': round(float(r.avg_minutes), 1),
                'ticket_count': r.ticket_count,
            }
            for r in rows
        ]
    }
