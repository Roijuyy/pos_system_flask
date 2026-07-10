import { state, POS_STATE, config } from './state.js';
import { createOrder } from './index.js'; // Might need to export createOrder from index.js for now

export function startCartTimer() {
        if (state.timerInterval) clearInterval(state.timerInterval);
        const timerSpan = document.getElementById('cartMetaTimer');
        if (!timerSpan) return;

        timerSpan.innerText = '--:--';
        timerSpan.style.color = '';
        timerSpan.className = 'text-secondary font-monospace';
    }

export function renderEmptyTableCart() {
        if (state.timerInterval) clearInterval(state.timerInterval);
        const timerSpan = document.getElementById('cartMetaTimer');
        if (timerSpan) {
            timerSpan.innerText = '--:--';
            timerSpan.style.color = '';
            timerSpan.className = 'text-secondary font-monospace';
        }
        const paxSpan = document.getElementById('cartMetaPax');
        if (paxSpan) paxSpan.innerText = '--';

        document.getElementById('cartTitle').innerText = `Table ${state.activeTableNumber}`;
        document.getElementById('cartSubtitle').innerText = 'Dine In — Table Available';
        document.getElementById('btnClearCart').disabled = true;
        state.activeDiscountCents = 0;
        state.activePromoDiscountCents = 0;
        state.activePromoCode = null;
        state.activeOrderPax = '--';
        state.activeOrderOpenedAt = null;
        state.activeOrderNote = "";
        state.activeOrderPaidCents = 0;
        state.activeOrderBalanceCents = 0;

        document.getElementById('cartContainer').innerHTML = `
        <div class="text-center py-4 text-secondary">
            <i class="fa-solid fa-chair fs-2 mb-2 d-block" style="opacity: 0.4;"></i>
            <p class="mb-2 small">Table ${state.activeTableNumber} is available</p>
            <button class="btn btn-emerald btn-sm px-4" id="btnStartOrder"><i class="fa-solid fa-play me-1"></i>Start Order</button>
        </div>
    `;

        // Add start order trigger
        document.getElementById('btnStartOrder').addEventListener('click', function () {
            createOrder(state.activeTableId, 'dine_in');
        });

        updateSummary(0);
        toggleActions(false);
    }

export function renderCart() {
        const container = document.getElementById('cartContainer');
        if (state.activeOrderType === 'takeaway') {
            document.getElementById('cartTitle').innerText = 'Takeaway Order';
        } else if (state.activeOrderType === 'delivery') {
            document.getElementById('cartTitle').innerText = 'Delivery Order';
        } else {
            document.getElementById('cartTitle').innerText = `Table ${state.activeTableNumber}`;
        }
        document.getElementById('cartSubtitle').innerText = `Order ID: #${state.activeOrderId}`;
        document.getElementById('btnClearCart').disabled = false;

        // Update Metadata Header Panel Info
        const metaType = document.getElementById('cartMetaType');
        if (metaType) metaType.innerText = state.activeOrderType ? state.activeOrderType.replace('_', ' ') : 'N/A';

        const metaStaff = document.getElementById('cartMetaStaff');
        if (metaStaff) metaStaff.innerText = config.STAFF_NAME;

        // Start live timer
        startCartTimer();

        if (!state.currentCartItems || state.currentCartItems.length === 0) {
        container.innerHTML = `
            <div class="text-center text-secondary py-4">
                <i class="fa-solid fa-basket-shopping fs-2 mb-2 d-block" style="opacity: 0.4;"></i>
                <p class="mb-0 small">Cart is empty. Tap menu items to add.</p>
            </div>
        `;
            updateSummary(0, state.activeDiscountCents, state.activePromoDiscountCents, state.activePromoCode);
            toggleActions(false);

            const mobileCartBadge = document.getElementById('mobileCartBadge');
            if (mobileCartBadge) {
                mobileCartBadge.innerText = 0;
                mobileCartBadge.classList.add('d-none');
            }
            return;
        }

        const mergedItems = [];
        const pendingMap = {};

        state.currentCartItems.forEach(item => {
            if (item.status === 'pending') {
                const modKey = (item.modifier_list || []).map(m => m.modifier_id).sort().join(',');
                const key = `${item.item_id}_${modKey}`;
                if (pendingMap[key]) {
                    pendingMap[key].quantity += item.quantity;
                    pendingMap[key].order_item_ids.push(item.order_item_id);
                } else {
                    pendingMap[key] = {
                        ...item,
                        order_item_ids: [item.order_item_id]
                    };
                }
            } else {
                mergedItems.push({ ...item, order_item_ids: [item.order_item_id] });
            }
        });

        Object.values(pendingMap).forEach(m => mergedItems.unshift(m));

        let subtotal = 0;
        let totalQty = 0;
        let hasPending = false;
        let html = '<div class="cart-items-list">';
        mergedItems.forEach(item => {
            const cost = item.unit_price_cents * item.quantity;
            subtotal += cost;
            totalQty += item.quantity;
            const isPending = item.status === 'pending';
            if (isPending) hasPending = true;

            const isDiscounted = item.original_unit_price_cents && item.original_unit_price_cents > item.unit_price_cents;
            const priceHtml = isDiscounted ?
                `<span class="text-decoration-line-through text-muted me-1">$${(item.original_unit_price_cents / 100).toFixed(2)}</span>$${(item.unit_price_cents / 100).toFixed(2)}` :
                `$${(item.unit_price_cents / 100).toFixed(2)}`;

            // Build modifier sub-lines
            let modHtml = '';
            if (item.modifier_list && item.modifier_list.length > 0) {
                modHtml = '<div class="ms-2 mt-1">';
                item.modifier_list.forEach(m => {
                    const typeIcon = m.type === 'add' ? 'fa-plus text-success' :
                        m.type === 'remove' ? 'fa-minus text-danger' : 'fa-sliders text-info';
                    const priceTag = m.price_cents > 0 ? `+$${(m.price_cents / 100).toFixed(2)}` : '';
                    modHtml += `<div class="d-flex align-items-center gap-1" style="font-size: 0.75rem;">
                        <i class="fa-solid ${typeIcon}" style="font-size: 0.6rem;"></i>
                        <span class="text-secondary">${m.name}</span>
                        ${priceTag ? `<span class="text-emerald ms-auto">${priceTag}</span>` : ''}
                    </div>`;
                });
                modHtml += '</div>';
            }

            html += `
            <div class="d-flex align-items-center justify-content-between mb-3 border-bottom border-secondary pb-2">
                <div>
                    <h6 class="mb-0 fw-semibold text-light">${item.name}</h6>
                    <small class="text-secondary">${priceHtml} x ${item.quantity}</small>
                    ${isPending ? '<span class="badge bg-secondary ms-1">Pending</span>' : '<span class="badge bg-info text-dark ms-1">Kitchen</span>'}
                    ${modHtml}
                </div>
                <div class="d-flex align-items-center gap-2">
                    ${isPending ? `
                        <div class="d-flex align-items-center gap-1 bg-dark bg-opacity-50 rounded p-1 border border-secondary" style="height: 30px;">
                            <button class="btn btn-xs btn-outline-secondary px-2 py-0 border-0" style="font-size: 0.75rem;" onclick="decreaseMergedItem([${item.order_item_ids.join(',')}], ${item.quantity})" aria-label="Decrease quantity" ${item.quantity <= 1 ? 'disabled' : ''}>−</button>
                            <span class="text-light px-2 fw-semibold" style="font-size: 0.85rem; min-width: 15px; text-align: center;">${item.quantity}</span>
                            <button class="btn btn-xs btn-outline-emerald px-2 py-0 border-0" style="font-size: 0.75rem;" onclick="increaseMergedItem(${item.item_id})" aria-label="Increase quantity">+</button>
                        </div>
                        <button class="btn btn-sm btn-outline-danger px-2 py-1" onclick="removeMergedItem([${item.order_item_ids.join(',')}])" aria-label="Delete item"><i class="fa-solid fa-trash fa-lg"></i></button>
                    ` : `
                        <span class="badge bg-success text-dark">Sent</span>
                        <button class="btn btn-sm btn-outline-danger px-2 py-1" onclick="cancelOrderItem(${item.order_item_id})" aria-label="Cancel item"><i class="fa-solid fa-ban fa-lg"></i></button>
                    `}
                </div>
            </div>
        `;
        });
        html += '</div>';
        container.innerHTML = html;

        // Update mobile cart badge count
        const mobileCartBadge = document.getElementById('mobileCartBadge');
        if (mobileCartBadge) {
            mobileCartBadge.innerText = totalQty;
            if (totalQty > 0) {
                mobileCartBadge.classList.remove('d-none');
            } else {
                mobileCartBadge.classList.add('d-none');
            }
        }

        updateSummary(subtotal, state.activeDiscountCents, state.activePromoDiscountCents, state.activePromoCode);
        toggleActions(true);
        document.getElementById('btnSendKitchen').disabled = !hasPending;
    }

export function updateSummary(subtotalCents, discountCents = 0, promoDiscountCents = 0, promoCode = null) {
        const afterManualDiscount = Math.max(0, subtotalCents - discountCents);
        const afterPromoDiscount = Math.max(0, afterManualDiscount - promoDiscountCents);
        const taxCents = afterPromoDiscount * 0.1;
        const totalCents = afterPromoDiscount + taxCents;

        const paidCents = state.activeOrderPaidCents || 0;
        const balanceCents = Math.max(0, totalCents - paidCents);

        document.getElementById('summarySubtotal').innerText = `$${(subtotalCents / 100).toFixed(2)}`;
        document.getElementById('summaryTax').innerText = `$${(taxCents / 100).toFixed(2)}`;

        const paidRow = document.getElementById('summaryPaidRow');
        if (paidRow) {
            if (paidCents > 0) {
                document.getElementById('summaryPaid').innerText = `$${(paidCents / 100).toFixed(2)}`;
                paidRow.style.display = 'flex';
                paidRow.style.setProperty('display', 'flex', 'important');
                document.getElementById('totalLabelText').innerText = 'Balance Due';
                document.getElementById('summaryTotal').innerText = `$${(balanceCents / 100).toFixed(2)}`;
            } else {
                paidRow.style.display = 'none';
                paidRow.style.setProperty('display', 'none', 'important');
                document.getElementById('totalLabelText').innerText = 'Total';
                document.getElementById('summaryTotal').innerText = `$${(totalCents / 100).toFixed(2)}`;
            }
        } else {
            document.getElementById('summaryTotal').innerText = `$${(totalCents / 100).toFixed(2)}`;
        }

        const modalTotalDue = document.getElementById('modalTotalDue');
        if (modalTotalDue) modalTotalDue.innerText = `$${(balanceCents / 100).toFixed(2)}`;
        const amountTendered = document.getElementById('amountTendered');
        if (amountTendered) amountTendered.value = (balanceCents / 100).toFixed(2);

        const discountRow = document.getElementById('discountRow');
        if (discountCents > 0) {
            document.getElementById('summaryDiscount').innerText = `-$${(discountCents / 100).toFixed(2)}`;
            discountRow.style.display = 'flex';
            discountRow.style.setProperty('display', 'flex', 'important');
        } else {
            discountRow.style.display = 'none';
            discountRow.style.setProperty('display', 'none', 'important');
        }

        const promoRow = document.getElementById('promoRow');
        if (promoDiscountCents > 0 && promoCode) {
            document.getElementById('summaryPromo').innerText = `-$${(promoDiscountCents / 100).toFixed(2)}`;
            document.getElementById('promoLabelText').innerText = `Promo (${promoCode})`;
            promoRow.style.display = 'flex';
            promoRow.style.setProperty('display', 'flex', 'important');
        } else {
            promoRow.style.display = 'none';
            promoRow.style.setProperty('display', 'none', 'important');
        }
    }