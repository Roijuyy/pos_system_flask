// state.js
export const POS_STATE = {
    FLOOR: 'floor',
    ORDER: 'order'
};

export const state = {
    currentState: POS_STATE.FLOOR,
    activeTableId: null,
    activeTableNumber: null,
    activeOrderId: null,
    activeOrderType: 'dine_in',
    currentCartItems: [],
    paymentModal: null,
    discountModal: null,
    deliveryOrdersModal: null,
    splitModal: null,
    transferModal: null,
    noteModal: null,
    reservationOffcanvas: null,
    activeDiscountCents: 0,
    activePromoDiscountCents: 0,
    activePromoCode: null,
    activeOrderPax: '--',
    activeOrderOpenedAt: null,
    activeOrderNote: "",
    activeOrderPaidCents: 0,
    activeOrderBalanceCents: 0,
    isSplitPayment: false,
    splitTotalParts: 1,
    splitCurrentPartIndex: 1,
    splitAmountPerPart: 0,
    timerInterval: null,
    orderStartTime: null,
    currentOpenTableId: null
};

// Global config variables
export const config = {
    CSRF_TOKEN: '',
    STAFF_NAME: 'Cashier'
};
