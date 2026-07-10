/**
 * POS Module — AURA POS Frontend Logic
 * 
 * Manages the 2-state POS interface (Floor ↔ Order+Cart),
 * cart operations, payment processing via modal, modifiers, split bill, 
 * transfer table, discounts, promo codes, and delivery orders.
 */
import { apiCreateOrder, apiLoadActiveOrder, apiFetchOrderItemsDirect, apiSendToKitchen, apiPayOrder } from './api.js';
import { state, POS_STATE, config } from './state.js';

document.addEventListener('DOMContentLoaded', function () {
    // ── Configuration from HTML data attributes ──
    const posRoot = document.getElementById('pos-app-root');
    config.CSRF_TOKEN = posRoot ? posRoot.dataset.csrfToken : '';
    config.STAFF_NAME = posRoot ? posRoot.dataset.staffName : 'Cashier';

    // ── Live Clock in POS Top Bar ──
    const clockEl = document.getElementById('posClockDisplay');
    function updateClock() {
        if (!clockEl) return;
        const now = new Date();
        clockEl.innerText = now.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
    }
    updateClock();
    setInterval(updateClock, 1000);

    // ── State Machine (2-state) ──


    function transitionTo(newState, data = {}) {
        const panels = {
            [POS_STATE.FLOOR]: document.getElementById('pos-state-floor'),
            [POS_STATE.ORDER]: document.getElementById('pos-state-order')
        };

        Object.keys(panels).forEach(state => {
            if (panels[state]) {
                if (state === newState) {
                    panels[state].classList.add('active');
                } else {
                    panels[state].classList.remove('active');
                }
            }
        });

        state.currentState = newState;
        updateTopBarContext(data);

        // Close mobile drawer on state changes
        const cartPanel = document.querySelector('.pos-cart-panel');
        const posCartBackdrop = document.getElementById('posCartBackdrop');
        if (cartPanel) cartPanel.classList.remove('drawer-open');
        if (posCartBackdrop) posCartBackdrop.classList.remove('show');
    }

    function updateTopBarContext(data) {
        const btnBackToFloor = document.getElementById('btnBackToFloor');
        const posLogo = document.getElementById('posLogo');
        const posTableIndicator = document.getElementById('posTableIndicator');

        if (state.currentState === POS_STATE.FLOOR) {
            btnBackToFloor.classList.add('d-none');
            posLogo.classList.remove('d-none');
            posTableIndicator.classList.add('d-none');
        } else if (state.currentState === POS_STATE.ORDER) {
            btnBackToFloor.classList.remove('d-none');
            posLogo.classList.add('d-none');
            posTableIndicator.classList.remove('d-none');

            let text = '';
            if (state.activeOrderType === 'takeaway') {
                text = 'Takeaway';
            } else if (state.activeOrderType === 'delivery') {
                text = 'Delivery';
            } else {
                text = `T${state.activeTableNumber || ''} · Dine In`;
            }
            posTableIndicator.innerText = text;
        }
    }

    // ── Payment Modal Population ──
    function populatePaymentModal() {
        // Order info
        let typeLabel = '';
        if (state.activeOrderType === 'takeaway') {
            typeLabel = 'Takeaway';
        } else if (state.activeOrderType === 'delivery') {
            typeLabel = 'Delivery';
        } else {
            typeLabel = `Table ${state.activeTableNumber || ''}`;
        }

        document.getElementById('payModalOrderInfo').innerText = `Order #${state.activeOrderId || '--'}`;
        document.getElementById('payModalOrderType').innerText = typeLabel;

        const totalText = document.getElementById('summaryTotal').innerText;
        const totalVal = parseFloat(totalText.replace('$', '')) || 0;

        if (state.isSplitPayment) {
            let label = '';
            if (state.splitTotalParts === 1) {
                label = `Partial Payment`;
                document.getElementById('payModalReferenceNo').value = 'Partial payment';
            } else {
                label = `Split Part ${state.splitCurrentPartIndex}/${state.splitTotalParts}`;
                document.getElementById('payModalReferenceNo').value = `Split part ${state.splitCurrentPartIndex}/${state.splitTotalParts}`;
            }
            document.getElementById('payModalTotalLabel').innerText = label;
            document.getElementById('payModalLargeTotal').innerText = `$${state.splitAmountPerPart.toFixed(2)}`;
            document.getElementById('payModalAmountTendered').value = state.splitAmountPerPart.toFixed(2);
        } else {
            document.getElementById('payModalTotalLabel').innerText = 'Total Amount Due';
            document.getElementById('payModalLargeTotal').innerText = totalText;
            document.getElementById('payModalAmountTendered').value = totalVal.toFixed(2);
            document.getElementById('payModalReferenceNo').value = '';
        }
        document.getElementById('payModalChangeAmount').innerText = '$0.00';

        // Populate order summary
        const summaryList = document.getElementById('payModalSummaryList');
        summaryList.innerHTML = '';

        state.currentCartItems.forEach(item => {
            const div = document.createElement('div');
            div.className = 'd-flex justify-content-between mb-2 small text-secondary';

            let modsText = '';
            if (item.modifier_list && item.modifier_list.length > 0) {
                modsText = ` (${item.modifier_list.map(m => m.name).join(', ')})`;
            }

            div.innerHTML = `
                <span>${item.name}${modsText} x ${item.quantity}</span>
                <span class="text-light">$${((item.unit_price_cents * item.quantity) / 100).toFixed(2)}</span>
            `;
            summaryList.appendChild(div);
        });

        const summarySub = document.createElement('div');
        summarySub.className = 'border-top border-secondary pt-2 mt-2';
        summarySub.innerHTML = `
            <div class="d-flex justify-content-between text-secondary small">
                <span>Subtotal</span>
                <span>${document.getElementById('summarySubtotal').innerText}</span>
            </div>
        `;

        const disc = state.activeDiscountCents + state.activePromoDiscountCents;
        if (disc > 0) {
            summarySub.innerHTML += `
                <div class="d-flex justify-content-between text-danger small">
                    <span>Discount</span>
                    <span>-$${(disc / 100).toFixed(2)}</span>
                </div>
            `;
        }

        summarySub.innerHTML += `
            <div class="d-flex justify-content-between text-secondary small">
                <span>Tax (10%)</span>
                <span>${document.getElementById('summaryTax').innerText}</span>
            </div>
            <div class="d-flex justify-content-between fw-bold text-emerald mt-1">
                <span>Total</span>
                <span>${totalText}</span>
            </div>
        `;
        summaryList.appendChild(summarySub);

        // Reset payment method to cash
        const modalEl = document.getElementById('paymentModal');
        modalEl.querySelectorAll('.payment-method-btn').forEach(btn => {
            if (btn.dataset.method === 'cash') {
                btn.classList.add('active');
            } else {
                btn.classList.remove('active');
            }
        });
        document.getElementById('payModalCashGroup').style.display = 'block';
    }

    // ── Active Order State ──



    function startCartTimer() {
        if (state.timerInterval) clearInterval(state.timerInterval);
        const timerSpan = document.getElementById('cartMetaTimer');
        if (!timerSpan) return;

        timerSpan.innerText = '--:--';
        timerSpan.style.color = '';
        timerSpan.className = 'text-secondary font-monospace';
    }

    // ── Bootstrap Modal Initialization ──
    if (typeof bootstrap !== 'undefined') {
        state.paymentModal = new bootstrap.Modal(document.getElementById('paymentModal'));
        state.discountModal = new bootstrap.Modal(document.getElementById('discountModal'));
        state.deliveryOrdersModal = new bootstrap.Modal(document.getElementById('deliveryOrdersModal'));
        state.splitModal = new bootstrap.Modal(document.getElementById('splitModal'));
        state.transferModal = new bootstrap.Modal(document.getElementById('transferModal'));
        state.noteModal = new bootstrap.Modal(document.getElementById('noteModal'));
    }

    // ── Navigation Buttons ──
    document.getElementById('btnBackToFloor').addEventListener('click', function () {
        transitionTo(POS_STATE.FLOOR);
    });

    // ── Mobile Cart Drawer ──
    const btnMobileCartToggle = document.getElementById('btnMobileCartToggle');
    const btnCloseCartDrawer = document.getElementById('btnCloseCartDrawer');
    const posCartBackdrop = document.getElementById('posCartBackdrop');
    const cartPanel = document.querySelector('.pos-cart-panel');

    if (btnMobileCartToggle) {
        btnMobileCartToggle.addEventListener('click', function () {
            cartPanel.classList.add('drawer-open');
            posCartBackdrop.classList.add('show');
        });
    }

    if (btnCloseCartDrawer) {
        btnCloseCartDrawer.addEventListener('click', function () {
            cartPanel.classList.remove('drawer-open');
            posCartBackdrop.classList.remove('show');
        });
    }

    if (posCartBackdrop) {
        posCartBackdrop.addEventListener('click', function () {
            cartPanel.classList.remove('drawer-open');
            posCartBackdrop.classList.remove('show');
        });
    }

    // ── Payment Modal: Method Selection & Tendered Input ──
    const payModalEl = document.getElementById('paymentModal');
    payModalEl.addEventListener('click', function (e) {
        const btn = e.target.closest('.payment-method-btn');
        if (!btn) return;
        payModalEl.querySelectorAll('.payment-method-btn').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');

        const method = btn.dataset.method;
        const cashGroup = document.getElementById('payModalCashGroup');
        if (method === 'cash') {
            cashGroup.style.display = 'block';
        } else {
            cashGroup.style.display = 'none';
        }
    });

    const payModalTenderedInput = document.getElementById('payModalAmountTendered');
    payModalTenderedInput.addEventListener('input', function () {
        const totalText = document.getElementById('payModalLargeTotal').innerText.replace('$', '');
        const total = parseFloat(totalText) || 0;
        const tendered = parseFloat(this.value) || 0;
        const change = Math.max(0, tendered - total);
        document.getElementById('payModalChangeAmount').innerText = `$${change.toFixed(2)}`;
    });

    // ── 1. Category Filtering ──
    const filterBtns = document.querySelectorAll('.cat-filter-btn');
    const menuItems = document.querySelectorAll('.menu-item-col');

    filterBtns.forEach(btn => {
        btn.addEventListener('click', function () {
            filterBtns.forEach(b => b.classList.remove('btn-emerald', 'btn-secondary', 'active'));
            filterBtns.forEach(b => b.classList.add('btn-outline-secondary'));
            this.classList.remove('btn-outline-secondary');
            this.classList.add('btn-emerald', 'active');

            // Clear search when switching categories
            const searchInput = document.getElementById('posMenuSearch');
            if (searchInput) searchInput.value = '';

            const catId = this.dataset.categoryId;
            menuItems.forEach(item => {
                if (catId === 'all' || item.dataset.categoryId === catId) {
                    item.style.display = 'block';
                } else {
                    item.style.display = 'none';
                }
            });
        });
    });

    // ── 1b. Menu Search Filter ──
    const posMenuSearch = document.getElementById('posMenuSearch');
    if (posMenuSearch) {
        posMenuSearch.addEventListener('input', function () {
            const query = this.value.trim().toLowerCase();
            const activeFilter = document.querySelector('.cat-filter-btn.active');
            const activeCatId = activeFilter ? activeFilter.dataset.categoryId : 'all';

            menuItems.forEach(item => {
                const card = item.querySelector('.pos-item-card');
                const itemName = (card ? card.dataset.itemName : '').toLowerCase();
                const matchesCategory = activeCatId === 'all' || item.dataset.categoryId === activeCatId;
                const matchesSearch = !query || itemName.includes(query);

                item.style.display = (matchesCategory && matchesSearch) ? 'block' : 'none';
            });
        });
    }

    // ── 2. Table Selection & Loading via Reservation Offcanvas Panel ──
    if (typeof bootstrap !== 'undefined') {
        state.reservationOffcanvas = new bootstrap.Offcanvas(document.getElementById('reservationOffcanvas'));
        document.getElementById('reservationOffcanvas').addEventListener('hidden.bs.offcanvas', function () {
            state.currentOpenTableId = null;
        });
    }

    function openReservationDetails(tableId, card) {
        if (state.currentOpenTableId === tableId) {
            if (state.reservationOffcanvas) state.reservationOffcanvas.hide();
            state.currentOpenTableId = null;
        } else {
            const sourceDiv = document.getElementById(`table-detail-source-${tableId}`);
            const destinationBody = document.getElementById('reservationOffcanvasBody');
            if (sourceDiv && destinationBody) {
                destinationBody.innerHTML = sourceDiv.innerHTML;

                // Bind seat reservation button inside offcanvas dynamically
                const seatBtns = destinationBody.querySelectorAll('.btn-seat-reservation');
                seatBtns.forEach(btn => {
                    btn.addEventListener('click', function () {
                        const resId = this.dataset.reservationId;
                        const tId = this.dataset.tableId;
                        const tNum = this.dataset.tableNumber;

                        fetch(`/reservations/${resId}/status`, {
                            method: 'POST',
                            headers: {
                                'Content-Type': 'application/x-www-form-urlencoded',
                                'X-CSRFToken': config.CSRF_TOKEN
                            },
                            body: 'status=seated'
                        }).then(() => {
                            state.activeTableId = parseInt(tId);
                            state.activeTableNumber = tNum;
                            state.activeOrderType = 'dine_in';
                            createOrder(tId, 'dine_in');
                            if (state.reservationOffcanvas) state.reservationOffcanvas.hide();
                        });
                    });
                });

                // Bind cancel reservation button inside offcanvas dynamically
                const cancelBtns = destinationBody.querySelectorAll('.btn-cancel-reservation');
                cancelBtns.forEach(btn => {
                    btn.addEventListener('click', function () {
                        const resId = this.dataset.reservationId;
                        if (confirm('Are you sure you want to cancel this reservation?')) {
                            fetch(`/reservations/${resId}/status`, {
                                method: 'POST',
                                headers: {
                                    'Content-Type': 'application/x-www-form-urlencoded',
                                    'X-CSRFToken': config.CSRF_TOKEN
                                },
                                body: 'status=cancelled'
                            }).then(() => {
                                if (state.reservationOffcanvas) state.reservationOffcanvas.hide();
                                location.reload();
                            });
                        }
                    });
                });

                const startBtn = destinationBody.querySelector('.btn-start-table-order');
                if (startBtn) {
                    startBtn.addEventListener('click', function () {
                        if (state.reservationOffcanvas) state.reservationOffcanvas.hide();

                        tableCards.forEach(c => c.classList.remove('active'));
                        if (card) card.classList.add('active');

                        state.activeTableId = tableId;
                        state.activeTableNumber = card ? card.dataset.tableNumber : '';
                        state.activeOrderType = 'dine_in';
                        createOrder(tableId, 'dine_in');
                    });
                }

                const loadBtn = destinationBody.querySelector('.btn-load-table-order');
                if (loadBtn) {
                    loadBtn.addEventListener('click', function () {
                        if (state.reservationOffcanvas) state.reservationOffcanvas.hide();

                        tableCards.forEach(c => c.classList.remove('active'));
                        if (card) card.classList.add('active');

                        state.activeTableId = tableId;
                        state.activeTableNumber = card ? card.dataset.tableNumber : '';
                        state.activeOrderType = 'dine_in';
                        loadActiveOrder(tableId);
                    });
                }
            }

            if (state.reservationOffcanvas) state.reservationOffcanvas.show();
            state.currentOpenTableId = tableId;
        }
    }

    const tableCards = document.querySelectorAll('.table-card');
    tableCards.forEach(card => {
        card.addEventListener('click', function (e) {
            e.stopPropagation();

            const tableId = parseInt(this.dataset.tableId);
            const tableNumber = this.dataset.tableNumber;
            const status = this.dataset.status;

            if (status === 'available' || status === 'cleaning') {
                tableCards.forEach(c => c.classList.remove('active'));
                card.classList.add('active');

                state.activeTableId = tableId;
                state.activeTableNumber = tableNumber;
                state.activeOrderType = 'dine_in';
                createOrder(tableId, 'dine_in');
            } else if (status === 'occupied') {
                tableCards.forEach(c => c.classList.remove('active'));
                card.classList.add('active');

                state.activeTableId = tableId;
                state.activeTableNumber = tableNumber;
                state.activeOrderType = 'dine_in';
                loadActiveOrder(tableId);
            } else if (status === 'reserved') {
                openReservationDetails(tableId, this);
            }
        });
    });

    // Bind booking badges click listener so they always open reservations regardless of table status
    document.querySelectorAll('.btn-check-reservations').forEach(badge => {
        badge.addEventListener('click', function (e) {
            e.stopPropagation(); // Prevent table card click listener
            const tableId = parseInt(this.dataset.tableId);
            const card = this.closest('.table-card');
            openReservationDetails(tableId, card);
        });
    });

    // ── 3. Takeaway Order Trigger ──
    document.getElementById('btnTakeaway').addEventListener('click', function () {
        tableCards.forEach(c => c.classList.remove('active'));
        state.activeTableId = null;
        state.activeTableNumber = null;
        state.activeOrderType = 'takeaway';
        state.activeDiscountCents = 0;

        createOrder(null, 'takeaway');
    });

    // Refresh Tables
    document.getElementById('btnRefreshTables').addEventListener('click', function () {
        location.reload();
    });

    // ── 4. API: Create Order ──
    function createOrder(tableId, type) {
        apiCreateOrder(tableId, type)
            .then(res => {
                if (res.status === 'success' && res.data) {
                    state.activeOrderId = res.data.order_id;
                    state.currentCartItems = [];

                    // Update table card layout if Dine In
                    if (tableId) {
                        const card = document.querySelector(`.table-card[data-table-id="${tableId}"]`);
                        if (card) {
                            card.dataset.status = 'occupied';
                            card.classList.remove('status-available', 'status-cleaning', 'status-reserved');
                            card.classList.add('status-occupied');

                            // Update status badge inside the card
                            const statusBadge = card.querySelector('.badge:not(.bg-info)');
                            if (statusBadge) {
                                statusBadge.className = 'badge bg-success text-dark mb-1';
                                statusBadge.innerText = 'Occupied';
                            }
                        }
                    }

                    loadActiveOrderDetails(state.activeOrderId);
                    transitionTo(POS_STATE.ORDER);
                } else {
                    alert('Failed to create order: ' + (res.message || 'Unknown error'));
                }
            });
    }

    // ── 5. API: Load Active Order for Table ──
    function loadActiveOrder(tableId) {
        apiLoadActiveOrder(tableId)
            .then(res => {
                if (res.status === 'success' && res.data) {
                    extractOrderDetails(res);
                    renderCart();
                    transitionTo(POS_STATE.ORDER);
                } else {
                    state.activeOrderId = null;
                    state.currentCartItems = [];
                    state.activeDiscountCents = 0;
                    state.activeOrderPax = '--';
                    state.activeOrderOpenedAt = null;
                    renderEmptyTableCart();
                    transitionTo(POS_STATE.ORDER);
                }
                updateAvailability();
            });
    }

    function loadActiveOrderDetails(orderId) {
        fetchOrderItemsDirect(orderId);
    }

    // Helper to load order info
    function extractOrderDetails(res) {
        if (res.status === 'success' && res.data) {
            state.activeOrderId = res.data.order_id;
            state.currentCartItems = res.data.items || [];
            state.activeDiscountCents = res.data.discount_cents || 0;
            state.activePromoDiscountCents = res.data.promo_discount_cents || 0;
            state.activePromoCode = res.data.promo_code || null;
            state.activeOrderPax = res.data.pax || '--';
            state.activeOrderOpenedAt = res.data.opened_at || null;
            state.activeOrderNote = res.data.notes || "";
            state.activeOrderPaidCents = res.data.paid_cents || 0;
            state.activeOrderBalanceCents = res.data.balance_cents !== undefined ? res.data.balance_cents : null;
        }
    }

    // ── 6. UI Renders ──
    function renderEmptyTableCart() {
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

    function renderCart() {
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

    function updateSummary(subtotalCents, discountCents = 0, promoDiscountCents = 0, promoCode = null) {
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

    function toggleActions(enable) {
        document.getElementById('btnSendKitchen').disabled = !enable;
        document.getElementById('btnPayOrder').disabled = !enable;
        document.getElementById('btnApplyDiscount').disabled = !enable;
        document.getElementById('btnSplitBill').disabled = !enable;
        document.getElementById('btnTransferTable').disabled = !enable;
        document.getElementById('btnAddKitchenNote').disabled = !enable;
    }

    // ── 7. Add Menu Item Click (with modifier check) ──
    const menuItemCards = document.querySelectorAll('.pos-item-card');
    let posModModalInstance = null;

    menuItemCards.forEach(card => {
        card.addEventListener('click', function () {
            if (!state.activeOrderId) {
                alert('Please select a table or start a takeaway order first.');
                return;
            }
            const itemId = parseInt(this.dataset.itemId);
            const itemName = this.dataset.itemName || this.querySelector('.fw-bold')?.textContent || 'Item';
            const itemPrice = parseInt(this.dataset.itemPrice || '0');
            const qty = 1; // Tap-to-add: always add 1

            // Check if item has modifiers
            fetch(`/menu/api/items/${itemId}/modifiers`)
                .then(r => r.json())
                .then(res => {
                    const mods = res.data || [];
                    if (mods.length === 0) {
                        addItemToOrder(state.activeOrderId, itemId, qty, []);
                    } else {
                        const imgEl = this.querySelector('.card-img-top');
                        const imgSrc = imgEl ? imgEl.src : '';
                        showModifierModal(itemId, itemName, itemPrice, qty, mods, imgSrc);
                    }
                })
                .catch(() => {
                    addItemToOrder(state.activeOrderId, itemId, qty, []);
                });
        });
    });

    let prevTotalPriceCents = 0;

    function isSingleSelectGroup(groupName) {
        const lower = groupName.toLowerCase();
        return lower.includes('temperature') ||
            lower.includes('temp') ||
            lower.includes('choice') ||
            lower.includes('size') ||
            lower.includes('level') ||
            lower.includes('sweet') ||
            lower.includes('ice') ||
            lower.includes('spic') ||
            lower.includes('type') ||
            lower.includes('style') ||
            lower.includes('preference') ||
            lower.includes('choose 1') ||
            lower.includes('select 1');
    }

    function showModifierModal(itemId, itemName, basePriceCents, qty, mods, imgSrc = '') {
        document.getElementById('posModItemId').value = itemId;
        document.getElementById('posModItemQty').value = qty;
        document.getElementById('posModItemName').innerText = itemName;
        document.getElementById('posModBasePrice').innerText = `$${(basePriceCents / 100).toFixed(2)}`;

        const imgEl = document.getElementById('posModItemImage');
        if (imgEl) {
            imgEl.style.display = 'none'; // Keep hidden to match design mockup
        }

        const listContainer = document.getElementById('posModifiersList');
        listContainer.innerHTML = '';

        // Group by group_name
        const grouped = {};
        mods.forEach(m => {
            const g = m.group_name || 'Options';
            if (!grouped[g]) grouped[g] = [];
            grouped[g].push(m);
        });

        // Track initial total
        prevTotalPriceCents = basePriceCents;

        const sortedGroupKeys = Object.keys(grouped).sort();
        sortedGroupKeys.forEach((g, idx) => {
            const groupDiv = document.createElement('div');
            groupDiv.className = 'mb-3';
            const isSingle = isSingleSelectGroup(g);

            let groupHeader = `
                <div class="mb-2 px-1 mt-3">
                    <span class="fw-bold text-emerald small text-uppercase" style="font-size: 0.8rem; letter-spacing: 0.05em;">${g}</span>
                </div>
            `;
            groupDiv.innerHTML = groupHeader;

            grouped[g].forEach(m => {
                let formattedPrice = '';
                let priceClass = 'text-secondary';
                if (m.price_cents === 0) {
                    formattedPrice = 'Free';
                } else if (m.price_cents > 0) {
                    formattedPrice = `+$${(m.price_cents / 100).toFixed(2)}`;
                } else {
                    formattedPrice = `-$${(Math.abs(m.price_cents) / 100).toFixed(2)}`;
                }

                const typeIcon = m.modifier_type === 'add' ? 'fa-plus text-success' :
                    m.modifier_type === 'remove' ? 'fa-minus text-danger' : 'fa-sliders text-info';

                const optionRow = document.createElement('div');
                optionRow.className = 'pos-mod-option-row d-flex align-items-center justify-content-between cursor-pointer';
                optionRow.dataset.modifierId = m.modifier_id;
                optionRow.dataset.groupName = g;

                let inputHtml = `<input class="form-check-input pos-mod-checkbox me-2" type="checkbox" 
                                       value="${m.modifier_id}" data-price="${m.price_cents}" id="posMod_${m.modifier_id}">`;

                optionRow.innerHTML = `
                    <div class="d-flex align-items-center">
                        ${inputHtml}
                        <i class="fa-solid ${typeIcon} ms-1" style="width: 20px; text-align: center;"></i>
                        <span class="option-name fw-medium text-light ms-2">${m.name}</span>
                    </div>
                    <span class="option-price fw-medium ${priceClass}">${formattedPrice}</span>
                `;

                // Toggle selection logic
                optionRow.addEventListener('click', function (e) {
                    const checkbox = this.querySelector('.pos-mod-checkbox');
                    if (e.target === checkbox) {
                        if (isSingle) {
                            // Enforce checkbox radio behavior
                            if (!checkbox.checked) {
                                checkbox.checked = true;
                            }
                            document.querySelectorAll(`.pos-mod-option-row[data-group-name="${g}"] .pos-mod-checkbox`).forEach(cb => {
                                if (cb !== checkbox) cb.checked = false;
                            });
                        }
                        updateModTotal();
                        return;
                    }
                    e.preventDefault();

                    if (isSingle) {
                        checkbox.checked = true;
                        document.querySelectorAll(`.pos-mod-option-row[data-group-name="${g}"] .pos-mod-checkbox`).forEach(cb => {
                            if (cb !== checkbox) cb.checked = false;
                        });
                    } else {
                        checkbox.checked = !checkbox.checked;
                    }
                    updateModTotal();
                });

                groupDiv.appendChild(optionRow);
            });

            // Divider line omitted to match design mockup
            listContainer.appendChild(groupDiv);
        });

        function updateModTotal() {
            let extra = 0;
            document.querySelectorAll('.pos-mod-checkbox:checked').forEach(cb => {
                extra += parseInt(cb.dataset.price || '0');
            });
            const total = basePriceCents + extra;
            const totalPriceEl = document.getElementById('posModTotalPrice');
            const formattedPrice = `$${(total / 100).toFixed(2)}`;

            if (totalPriceEl) {
                if (prevTotalPriceCents > 0 && total !== prevTotalPriceCents) {
                    totalPriceEl.classList.remove('total-animate-increase', 'total-animate-decrease');
                    void totalPriceEl.offsetWidth; // force reflow
                    if (total > prevTotalPriceCents) {
                        totalPriceEl.classList.add('total-animate-increase');
                    } else {
                        totalPriceEl.classList.add('total-animate-decrease');
                    }
                }
                totalPriceEl.innerText = formattedPrice;
            }
            prevTotalPriceCents = total;
        }

        updateModTotal();

        if (!posModModalInstance) {
            posModModalInstance = new bootstrap.Modal(document.getElementById('posModifierModal'));
        }
        posModModalInstance.show();
    }

    // Add with modifiers button
    document.getElementById('btnAddWithModifiers').addEventListener('click', function () {
        const itemId = parseInt(document.getElementById('posModItemId').value);
        const qty = parseInt(document.getElementById('posModItemQty').value) || 1;
        const checkboxes = document.querySelectorAll('.pos-mod-checkbox:checked');
        const modifierIds = Array.from(checkboxes).map(cb => parseInt(cb.value));

        if (posModModalInstance) posModModalInstance.hide();
        addItemToOrder(state.activeOrderId, itemId, qty, modifierIds);
    });

    function addItemToOrder(orderId, itemId, qty = 1, modifierIds = []) {
        const card = document.querySelector(`.pos-item-card[data-item-id="${itemId}"]`);

        fetch(`/pos/api/orders/${orderId}/items`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-CSRFToken': config.CSRF_TOKEN
            },
            body: JSON.stringify({
                item_id: itemId,
                quantity: qty,
                notes: "",
                modifier_ids: modifierIds
            })
        })
            .then(r => r.json())
            .then(res => {
                if (res.status === 'success') {
                    // No qty input to reset in tap-to-add mode
                    if (state.activeTableId) {
                        loadActiveOrder(state.activeTableId);
                    } else {
                        fetchOrderItemsDirect(state.activeOrderId);
                    }
                } else {
                    alert('Failed to add item: ' + res.message);
                }
            });
    }

    function fetchOrderItemsDirect(orderId) {
        apiFetchOrderItemsDirect(orderId)
            .then(res => {
                if (res.status === 'success' && res.data) {
                    extractOrderDetails(res);
                    renderCart();
                    updateAvailability();
                }
            });
    }

    // ── 8. Qty Updates & Item Cancels ──
    window.increaseMergedItem = function (itemId) {
        addItemToOrder(state.activeOrderId, itemId, 1);
    };

    window.decreaseMergedItem = function (orderItemIds, currentQty) {
        if (currentQty > 1) {
            const firstItem = state.currentCartItems.find(item => item.order_item_id === orderItemIds[0]);
            if (!firstItem) return;
            const itemId = firstItem.item_id;

            const pendingItems = state.currentCartItems.filter(item => item.item_id === itemId && item.status === 'pending');
            const itemWithQtyOne = pendingItems.find(item => item.quantity === 1);

            if (itemWithQtyOne) {
                const toDelete = itemWithQtyOne.order_item_id;
                fetch(`/pos/api/orders/${state.activeOrderId}/items/${toDelete}`, {
                    method: 'DELETE',
                    headers: {
                        'Content-Type': 'application/json',
                        'X-CSRFToken': config.CSRF_TOKEN
                    },
                    body: JSON.stringify({
                        order_item_id: toDelete,
                        reason: "Quantity decreased"
                    })
                })
                    .then(r => r.json())
                    .then(res => {
                        if (res.status === 'success') {
                            if (state.activeTableId) loadActiveOrder(state.activeTableId);
                            else fetchOrderItemsDirect(state.activeOrderId);
                        } else {
                            alert('Failed to decrease quantity: ' + res.message);
                        }
                    });
            } else {
                const itemToUpdate = pendingItems[0];
                const toDelete = itemToUpdate.order_item_id;
                const newQty = itemToUpdate.quantity - 1;

                fetch(`/pos/api/orders/${state.activeOrderId}/items/${toDelete}`, {
                    method: 'DELETE',
                    headers: {
                        'Content-Type': 'application/json',
                        'X-CSRFToken': config.CSRF_TOKEN
                    },
                    body: JSON.stringify({
                        order_item_id: toDelete,
                        reason: "Quantity decreased"
                    })
                })
                    .then(r => r.json())
                    .then(res => {
                        if (res.status === 'success') {
                            return fetch(`/pos/api/orders/${state.activeOrderId}/items`, {
                                method: 'POST',
                                headers: {
                                    'Content-Type': 'application/json',
                                    'X-CSRFToken': config.CSRF_TOKEN
                                },
                                body: JSON.stringify({
                                    item_id: itemId,
                                    quantity: newQty,
                                    notes: "",
                                    modifier_ids: []
                                })
                            });
                        } else {
                            throw new Error(res.message || 'Failed to delete item for update');
                        }
                    })
                    .then(r => r.json())
                    .then(res => {
                        if (res.status === 'success') {
                            if (state.activeTableId) loadActiveOrder(state.activeTableId);
                            else fetchOrderItemsDirect(state.activeOrderId);
                        } else {
                            alert('Failed to add back decreased quantity: ' + res.message);
                        }
                    })
                    .catch(err => {
                        alert('Error: ' + err.message);
                    });
            }
        }
    };

    window.removeMergedItem = function (orderItemIds) {
        if (!Array.isArray(orderItemIds)) {
            orderItemIds = [orderItemIds];
        }
        const promises = orderItemIds.map(orderItemId =>
            fetch(`/pos/api/orders/${state.activeOrderId}/items/${orderItemId}`, {
                method: 'DELETE',
                headers: {
                    'Content-Type': 'application/json',
                    'X-CSRFToken': config.CSRF_TOKEN
                },
                body: JSON.stringify({
                    order_item_id: orderItemId,
                    reason: "Customer changed mind"
                })
            }).then(r => r.json())
        );

        Promise.all(promises)
            .then(() => {
                if (state.activeTableId) loadActiveOrder(state.activeTableId);
                else fetchOrderItemsDirect(state.activeOrderId);
            });
    };

    window.cancelOrderItem = function (orderItemId) {
        const reason = prompt("Enter reason for cancellation:");
        if (!reason) return;

        fetch(`/pos/api/orders/${state.activeOrderId}/items/${orderItemId}`, {
            method: 'DELETE',
            headers: {
                'Content-Type': 'application/json',
                'X-CSRFToken': config.CSRF_TOKEN
            },
            body: JSON.stringify({
                order_item_id: orderItemId,
                reason: reason
            })
        })
            .then(r => r.json())
            .then(res => {
                if (res.status === 'success') {
                    if (state.activeTableId) loadActiveOrder(state.activeTableId);
                    else fetchOrderItemsDirect(state.activeOrderId);
                } else {
                    alert('Error cancelling item: ' + res.message);
                }
            });
    };

    // ── 9. Send to Kitchen ──
    document.getElementById('btnSendKitchen').addEventListener('click', function () {
        if (!state.activeOrderId || state.currentCartItems.length === 0) return;

        const pendingItemIds = state.currentCartItems
            .filter(item => item.status === 'pending')
            .map(item => item.order_item_id);

        if (pendingItemIds.length === 0) {
            alert('All items have already been sent to the kitchen!');
            return;
        }

        apiSendToKitchen(state.activeOrderId, pendingItemIds
            )
            .then(res => {
                if (res.status === 'success') {
                    alert('Order items sent to kitchen!');
                    if (state.activeTableId) loadActiveOrder(state.activeTableId);
                    else fetchOrderItemsDirect(state.activeOrderId);
                } else {
                    alert('Failed to send to kitchen: ' + res.message);
                }
            });
    });

    // ── 10. Pay Order (opens payment modal) ──
    document.getElementById('btnPayOrder').addEventListener('click', function () {
        const pendingItems = state.currentCartItems.filter(item => item.status === 'pending');

        if (pendingItems.length > 0) {
            if (state.activeOrderType === 'dine_in') {
                alert(`⚠️ Dine-in workflow requires all items to be sent to the kitchen before payment.\n\nPlease send ${pendingItems.length} pending item(s) to the kitchen first.`);
                return; // Block payment
            } else {
                const confirmed = confirm(
                    `⚠️ ${pendingItems.length} item(s) have not been sent to the kitchen yet.\n\nDo you want to send them to the kitchen before paying?`
                );
                if (confirmed) {
                    // Auto-send to kitchen first, then open payment modal
                    const pendingIds = pendingItems.map(i => i.order_item_id);
                    apiSendToKitchen(state.activeOrderId, pendingIds )
                    .then(res => {
                        if (res.status === 'success') {
                            if (state.activeTableId) loadActiveOrder(state.activeTableId);
                            else fetchOrderItemsDirect(state.activeOrderId);
                            state.isSplitPayment = false;
                            populatePaymentModal();
                            if (state.paymentModal) state.paymentModal.show();
                        } else {
                            alert('Failed to send to kitchen: ' + res.message);
                        }
                    });
                    return;
                }
                // If they say No, still allow payment (takeaway / delivery use case)
            }
        }

        state.isSplitPayment = false;
        populatePaymentModal();
        if (state.paymentModal) state.paymentModal.show();
    });

    // Clear cart/Cancel Order
    document.getElementById('btnClearCart').addEventListener('click', function () {
        if (!state.activeOrderId) return;
        if (!confirm('Are you sure you want to cancel the entire order?')) return;

        fetch(`/pos/api/orders/${state.activeOrderId}/cancel`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-CSRFToken': config.CSRF_TOKEN
            },
            body: JSON.stringify({ reason: "Staff cleared cart" })
        })
            .then(r => r.json())
            .then(res => {
                if (res.status === 'success') {
                    alert('Order cancelled successfully.');
                    location.reload();
                } else {
                    alert('Failed to cancel order: ' + res.message);
                }
            });
    });

    // Submit Payment from Payment Modal
    document.getElementById('btnConfirmPayment').addEventListener('click', function () {
        const activeMethodBtn = payModalEl.querySelector('.payment-method-btn.active');
        const method = activeMethodBtn ? activeMethodBtn.dataset.method : 'cash';

        const totalText = document.getElementById('payModalLargeTotal').innerText.replace('$', '');
        const totalVal = parseFloat(totalText) || 0;

        const tenderedVal = parseFloat(document.getElementById('payModalAmountTendered').value) || 0;
        const refNo = document.getElementById('payModalReferenceNo').value;

        apiPayOrder(state.activeOrderId, {
                method: method,
                amount: totalVal,
                tendered: method === 'cash' ? tenderedVal : totalVal,
                reference_no: refNo
            })
            .then(res => {
                if (res.status === 'success') {
                    if (state.paymentModal) state.paymentModal.hide();
                    if (state.isSplitPayment) {
                        if (state.splitTotalParts === 1) {
                            alert(`Custom payment of $${totalVal.toFixed(2)} processed successfully!`);
                            state.isSplitPayment = false;
                            location.reload();
                        } else {
                            alert(`Payment for Part ${state.splitCurrentPartIndex} of ${state.splitTotalParts} processed successfully!`);
                            if (state.splitCurrentPartIndex < state.splitTotalParts) {
                                state.splitCurrentPartIndex++;
                                showSplitPaymentStep();
                            } else {
                                alert('All split payments processed successfully!');
                                state.isSplitPayment = false;
                                location.reload();
                            }
                        }
                    } else {
                        alert('Payment processed successfully!');
                        location.reload();
                    }
                } else {
                    alert('Payment failed: ' + res.message);
                }
            });
    });

    // ── Discount Logic ──
    function updateDiscountPreview() {
        const val = parseFloat(document.getElementById('discountValue').value) || 0;
        const type = document.getElementById('discountType').value;

        let subtotal = 0;
        state.currentCartItems.forEach(item => {
            subtotal += item.unit_price_cents * item.quantity;
        });

        let discountCents = 0;
        if (type === 'percent') {
            discountCents = Math.round(subtotal * (val / 100));
        } else {
            discountCents = Math.round(val * 100);
        }
        if (discountCents > subtotal) discountCents = subtotal;

        document.getElementById('discountPreview').innerText = `Preview: -$${(discountCents / 100).toFixed(2)}`;
    }

    document.getElementById('discountValue').addEventListener('input', updateDiscountPreview);
    document.getElementById('discountType').addEventListener('change', updateDiscountPreview);

    // Show Discount Modal
    document.getElementById('btnApplyDiscount').addEventListener('click', function () {
        if (state.discountModal) {
            document.getElementById('discountValue').value = '';
            document.getElementById('discountPreview').innerText = 'Preview: -$0.00';
            state.discountModal.show();
        }
    });

    // Submit/Confirm Discount
    document.getElementById('btnConfirmDiscount').addEventListener('click', function () {
        const val = parseFloat(document.getElementById('discountValue').value);
        if (isNaN(val) || val < 0) {
            alert('Please enter a valid discount value.');
            return;
        }
        const type = document.getElementById('discountType').value;

        fetch(`/pos/api/orders/${state.activeOrderId}/discount`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-CSRFToken': config.CSRF_TOKEN
            },
            body: JSON.stringify({
                discount_type: type,
                discount_value: val,
                reason: 'POS Discount'
            })
        })
            .then(r => r.json())
            .then(res => {
                if (res.status === 'success') {
                    if (state.discountModal) state.discountModal.hide();

                    let subtotal = 0;
                    state.currentCartItems.forEach(item => {
                        subtotal += item.unit_price_cents * item.quantity;
                    });

                    let discountCents = 0;
                    if (type === 'percent') {
                        discountCents = Math.round(subtotal * (val / 100));
                    } else {
                        discountCents = Math.round(val * 100);
                    }
                    if (discountCents > subtotal) discountCents = subtotal;

                    state.activeDiscountCents = discountCents;
                    updateSummary(subtotal, state.activeDiscountCents, state.activePromoDiscountCents, state.activePromoCode);

                    if (state.activeTableId) {
                        loadActiveOrder(state.activeTableId);
                    } else {
                        fetchOrderItemsDirect(state.activeOrderId);
                    }
                } else {
                    alert('Failed to apply discount: ' + (res.message || 'Unknown error'));
                }
            });
    });

    // Submit/Confirm Promo Code
    document.getElementById('btnConfirmPromo').addEventListener('click', function () {
        const promoInput = document.getElementById('promoCodeInput');
        const code = promoInput.value.trim();
        if (!code) {
            alert('Please enter a promo code.');
            return;
        }

        fetch(`/pos/api/orders/${state.activeOrderId}/apply-promo`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-CSRFToken': config.CSRF_TOKEN
            },
            body: JSON.stringify({ code: code })
        })
            .then(r => r.json())
            .then(res => {
                if (res.status === 'success') {
                    if (state.discountModal) state.discountModal.hide();
                    promoInput.value = '';

                    if (state.activeTableId) {
                        loadActiveOrder(state.activeTableId);
                    } else {
                        fetchOrderItemsDirect(state.activeOrderId);
                    }
                } else {
                    alert('Failed to apply promo code: ' + (res.message || 'Unknown error'));
                }
            });
    });

    // Remove Discount
    document.body.addEventListener('click', function (e) {
        const removeBtn = e.target.closest('#btnRemoveDiscount');
        if (removeBtn) {
            e.stopPropagation();
            fetch(`/pos/api/orders/${state.activeOrderId}/discount`, {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'X-CSRFToken': config.CSRF_TOKEN
                },
                body: JSON.stringify({
                    discount_type: 'fixed',
                    discount_value: 0,
                    reason: 'Remove Discount'
                })
            })
                .then(r => r.json())
                .then(res => {
                    if (res.status === 'success') {
                        state.activeDiscountCents = 0;
                        let subtotal = 0;
                        state.currentCartItems.forEach(item => {
                            subtotal += item.unit_price_cents * item.quantity;
                        });
                        updateSummary(subtotal, 0, state.activePromoDiscountCents, state.activePromoCode);

                        if (state.activeTableId) {
                            loadActiveOrder(state.activeTableId);
                        } else {
                            fetchOrderItemsDirect(state.activeOrderId);
                        }
                    } else {
                        alert('Failed to remove discount: ' + (res.message || 'Unknown error'));
                    }
                });
        }
    });

    // Remove Promo Code
    document.body.addEventListener('click', function (e) {
        const removePromoBtn = e.target.closest('#btnRemovePromo');
        if (removePromoBtn) {
            e.stopPropagation();
            fetch(`/pos/api/orders/${state.activeOrderId}/apply-promo`, {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'X-CSRFToken': config.CSRF_TOKEN
                },
                body: JSON.stringify({ code: null })
            })
                .then(r => r.json())
                .then(res => {
                    if (res.status === 'success') {
                        state.activePromoDiscountCents = 0;
                        state.activePromoCode = null;

                        if (state.activeTableId) {
                            loadActiveOrder(state.activeTableId);
                        } else {
                            fetchOrderItemsDirect(state.activeOrderId);
                        }
                    } else {
                        alert('Failed to remove promo code: ' + (res.message || 'Unknown error'));
                    }
                });
        }
    });

    // ── Split Bill Modal ──
    document.getElementById('btnSplitBill').addEventListener('click', function () {
        if (state.splitModal) {
            document.getElementById('splitParts').value = 2;
            updateSplitEqualResult();

            const totalText = document.getElementById('summaryTotal').innerText.replace('$', '');
            const total = parseFloat(totalText) || 0;
            document.getElementById('splitCustomAmount').value = (total / 2).toFixed(2);
            updateSplitCustomResult();

            // Reset sections
            document.getElementById('btnSplitEqually').classList.add('active');
            document.getElementById('btnSplitEqually').classList.remove('btn-outline-secondary');
            document.getElementById('btnSplitEqually').classList.add('btn-outline-emerald');
            document.getElementById('btnSplitByItem').classList.remove('active');
            document.getElementById('btnSplitByItem').classList.add('btn-outline-secondary');
            document.getElementById('btnSplitByItem').classList.remove('btn-outline-emerald');
            document.getElementById('splitEquallySection').style.display = 'block';
            document.getElementById('splitByItemSection').style.display = 'none';

            state.splitModal.show();
        }
    });

    function updateSplitEqualResult() {
        const totalText = document.getElementById('summaryTotal').innerText.replace('$', '');
        const total = parseFloat(totalText) || 0;
        const parts = parseInt(document.getElementById('splitParts').value) || 2;
        const eachPays = total / parts;
        document.getElementById('splitEqualResult').innerText = `$${eachPays.toFixed(2)}`;
    }

    function updateSplitCustomResult() {
        const totalText = document.getElementById('summaryTotal').innerText.replace('$', '');
        const total = parseFloat(totalText) || 0;
        const customAmount = parseFloat(document.getElementById('splitCustomAmount').value) || 0;
        const remaining = Math.max(0, total - customAmount);
        document.getElementById('splitCustomRemaining').innerText = `$${remaining.toFixed(2)}`;
    }

    document.getElementById('splitParts').addEventListener('input', updateSplitEqualResult);
    document.getElementById('splitCustomAmount').addEventListener('input', updateSplitCustomResult);

    document.getElementById('btnSplitEqually').addEventListener('click', function () {
        this.classList.add('active');
        this.classList.remove('btn-outline-secondary');
        this.classList.add('btn-outline-emerald');

        const splitByItemBtn = document.getElementById('btnSplitByItem');
        splitByItemBtn.classList.remove('active');
        splitByItemBtn.classList.add('btn-outline-secondary');
        splitByItemBtn.classList.remove('btn-outline-emerald');

        document.getElementById('splitEquallySection').style.display = 'block';
        document.getElementById('splitByItemSection').style.display = 'none';

        document.getElementById('splitStatusBadgeContainer').innerHTML = '<span class="badge bg-emerald text-light px-2 py-1"><i class="fa-solid fa-circle-check me-1"></i>Split Equally Supported</span>';
        document.getElementById('btnConfirmSplit').disabled = false;
    });

    document.getElementById('btnSplitByItem').addEventListener('click', function () {
        this.classList.add('active');
        this.classList.remove('btn-outline-secondary');
        this.classList.add('btn-outline-emerald');

        const splitEquallyBtn = document.getElementById('btnSplitEqually');
        splitEquallyBtn.classList.remove('active');
        splitEquallyBtn.classList.add('btn-outline-secondary');
        splitEquallyBtn.classList.remove('btn-outline-emerald');

        document.getElementById('splitEquallySection').style.display = 'none';
        document.getElementById('splitByItemSection').style.display = 'block';

        document.getElementById('splitStatusBadgeContainer').innerHTML = '<span class="badge bg-emerald text-light px-2 py-1"><i class="fa-solid fa-circle-check me-1"></i>Split by Amount Supported</span>';
        document.getElementById('btnConfirmSplit').disabled = false;
    });

    // Confirm Split and Pay
    document.getElementById('btnConfirmSplit').addEventListener('click', function () {
        const isEqually = document.getElementById('btnSplitEqually').classList.contains('active');
        const totalText = document.getElementById('summaryTotal').innerText.replace('$', '');
        const total = parseFloat(totalText) || 0;

        if (total <= 0) {
            alert("Cannot split an empty bill.");
            return;
        }

        if (isEqually) {
            const parts = parseInt(document.getElementById('splitParts').value) || 2;
            if (parts < 2) {
                alert("Please select at least 2 parts to split.");
                return;
            }
            state.isSplitPayment = true;
            state.splitTotalParts = parts;
            state.splitCurrentPartIndex = 1;
            state.splitAmountPerPart = total / parts;
        } else {
            const customAmount = parseFloat(document.getElementById('splitCustomAmount').value) || 0;
            if (customAmount <= 0) {
                alert("Please enter a valid payment amount.");
                return;
            }
            if (customAmount > total) {
                alert("Payment amount cannot exceed the total due.");
                return;
            }
            state.isSplitPayment = true;
            state.splitTotalParts = 1;
            state.splitCurrentPartIndex = 1;
            state.splitAmountPerPart = customAmount;
        }

        if (state.splitModal) state.splitModal.hide();
        setTimeout(showSplitPaymentStep, 400);
    });

    function showSplitPaymentStep() {
        populatePaymentModal();
        if (state.paymentModal) state.paymentModal.show();
    }

    // ── Transfer Table Modal ──
    document.getElementById('btnTransferTable').addEventListener('click', function () {
        if (state.transferModal) {
            document.getElementById('transferCurrentTable').value = state.activeTableNumber ? `Table ${state.activeTableNumber}` : 'N/A';

            const select = document.getElementById('transferDestinationSelect');
            select.innerHTML = '';

            document.querySelectorAll('.table-card').forEach(card => {
                const tableId = parseInt(card.dataset.tableId);
                const tableNum = card.dataset.tableNumber;
                const status = card.dataset.status;

                if (tableId !== state.activeTableId) {
                    const opt = document.createElement('option');
                    opt.value = tableId;
                    opt.textContent = `Table ${tableNum} (${status.charAt(0).toUpperCase() + status.slice(1)})`;
                    select.appendChild(opt);
                }
            });

            state.transferModal.show();
        }
    });

    document.getElementById('btnConfirmTransfer').addEventListener('click', function () {
        const destTableId = document.getElementById('transferDestinationSelect').value;
        const destTableText = document.getElementById('transferDestinationSelect').selectedOptions[0]?.textContent;

        if (!destTableId) {
            alert('Please select a destination table.');
            return;
        }

        // TODO: Wire to backend when /pos/api/orders/<id>/transfer route is implemented
        alert(`Transfer table feature is not yet available.\n\nOrder #${state.activeOrderId} → ${destTableText}\n\nPlease contact the system administrator.`);
        state.transferModal.hide();
    });

    // ── Kitchen/Service Note Modal ──
    document.getElementById('btnAddKitchenNote').addEventListener('click', function () {
        if (state.noteModal) {
            document.getElementById('orderNoteInput').value = state.activeOrderNote;
            state.noteModal.show();
        }
    });

    document.getElementById('btnConfirmNote').addEventListener('click', function () {
        state.activeOrderNote = document.getElementById('orderNoteInput').value;
        console.log(`[Order Note TODO]: Saved order note for order ${state.activeOrderId}: "${state.activeOrderNote}"`);

        const subtitle = document.getElementById('cartSubtitle');
        if (subtitle) {
            if (state.activeOrderNote) {
                subtitle.innerText = `Order ID: #${state.activeOrderId} | Note: ${state.activeOrderNote.substring(0, 15)}${state.activeOrderNote.length > 15 ? '...' : ''}`;
            } else {
                subtitle.innerText = `Order ID: #${state.activeOrderId}`;
            }
        }

        state.noteModal.hide();
    });

    // ── Update Items Availability ──
    function updateAvailability() {
        const url = typeof state.activeOrderId !== 'undefined' && state.activeOrderId ? `/menu/api/items/availability?order_id=${state.activeOrderId}` : '/menu/api/items/availability';
        fetch(url)
            .then(r => r.json())
            .then(res => {
                if (res.status === 'success' && res.data) {
                    res.data.forEach(info => {
                        const card = document.querySelector(`.pos-item-card[data-item-id="${info.item_id}"]`);
                        if (!card) return;

                        // Remove existing overlay first
                        const oldOverlay = card.querySelector('.sold-out-overlay');
                        if (oldOverlay) oldOverlay.remove();

                        const qtyInput = card.querySelector('.qty-input');
                        if (qtyInput) {
                            qtyInput.max = info.max_qty;
                        }

                        const lowStockBadge = card.querySelector('.low-stock-badge');
                        if (lowStockBadge) {
                            if (info.max_qty > 0 && info.max_qty <= 5) {
                                lowStockBadge.classList.remove('d-none');
                            } else {
                                lowStockBadge.classList.add('d-none');
                            }
                        }

                        const decBtn = card.querySelector('.qty-dec');
                        const incBtn = card.querySelector('.qty-inc');

                        if (info.max_qty === 0) {
                            if (decBtn) decBtn.disabled = true;
                            if (incBtn) incBtn.disabled = true;
                            if (qtyInput) qtyInput.disabled = true;

                            const overlay = document.createElement('div');
                            overlay.className = 'sold-out-overlay';

                            let detailText = '';
                            if (info.shortage_ingredient) {
                                detailText = `Missing: ${info.shortage_ingredient}`;
                            } else {
                                detailText = `Temporarily unavailable`;
                            }

                            overlay.innerHTML = `
                                <div class="d-flex flex-column align-items-center justify-content-center text-center w-100 h-100 p-2">
                                    <i class="fa-solid fa-ban mb-2 fs-4 text-danger"></i>
                                    <h6 class="fw-bold mb-1 text-light">Sold Out</h6>
                                    <div class="text-secondary small mb-1 fw-semibold">${detailText}</div>
                                    <div class="text-muted" style="font-size: 0.7rem; font-style: italic;">Try another item</div>
                                </div>
                            `;
                            overlay.addEventListener('click', function (e) {
                                e.stopPropagation();
                                e.preventDefault();
                            });
                            card.appendChild(overlay);
                            card.classList.add('opacity-75');
                        } else {
                            if (decBtn) decBtn.disabled = false;
                            if (incBtn) incBtn.disabled = false;
                            if (qtyInput) qtyInput.disabled = false;

                            card.classList.remove('opacity-75');
                        }
                    });
                }
            });
    }

    function loadOrderDetails(orderId) {
        apiFetchOrderItemsDirect(orderId)
            .then(res => {
                if (res.status === 'success' && res.data) {
                    tableCards.forEach(c => c.classList.remove('active'));
                    state.activeTableId = null;
                    state.activeTableNumber = null;
                    extractOrderDetails(res);
                    renderCart();
                    updateAvailability();
                    if (state.deliveryOrdersModal) {
                        state.deliveryOrdersModal.hide();
                    }
                    transitionTo(POS_STATE.ORDER);
                } else {
                    alert('Failed to load order details: ' + (res.message || 'Unknown error'));
                }
            });
    }

    // ── Delivery Orders ──
    function loadActiveDeliveries() {
        const listContainer = document.getElementById('deliveryOrdersList');
        const noDeliveriesMsg = document.getElementById('noDeliveriesMessage');
        const tableElement = document.getElementById('deliveryOrdersTable');

        listContainer.innerHTML = '<tr><td colspan="6" class="text-center"><i class="fa-solid fa-spinner fa-spin me-2"></i>Loading deliveries...</td></tr>';
        noDeliveriesMsg.classList.add('d-none');
        tableElement.classList.remove('d-none');

        fetch('/pos/api/orders/active-deliveries')
            .then(r => r.json())
            .then(res => {
                if (res.status === 'success' && res.data) {
                    if (res.data.length === 0) {
                        listContainer.innerHTML = '';
                        tableElement.classList.add('d-none');
                        noDeliveriesMsg.classList.remove('d-none');
                        return;
                    }

                    let html = '';
                    res.data.forEach(order => {
                        const formattedTime = order.opened_at ? new Date(order.opened_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : 'N/A';
                        html += `
                            <tr>
                                <td><span class="badge bg-secondary">#${order.order_id}</span></td>
                                <td><span class="text-capitalize fw-bold">${order.platform}</span></td>
                                <td><code>${order.external_order_id || 'N/A'}</code></td>
                                <td>${order.item_count} items</td>
                                <td>${formattedTime}</td>
                                <td class="text-end">
                                    <button class="btn btn-sm btn-info btn-load-delivery" data-order-id="${order.order_id}">
                                        <i class="fa-solid fa-cart-arrow-down me-1"></i>Load to POS
                                    </button>
                                </td>
                            </tr>
                        `;
                    });
                    listContainer.innerHTML = html;

                    document.querySelectorAll('.btn-load-delivery').forEach(btn => {
                        btn.addEventListener('click', function () {
                            const orderId = parseInt(this.dataset.orderId);
                            loadOrderDetails(orderId);
                        });
                    });
                } else {
                    listContainer.innerHTML = `<tr><td colspan="6" class="text-center text-danger">Failed to load deliveries: ${res.message || 'Unknown error'}</td></tr>`;
                }
            })
            .catch(err => {
                listContainer.innerHTML = `<tr><td colspan="6" class="text-center text-danger">Error: ${err.message}</td></tr>`;
            });
    }

    document.getElementById('btnDeliveryOrders').addEventListener('click', function () {
        if (state.deliveryOrdersModal) {
            loadActiveDeliveries();
            state.deliveryOrdersModal.show();
        }
    });

    document.getElementById('btnRefreshDeliveries').addEventListener('click', function () {
        loadActiveDeliveries();
    });

    // ── Call availability on load ──
    updateAvailability();
});
