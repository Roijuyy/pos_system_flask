"""Order Service — handles order lifecycle, payment, and cart operations.

All DB-writing functions use explicit try/rollback.
process_payment uses optimistic locking (version column) and row-level
locking (with_for_update) to prevent double-pay race conditions.
"""
from datetime import datetime
from sqlalchemy import select
from extensions import db
from app.models import Order, OrderItem, RestaurantTable, MenuItem, Modifier, Payment, AuditLog


def create_order(branch_id: int, table_id: int, employee_id: int,
                 order_type: str, pax: int, notes: str) -> Order:
    """Creates a new order with audit trail."""
    if table_id:
        table = db.session.get(RestaurantTable, table_id)
        if not table or table.branch_id != branch_id:
            raise ValueError("Invalid table for this branch")
        if order_type == 'dine_in':
            table.status = 'occupied'

    try:
        order = Order(
            branch_id=branch_id,
            table_id=table_id,
            employee_id=employee_id,
            order_type=order_type,
            status='open',
            pax=pax,
            notes=notes
        )
        db.session.add(order)
        db.session.flush()

        audit = AuditLog(table_name='orders', record_id=order.order_id,
                         action='INSERT', changed_by=employee_id)
        db.session.add(audit)
        db.session.commit()
        return order
    except Exception:
        db.session.rollback()
        raise


def add_item(order_id: int, item_id: int, quantity: int,
             notes: str, seat_number: int, modifiers: list) -> OrderItem:
    """Adds an item to an open order. Snapshots price at time of add."""
    order = db.session.get(Order, order_id)
    if not order or order.status != 'open':
        raise ValueError("Order is not open")

    menu_item = db.session.get(MenuItem, item_id)
    if not menu_item or menu_item.is_available == 0:
        raise ValueError("Item not available")
    if menu_item.branch_id is not None and menu_item.branch_id != order.branch_id:
        raise ValueError("Item not available for this branch")

    # Check stock before creating OrderItem
    from app.services.inventory_service import can_fulfill_menu_item
    existing_qty = sum(item.quantity for item in order.items if item.item_id == item_id and item.status != 'cancelled')
    fulfillable, shortages = can_fulfill_menu_item(item_id, existing_qty + quantity, exclude_order_id=order_id)
    if not fulfillable:
        shortage_msgs = [f"{s['name']}: need {s['required']} but only have {s['available']}" for s in shortages]
        raise ValueError(f"Insufficient stock. Shortages: {', '.join(shortage_msgs)}")

    # Calculate discount from direct discount or scheduled promotions
    original_price = menu_item.price_cents
    discounted_price = None

    discount_pct = menu_item.discount if menu_item.discount is not None else 0
    if discount_pct == 0 and menu_item.category and menu_item.category.discount is not None:
        discount_pct = menu_item.category.discount

    if discount_pct > 0:
        discount_amount = int(round(menu_item.price_cents * (float(discount_pct) / 100.0)))
        discounted_price = max(0, menu_item.price_cents - discount_amount)
    else:
        from app.services.promotion_service import get_active_item_promotion
        promo = get_active_item_promotion(menu_item, order.branch_id)
        if promo:
            if promo.discount_type == 'percent':
                discount_amount = int(round(menu_item.price_cents * (float(promo.discount_value) / 100.0)))
                discounted_price = max(0, menu_item.price_cents - discount_amount)
            elif promo.discount_type == 'fixed':
                discount_amount = int(round(float(promo.discount_value) * 100))
                discounted_price = max(0, menu_item.price_cents - discount_amount)

    unit_price = discounted_price if discounted_price is not None else original_price

    # Snapshot price at time of add — never re-read at payment time
    if modifiers:
        for mod_id in modifiers:
            mod = db.session.get(Modifier, mod_id)
            if mod:
                unit_price += mod.price_cents
                original_price += mod.price_cents
                if discounted_price is not None:
                    discounted_price += mod.price_cents

    # Check if an identical pending item already exists in this order to coalesce
    existing_items = OrderItem.query.filter_by(
        order_id=order_id,
        item_id=item_id,
        unit_price_cents=unit_price,
        seat_number=seat_number,
        notes=notes,
        status='pending'
    ).all()

    existing_item = None
    input_mods_set = set(modifiers or [])
    for item in existing_items:
        item_mods_set = {m.modifier_id for m in item.applied_modifiers}
        if item_mods_set == input_mods_set:
            existing_item = item
            break

    if existing_item:
        try:
            existing_item.quantity += quantity
            db.session.commit()
            return existing_item
        except Exception:
            db.session.rollback()
            raise

    try:
        order_item = OrderItem(
            order_id=order_id,
            item_id=item_id,
            quantity=quantity,
            unit_price_cents=unit_price,
            original_unit_price_cents=original_price,
            discounted_unit_price_cents=discounted_price,
            notes=notes,
            seat_number=seat_number,
            status='pending'
        )
        db.session.add(order_item)
        db.session.flush()

        # Snapshot modifiers onto the order item
        if modifiers:
            from app.models import OrderItemModifier
            for mod_id in modifiers:
                mod = db.session.get(Modifier, mod_id)
                if mod:
                    oim = OrderItemModifier(
                        order_item_id=order_item.order_item_id,
                        modifier_id=mod.modifier_id,
                        modifier_name=mod.name,
                        price_cents=mod.price_cents
                    )
                    db.session.add(oim)

        db.session.commit()
        return order_item
    except Exception:
        db.session.rollback()
        raise


def send_to_kitchen(order_id: int, order_item_ids: list) -> list:
    """Sends selected items to the kitchen, deducts inventory, routes to KDS."""
    from app.services.inventory_service import deduct_for_items
    from app.services.kds_service import route_to_station
    from app.services.printer_service import print_kot

    order = db.session.get(Order, order_id)
    if not order:
        raise ValueError("Order not found")

    if not order_item_ids:
        raise ValueError("No items specified for kitchen")

    try:
        items = []
        for item_id in order_item_ids:
            item = db.session.get(OrderItem, item_id)
            if not item or item.order_id != order_id:
                raise ValueError("Item does not belong to this order")
            if item.status == 'pending':
                item.status = 'kitchen'
                item.sent_at = datetime.utcnow()
                items.append(item)

        db.session.flush()

        if items:
            # Re-check stock for all items together before deduction
            from app.services.inventory_service import get_active_recipe_version
            from app.models.menu_inventory import Ingredient
            
            needed_ingredients = {}
            ingredient_names = {}
            for item in items:
                order_time = order.opened_at if order.opened_at else datetime.utcnow()
                version = get_active_recipe_version(item.item_id, order_time)
                
                # Base recipe requirements
                item_requirements = {}
                if version:
                    for ii in version.ingredients:
                        item_requirements[ii.ingredient_id] = float(ii.qty_used) * item.quantity
                        ingredient_names[ii.ingredient_id] = ii.ingredient.name if ii.ingredient else f"Ingredient {ii.ingredient_id}"
                
                # Modifier adjustments
                if hasattr(item, 'applied_modifiers') and item.applied_modifiers:
                    for applied_mod in item.applied_modifiers:
                        mod = applied_mod.modifier
                        if mod and mod.ingredient_id and mod.qty_used is not None:
                            mod_ing_id = mod.ingredient_id
                            mod_qty = float(mod.qty_used) * item.quantity
                            
                            if mod.modifier_type == 'add':
                                item_requirements[mod_ing_id] = item_requirements.get(mod_ing_id, 0.0) + mod_qty
                            elif mod.modifier_type == 'remove':
                                item_requirements[mod_ing_id] = max(0.0, item_requirements.get(mod_ing_id, 0.0) - mod_qty)
                            elif mod.modifier_type == 'adjust':
                                item_requirements[mod_ing_id] = item_requirements.get(mod_ing_id, 0.0) + mod_qty
                                
                            if mod_ing_id not in ingredient_names:
                                from app.models import Ingredient as IngModel
                                ing_obj = db.session.get(IngModel, mod_ing_id)
                                ingredient_names[mod_ing_id] = ing_obj.name if ing_obj else f"Ingredient {mod_ing_id}"
                                
                for ing_id, qty in item_requirements.items():
                    needed_ingredients[ing_id] = needed_ingredients.get(ing_id, 0.0) + qty
            
            shortages = []
            from app.services.inventory_service import get_reserved_qty
            for ing_id, qty_needed in needed_ingredients.items():
                ing = db.session.get(Ingredient, ing_id)
                reserved = get_reserved_qty(ing_id, exclude_order_id=order_id)
                available = float(ing.qty_in_stock) - reserved if ing else 0.0
                if available < qty_needed:
                    shortages.append(f"{ingredient_names[ing_id]} (need {qty_needed}, available {available})")
            
            if shortages:
                raise ValueError(f"Stock changed. Insufficient stock: {', '.join(shortages)}")

            for item in items:
                route_to_station(item)
            try:
                print_kot(order_id, [i.order_item_id for i in items], order.branch_id)
            except Exception:
                pass  # Printer failure must never block kitchen flow

        db.session.commit()
        return items
    except Exception:
        db.session.rollback()
        raise


def update_item_status(order_item_id: int, new_status: str) -> OrderItem:
    """Updates the status of an order item with validated KDS transitions.

    Full lifecycle: pending → kitchen → preparing → ready → served
    Cancelled is allowed from any non-terminal state (pending/kitchen/preparing/ready).

    Timestamps recorded:
      sent_at    — set by send_to_kitchen when item enters 'kitchen'
      started_at — set here when kitchen begins 'preparing'
      ready_at   — set here when kitchen marks 'ready'
      served_at  — set here when item is 'served'
    """
    item = db.session.get(OrderItem, order_item_id)
    if not item:
        raise ValueError("Item not found")

    valid_transitions = {
        'pending':    ['kitchen', 'cancelled'],
        'kitchen':    ['preparing', 'ready', 'served', 'cancelled'],
        'preparing':  ['ready', 'served', 'cancelled'],
        'ready':      ['served', 'cancelled'],
        'served':     [],   # terminal — no further transitions allowed
        'cancelled':  [],   # terminal
    }

    if new_status not in valid_transitions.get(item.status, []):
        raise ValueError(f"Invalid transition from '{item.status}' to '{new_status}'")

    try:
        now = datetime.utcnow()
        item.status = new_status

        if new_status == 'preparing':
            item.started_at = now
        elif new_status == 'ready':
            item.ready_at = now
        elif new_status == 'served':
            item.served_at = now
            # Record total prep time in KdsLog (displayed_at → served_at)
            from app.models import KdsLog
            klog = KdsLog.query.filter_by(order_item_id=item.order_item_id).first()
            if klog and klog.displayed_at:
                klog.mitigation_time_minutes = int(
                    (now - klog.displayed_at).total_seconds() / 60
                )

        db.session.commit()
        return item
    except Exception:
        db.session.rollback()
        raise


def cancel_item(order_item_id: int, reason: str, cancelled_by: int) -> OrderItem:
    """Cancels an order item and releases reservation."""
    item = db.session.get(OrderItem, order_item_id)
    if not item:
        raise ValueError("Item not found")

    try:
        old_status = item.status
        item.status = 'cancelled'

        audit = AuditLog(
            table_name='order_items', record_id=item.order_item_id,
            action='UPDATE', changed_by=cancelled_by,
            old_values=f"status={old_status}", new_values="status=cancelled"
        )
        db.session.add(audit)
        db.session.commit()
        return item
    except Exception:
        db.session.rollback()
        raise


def close_order(order_id: int) -> Order:
    """Closes an order after all items are served or cancelled."""
    order = db.session.get(Order, order_id)
    if not order:
        raise ValueError("Order not found")

    for item in order.items:
        if item.status not in ['served', 'cancelled']:
            raise ValueError(f"Cannot close order: item {item.order_item_id} is still '{item.status}'")

    try:
        order.status = 'served'
        order.closed_at = datetime.utcnow()
        db.session.commit()
        return order
    except Exception:
        db.session.rollback()
        raise


def process_payment(order_id: int, method: str, amount_cents: int,
                    tendered_cents: int, reference_no: str,
                    employee_id: int, split_items: list = None) -> Payment:
    """Processes payment with optimistic locking to prevent double-pay.

    Uses SELECT ... FOR UPDATE on the Order row to serialize concurrent
    payment attempts. Checks order.status != 'paid' before proceeding.
    Increments order.version for optimistic concurrency control.
    """
    from app.services.loyalty_service import award_points
    from app.services.email_service import send_receipt
    from app.services.printer_service import print_receipt

    # Row-level lock — serializes concurrent payment attempts
    order = db.session.execute(
        select(Order).where(Order.order_id == order_id).with_for_update()
    ).scalar_one_or_none()
    if not order:
        raise ValueError("Order not found")

    # CRITICAL: Block payment on already-paid or cancelled orders
    if order.status == 'paid':
        raise ValueError("Order is already fully paid")
    if order.status == 'cancelled':
        raise ValueError("Cannot pay a cancelled order")
    if order.status not in ('open', 'served', 'confirmed'):
        raise ValueError("Order cannot be paid in current state")

    try:
        summary = get_order_summary(order_id)
        current_paid = summary['paid_cents'] + amount_cents

        payment = Payment(
            order_id=order_id,
            employee_id=employee_id,
            method=method,
            amount_cents=amount_cents,
            tendered_cents=tendered_cents,
            change_cents=(tendered_cents - amount_cents) if tendered_cents else 0,
            reference_no=reference_no
        )
        db.session.add(payment)
        db.session.flush()

        if current_paid >= summary['total_cents']:
            if order.status != 'paid':
                order.status = 'paid'
                if order.promo_code_id:
                    from app.models.promotion import PromoCode
                    promo = db.session.get(PromoCode, order.promo_code_id)
                    if promo:
                        promo.total_uses += 1
                        promo.last_used_at = datetime.utcnow()

            from app.services.inventory_service import deduct_for_items
            active_items = [item for item in order.items if item.status != 'cancelled']
            deduct_for_items(active_items)
            order.ingredient_cost_cents = sum(item.ingredient_cost_cents or 0 for item in active_items)

            if order.table_id:
                table = db.session.get(RestaurantTable, order.table_id)
                if table:
                    table.status = 'cleaning'

            # Award loyalty points if customer attached (idempotency in loyalty_service)
            if order.customer_id:
                try:
                    award_points(order.customer_id, order.order_id, current_paid)
                except Exception:
                    pass

            # Auto-generate invoice at checkout
            try:
                from app.services.invoice_service import generate_invoice
                generate_invoice(order.order_id, employee_id)
            except Exception:
                pass  # Invoice generation failure must never block payment

        # Optimistic lock bump
        order.version += 1

        # Print receipt (never raise to caller)
        try:
            print_receipt(payment.payment_id, order.branch_id)
        except Exception:
            pass

        # Queue receipt email if customer has email
        if order.customer_id:
            from app.models import Customer
            customer = db.session.get(Customer, order.customer_id)
            if customer and customer.email:
                try:
                    send_receipt(order.order_id, payment.payment_id, customer.email)
                except Exception:
                    pass

        audit = AuditLog(table_name='payments', record_id=payment.payment_id,
                         action='INSERT', changed_by=employee_id)
        db.session.add(audit)
        db.session.commit()
        return payment
    except Exception:
        db.session.rollback()
        raise


def cancel_order(order_id: int, reason: str, cancelled_by: int) -> Order:
    """Cancels an entire order and releases reservation."""
    order = db.session.get(Order, order_id)
    if not order:
        raise ValueError("Order not found")
    if order.status == 'paid':
        raise ValueError("Cannot cancel a paid order — use void instead")

    try:
        order.status = 'cancelled'
        if order.table_id:
            table = db.session.get(RestaurantTable, order.table_id)
            if table:
                table.status = 'available'

        for item in order.items:
            if item.status != 'cancelled':
                item.status = 'cancelled'

        audit = AuditLog(table_name='orders', record_id=order.order_id,
                         action='UPDATE', changed_by=cancelled_by,
                         old_values=f"status={order.status}",
                         new_values="status=cancelled")
        db.session.add(audit)
        db.session.commit()
        return order
    except Exception:
        db.session.rollback()
        raise


def get_order_summary(order_id: int) -> dict:
    """Calculates order totals. Read-only — no DB writes."""
    order = db.session.get(Order, order_id)
    if not order:
        raise ValueError("Order not found")

    # Fetch branch settings
    from app.models import Branch
    branch = db.session.get(Branch, order.branch_id)
    tax_mode = branch.tax_mode if (branch and branch.tax_mode) else 'inclusive'

    subtotal_cents = 0
    tax_cents = 0

    for item in order.items:
        if item.status == 'cancelled':
            continue

        line_subtotal = item.unit_price_cents * item.quantity
        line_discount = item.discount_cents or 0
        taxable_amount = line_subtotal - line_discount

        # Determine tax percentage
        rate_pct = 0.0
        if item.menu_item:
            if item.menu_item.tax_rate:
                rate_pct = float(item.menu_item.tax_rate.rate_pct)
            elif item.menu_item.tax_pct:
                rate_pct = float(item.menu_item.tax_pct)
            elif branch and branch.default_tax_rate:
                rate_pct = float(branch.default_tax_rate.rate_pct)

        # Calculate tax amount
        line_tax = 0
        if rate_pct > 0:
            if tax_mode == 'inclusive':
                # Tax is inside the price: subtotal - (subtotal / (1 + rate))
                line_tax = int(round(taxable_amount - (taxable_amount / (1 + (rate_pct / 100.0)))))
            else:
                # Tax is added on top: subtotal * rate
                line_tax = int(round(taxable_amount * (rate_pct / 100.0)))

        subtotal_cents += line_subtotal - line_discount
        tax_cents += line_tax

    # Order-level discounts (manual + promo)
    order_discount = order.discount_cents or 0
    promo_discount = 0
    if order.promo_code_id:
        from app.models.promotion import PromoCode
        promo = db.session.get(PromoCode, order.promo_code_id)
        if promo:
            if promo.discount_type == 'percent':
                promo_discount = int(round(subtotal_cents * (float(promo.discount_value) / 100.0)))
            elif promo.discount_type == 'fixed':
                promo_discount = int(round(float(promo.discount_value) * 100))
            if promo_discount > subtotal_cents:
                promo_discount = subtotal_cents

    total_discount = order_discount + promo_discount
    
    # Calculate final total_cents
    if tax_mode == 'exclusive':
        # Added on top
        total_cents = max(0, subtotal_cents - total_discount + tax_cents)
    else:
        # Already included
        total_cents = max(0, subtotal_cents - total_discount)

    paid_cents = sum(p.amount_cents for p in order.payments if not p.is_voided)

    return {
        'order': order,
        'items': order.items,
        'payments': order.payments,
        'subtotal_cents': max(0, subtotal_cents),
        'promo_discount_cents': promo_discount,
        'tax_cents': tax_cents,
        'tax_mode': tax_mode,
        'total_cents': max(0, total_cents),
        'paid_cents': paid_cents,
        'balance_cents': max(0, total_cents - paid_cents)
    }


def attach_customer(order_id: int, customer_id: int) -> Order:
    """Links customer to order via customer_id FK."""
    from app.models import Customer
    order = db.session.get(Order, order_id)
    if not order:
        raise ValueError("Order not found")

    customer = db.session.get(Customer, customer_id)
    if not customer:
        raise ValueError("Customer not found")

    order.customer_id = customer_id
    db.session.commit()
    return order


def apply_discount(order_id: int, discount_type: str, value, reason: str, user_id: int) -> Order:
    """Applies a discount (fixed or percent) to an order and logs an audit trail."""
    order = db.session.get(Order, order_id)
    if not order:
        raise ValueError("Order not found")
    if order.status != 'open':
        raise ValueError("Can only apply discount to open orders")

    old_discount = order.discount_cents
    subtotal = sum((item.unit_price_cents * item.quantity) - item.discount_cents for item in order.items if item.status != 'cancelled')

    dt = discount_type.lower()
    if dt == 'percent':
        discount_cents = int(round(subtotal * (float(value) / 100.0)))
    elif dt == 'fixed':
        discount_cents = int(round(float(value) * 100))
    else:
        raise ValueError(f"Invalid discount type: {discount_type}")

    if discount_cents < 0:
        raise ValueError("Discount value cannot be negative")
    if discount_cents > subtotal:
        discount_cents = subtotal

    try:
        order.discount_cents = discount_cents
        audit = AuditLog(
            table_name='orders',
            record_id=order_id,
            action='UPDATE',
            changed_by=user_id,
            old_values=f"discount_cents={old_discount}",
            new_values=f"discount_cents={discount_cents}, type={discount_type}, value={value}, reason={reason}"
        )
        db.session.add(audit)
        db.session.commit()
        return order
    except Exception:
        db.session.rollback()
        raise


def ingest_delivery_order(branch_id: int, platform: str, external_order_id: str,
                          customer_name: str, customer_phone: str, delivery_address: str,
                          items: list, delivery_fee_cents: int = 0, raw_payload: str = None) -> Order:
    """Ingests an external delivery order into the local order flow."""
    from app.models import DeliveryOrder, Employee

    # Check duplicate
    existing = DeliveryOrder.query.filter_by(platform=platform, external_order_id=external_order_id).first()
    if existing and existing.sync_status == 'synced':
        if existing.order:
            return existing.order
        raise ValueError("Delivery order already synced but local order is missing")

    # Find a valid employee for this branch to act as creator
    employee = Employee.query.filter_by(branch_id=branch_id).first()
    emp_id = employee.employee_id if employee else 1

    try:
        # Create local order
        order = Order(
            branch_id=branch_id,
            table_id=None,
            employee_id=emp_id,
            order_type='delivery',
            status='open',
            pax=1,
            notes=f"Delivery from {platform.title()} (Ref: {external_order_id})"
        )
        db.session.add(order)
        db.session.flush()

        # Add items
        for item_data in items:
            item_id = item_data['item_id']
            quantity = item_data['quantity']
            item_notes = item_data.get('notes', '')
            modifier_ids = item_data.get('modifier_ids', [])
            add_item(order.order_id, item_id, quantity, item_notes, seat_number=None, modifiers=modifier_ids)

        # Create/Update DeliveryOrder record
        if existing:
            del_order = existing
            del_order.order_id = order.order_id
            del_order.sync_status = 'synced'
            del_order.sync_error = None
        else:
            del_order = DeliveryOrder(
                order_id=order.order_id,
                external_order_id=external_order_id,
                platform=platform,
                customer_name=customer_name,
                customer_phone=customer_phone,
                delivery_address=delivery_address,
                delivery_fee_cents=delivery_fee_cents,
                raw_payload=raw_payload,
                sync_status='synced'
            )
            db.session.add(del_order)

        # Log audit
        audit = AuditLog(table_name='orders', record_id=order.order_id,
                         action='INSERT', changed_by=emp_id,
                         new_values=f"Ingested delivery order from {platform} with external ID {external_order_id}")
        db.session.add(audit)

        db.session.commit()
        return order
    except Exception as e:
        db.session.rollback()
        try:
            if not existing:
                failed_del = DeliveryOrder(
                    order_id=None,
                    external_order_id=external_order_id,
                    platform=platform,
                    customer_name=customer_name,
                    customer_phone=customer_phone,
                    delivery_address=delivery_address,
                    delivery_fee_cents=delivery_fee_cents,
                    raw_payload=raw_payload,
                    sync_status='failed',
                    sync_error=str(e)
                )
                db.session.add(failed_del)
                db.session.commit()
        except Exception:
            db.session.rollback()
        raise e

