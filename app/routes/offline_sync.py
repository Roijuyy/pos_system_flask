from flask import Blueprint, request
from flask_login import login_required, current_user
from app.models import OfflineSyncLog, Order, OrderItem, Payment, RestaurantTable, KdsStation, KdsLog, Employee
from extensions import db
from app.utils.response import success_response, error_response
import json
import uuid as uuid_module
from datetime import datetime

offline_sync_bp = Blueprint('offline_sync', __name__, url_prefix='/sync')

def parse_iso_datetime(dt_str):
    if not dt_str:
        return None
    try:
        if dt_str.endswith('Z'):
            dt_str = dt_str[:-1] + '+00:00'
        return datetime.fromisoformat(dt_str)
    except Exception:
        return None

def validate_payload(data):
    if not isinstance(data, dict):
        return False, "Payload must be a JSON object"
        
    order_data = data.get('order')
    if not isinstance(order_data, dict):
        return False, "payload.order is required and must be a JSON object"
        
    required_order_fields = ['employee_id', 'order_type', 'status', 'items']
    for f in required_order_fields:
        if f not in order_data:
            return False, f"payload.order.{f} is required"
            
    if not isinstance(order_data['items'], list):
        return False, "payload.order.items must be a list"
        
    if not order_data['items']:
        return False, "payload.order.items cannot be empty"
        
    for idx, item in enumerate(order_data['items']):
        required_item_fields = ['item_id', 'quantity', 'unit_price_cents', 'status']
        for f in required_item_fields:
            if f not in item:
                return False, f"payload.order.items[{idx}].{f} is required"
                
    payments_data = order_data.get('payments', [])
    if not isinstance(payments_data, list):
        return False, "payload.order.payments must be a list"
        
    for idx, payment in enumerate(payments_data):
        required_payment_fields = ['employee_id', 'method', 'amount_cents']
        for f in required_payment_fields:
            if f not in payment:
                return False, f"payload.order.payments[{idx}].{f} is required"
                
    return True, None

@offline_sync_bp.route('/orders', methods=['POST'])
@login_required
def sync_orders():
    """Syncs offline orders, checking for duplicate client_uuid.
    Replays the payload into real orders, items, and payments.
    """
    if not request.is_json:
        return error_response("Request body must be JSON", 400)
    data = request.json
    if data is None:
        return error_response("Request body must be JSON", 400)

    uuid = data.get('client_uuid')
    if not uuid:
        return error_response("client_uuid is required", 422)

    # Validate UUID4 format
    try:
        uuid_module.UUID(uuid, version=4)
    except (ValueError, AttributeError):
        return error_response("client_uuid must be a valid UUID4", 422)

    # Check for existing sync log
    existing = OfflineSyncLog.query.filter_by(client_uuid=uuid).first()
    if existing and existing.sync_status == 'synced':
        return success_response({"status": "duplicate", "message": "Already synced"})

    # Validate payload structure
    is_valid, err_msg = validate_payload(data)
    if not is_valid:
        try:
            if not existing:
                log_entry = OfflineSyncLog(
                    branch_id=current_user.branch_id,
                    client_uuid=uuid,
                    payload_json=json.dumps(data),
                    sync_status='failed'
                )
                db.session.add(log_entry)
            else:
                existing.payload_json = json.dumps(data)
                existing.sync_status = 'failed'
            db.session.commit()
        except Exception:
            db.session.rollback()
        return error_response(err_msg, 422)

    # Create or update pending sync log entry before replay
    if not existing:
        log_entry = OfflineSyncLog(
            branch_id=current_user.branch_id,
            client_uuid=uuid,
            payload_json=json.dumps(data),
            sync_status='pending'
        )
        db.session.add(log_entry)
        db.session.commit()
    else:
        log_entry = existing
        log_entry.payload_json = json.dumps(data)
        log_entry.sync_status = 'pending'
        db.session.commit()

    try:
        order_data = data['order']
        
        # Branch validation of employee
        employee = db.session.get(Employee, order_data['employee_id'])
        if not employee or employee.branch_id != current_user.branch_id:
            raise ValueError("Invalid employee for this branch")
            
        # Branch validation of table
        table_id = order_data.get('table_id')
        if table_id:
            table = db.session.get(RestaurantTable, table_id)
            if not table or table.branch_id != current_user.branch_id:
                raise ValueError("Invalid table for this branch")
        else:
            table = None

        opened_at = parse_iso_datetime(order_data.get('opened_at')) or datetime.utcnow()
        closed_at = parse_iso_datetime(order_data.get('closed_at'))

        # Create the Order
        order = Order(
            branch_id=current_user.branch_id,
            table_id=table_id,
            employee_id=order_data['employee_id'],
            order_type=order_data['order_type'],
            status=order_data['status'],
            pax=order_data.get('pax', 1),
            discount_cents=order_data.get('discount_cents', 0),
            notes=order_data.get('notes'),
            seat_count=order_data.get('seat_count', 1),
            customer_id=order_data.get('customer_id'),
            opened_at=opened_at,
            closed_at=closed_at
        )
        db.session.add(order)
        db.session.flush()

        # Replay OrderItems
        kds_station = KdsStation.query.filter_by(branch_id=current_user.branch_id, is_active=1).first()
        station_id = kds_station.station_id if kds_station else None

        for item_data in order_data['items']:
            sent_at = parse_iso_datetime(item_data.get('sent_at'))
            started_at = parse_iso_datetime(item_data.get('started_at'))
            ready_at = parse_iso_datetime(item_data.get('ready_at'))
            served_at = parse_iso_datetime(item_data.get('served_at'))

            order_item = OrderItem(
                order_id=order.order_id,
                item_id=item_data['item_id'],
                quantity=item_data['quantity'],
                unit_price_cents=item_data['unit_price_cents'],
                discount_cents=item_data.get('discount_cents', 0),
                notes=item_data.get('notes'),
                seat_number=item_data.get('seat_number'),
                status=item_data['status'],
                sent_at=sent_at,
                started_at=started_at,
                ready_at=ready_at,
                served_at=served_at
            )
            db.session.add(order_item)
            db.session.flush()

            # Route/log active KDS states or sent state
            if order_item.status in ('kitchen', 'preparing', 'ready', 'served') or sent_at:
                displayed_at = sent_at or opened_at
                log = KdsLog(
                    order_item_id=order_item.order_item_id,
                    station_id=station_id,
                    displayed_at=displayed_at
                )
                if order_item.status == 'served' and served_at:
                    log.mitigation_time_minutes = max(0, int((served_at - displayed_at).total_seconds() / 60))
                db.session.add(log)

        # Replay Payments
        payments_data = order_data.get('payments', [])
        for pay_data in payments_data:
            # Validate payment employee branch
            p_emp = db.session.get(Employee, pay_data['employee_id'])
            if not p_emp or p_emp.branch_id != current_user.branch_id:
                raise ValueError("Invalid employee for payment on this branch")

            paid_at = parse_iso_datetime(pay_data.get('paid_at')) or datetime.utcnow()
            payment = Payment(
                order_id=order.order_id,
                employee_id=pay_data['employee_id'],
                method=pay_data['method'],
                amount_cents=pay_data['amount_cents'],
                tendered_cents=pay_data.get('tendered_cents'),
                change_cents=pay_data.get('change_cents', 0),
                reference_no=pay_data.get('reference_no'),
                paid_at=paid_at,
                is_voided=pay_data.get('is_voided', 0)
            )
            db.session.add(payment)

        db.session.flush()

        # Update table status if dine_in order
        if table:
            if order.status == 'paid':
                table.status = 'cleaning'
            elif order.status in ('open', 'confirmed', 'served'):
                table.status = 'occupied'

        # Deduct inventory if order is paid
        if order.status == 'paid':
            from app.services.inventory_service import deduct_for_items
            active_items = [item for item in order.items if item.status != 'cancelled']
            deduct_for_items(active_items)
            order.ingredient_cost_cents = sum(item.ingredient_cost_cents or 0 for item in active_items)

        # Mark sync log as successfully synced
        log_entry.sync_status = 'synced'
        log_entry.synced_at = datetime.utcnow()
        db.session.commit()

        return success_response({"status": "synced", "order_id": order.order_id})

    except Exception as e:
        db.session.rollback()
        try:
            log_entry.sync_status = 'failed'
            db.session.commit()
        except Exception:
            db.session.rollback()
        return error_response(str(e))


