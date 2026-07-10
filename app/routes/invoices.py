from flask import Blueprint, render_template, request, redirect, url_for, flash, abort
from flask_login import login_required, current_user
from app.services import invoice_service
from app.utils.response import success_response, error_response
from app.models import Invoice
from extensions import db

invoices_bp = Blueprint('invoices', __name__, url_prefix='/invoices')


def check_invoice_permission(action='view'):
    """Helper to check permissions for invoices.
    
    'view': requires 'pos:view' or 'reports:sales'
    'void': requires 'pos:void_bill' or 'reports:sales'
    """
    if not current_user.is_authenticated:
        return False
    if action == 'void':
        return current_user.has_permission('pos', 'void_bill') or current_user.has_permission('reports', 'sales')
    return current_user.has_permission('pos', 'view') or current_user.has_permission('reports', 'sales')


def get_layout_template():
    """Determines which base layout to extend (admin layout vs app/POS layout)."""
    layout = request.args.get('layout')
    if not layout:
        # Default based on role
        if current_user.role in ('admin', 'manager'):
            return 'base/admin_base.html'
        return 'base/app_base.html'
    return 'base/admin_base.html' if layout == 'admin' else 'base/app_base.html'


@invoices_bp.route('', methods=['GET'])
@login_required
def index():
    """Invoices list page (HTML)."""
    if not check_invoice_permission('view'):
        abort(403)

    page = request.args.get('page', 1, type=int)
    status = request.args.get('status', None)
    date_from = request.args.get('date_from', None)
    date_to = request.args.get('date_to', None)
    search = request.args.get('search', None)
    layout = request.args.get('layout')

    result = invoice_service.list_invoices(
        branch_id=current_user.branch_id,
        page=page,
        per_page=20,
        status=status,
        date_from=date_from,
        date_to=date_to,
        search=search,
    )

    layout_template = get_layout_template()

    return render_template('app/invoices.html',
                           invoices=result['invoices'],
                           total=result['total'],
                           page=result['page'],
                           pages=result['pages'],
                           current_status=status,
                           current_date_from=date_from,
                           current_date_to=date_to,
                           current_search=search,
                           layout_template=layout_template,
                           current_layout=layout or '')


@invoices_bp.route('/<int:id>', methods=['GET'])
@login_required
def detail(id):
    """Invoice detail page (HTML)."""
    if not check_invoice_permission('view'):
        abort(403)

    invoice = db.session.get(Invoice, id)
    if not invoice:
        abort(404)
    if invoice.branch_id != current_user.branch_id:
        abort(403)

    try:
        data = invoice_service.get_invoice(id)
    except ValueError:
        abort(404)

    layout_template = get_layout_template()
    layout = request.args.get('layout', '')

    # Check if this user is allowed to void invoices
    can_void = check_invoice_permission('void')

    return render_template('app/invoice_detail.html',
                           invoice=data,
                           layout_template=layout_template,
                           current_layout=layout,
                           can_void=can_void)


@invoices_bp.route('/api/list', methods=['GET'])
@login_required
def api_list():
    """JSON API for invoice listing with search, date filter, pagination."""
    if not check_invoice_permission('view'):
        return error_response("Forbidden: Insufficient Permissions", 403)

    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 20, type=int)
    status = request.args.get('status', None)
    date_from = request.args.get('date_from', None)
    date_to = request.args.get('date_to', None)
    search = request.args.get('search', None)

    result = invoice_service.list_invoices(
        branch_id=current_user.branch_id,
        page=page,
        per_page=min(per_page, 100),
        status=status,
        date_from=date_from,
        date_to=date_to,
        search=search,
    )

    return success_response(result)


@invoices_bp.route('/api/<int:id>', methods=['GET'])
@login_required
def api_detail(id):
    """JSON API for single invoice detail."""
    if not check_invoice_permission('view'):
        return error_response("Forbidden: Insufficient Permissions", 403)

    invoice = db.session.get(Invoice, id)
    if not invoice:
        return error_response("Invoice not found", 404)
    if invoice.branch_id != current_user.branch_id:
        return error_response("Unauthorized", 403)

    try:
        data = invoice_service.get_invoice(id)
        return success_response(data)
    except ValueError as e:
        return error_response(str(e), 404)


@invoices_bp.route('/api/<int:id>/void', methods=['POST'])
@login_required
def api_void(id):
    """Void an invoice."""
    if not check_invoice_permission('void'):
        return error_response("Forbidden: Insufficient Permissions", 403)

    invoice = db.session.get(Invoice, id)
    if not invoice:
        return error_response("Invoice not found", 404)
    if invoice.branch_id != current_user.branch_id:
        return error_response("Unauthorized", 403)

    try:
        invoice_service.void_invoice(id, current_user.employee_id)
        return success_response({"message": "Invoice voided successfully"})
    except ValueError as e:
        return error_response(str(e))


@invoices_bp.route('/<int:id>/print', methods=['GET'])
@login_required
def print_invoice(id):
    """Printable invoice/receipt view."""
    if not check_invoice_permission('view'):
        abort(403)

    invoice = db.session.get(Invoice, id)
    if not invoice:
        abort(404)
    if invoice.branch_id != current_user.branch_id:
        abort(403)

    try:
        data = invoice_service.get_invoice(id)
    except ValueError:
        abort(404)

    # Fetch branch details for printing header info
    from app.models import Branch
    branch = db.session.get(Branch, invoice.branch_id)
    branch_info = {
        'name': branch.name if branch else 'Aura Restaurant',
        'location': branch.location if branch else 'Main Branch',
        'phone': branch.phone if branch else ''
    }

    # Fetch table number if dine-in order
    table_number = 'N/A'
    pax = 1
    if invoice.order:
        pax = invoice.order.pax or 1
        if invoice.order.table:
            table_number = invoice.order.table.table_number

    # Calculate VAT/Tax breakdown and service charge if applicable
    # We will simulate a standard professional tax invoice/receipt format:
    # Tax Subtotal (excluding VAT), VAT (included or added), Grand Total.
    return render_template('app/invoice_print.html', 
                           invoice=data, 
                           branch=branch_info,
                           table_number=table_number,
                           pax=pax)

