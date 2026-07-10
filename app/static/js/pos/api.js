// api.js
import { config } from './state.js';

/**
 * Creates a new POS order.
 */
export function apiCreateOrder(tableId, orderType) {
    return fetch('/pos/api/orders', {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json',
            'X-CSRFToken': config.CSRF_TOKEN
        },
        body: JSON.stringify({
            table_id: tableId,
            order_type: orderType,
            pax: 1,
            notes: ""
        })
    }).then(r => r.json());
}

/**
 * Loads the active order for a given table.
 */
export function apiLoadActiveOrder(tableId) {
    return fetch(`/pos/api/tables/${tableId}/active-order`).then(r => r.json());
}

/**
 * Fetches order items directly by order ID.
 */
export function apiFetchOrderItemsDirect(orderId) {
    return fetch(`/pos/api/orders/${orderId}/details`).then(r => r.json());
}

/**
 * Sends pending items to the kitchen.
 */
export function apiSendToKitchen(orderId, orderItemIds) {
    return fetch(`/pos/api/orders/${orderId}/send-kitchen`, {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json',
            'X-CSRFToken': config.CSRF_TOKEN
        },
        body: JSON.stringify({ order_item_ids: orderItemIds })
    }).then(r => r.json());
}

/**
 * Processes payment for an order.
 */
export function apiPayOrder(orderId, paymentPayload) {
    return fetch(`/pos/api/orders/${orderId}/pay`, {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json',
            'X-CSRFToken': config.CSRF_TOKEN
        },
        body: JSON.stringify(paymentPayload)
    }).then(r => r.json());
}
