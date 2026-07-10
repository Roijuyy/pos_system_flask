from flask import Blueprint, render_template, redirect, url_for, request, flash, abort
from flask_login import login_required, current_user
from app.decorators import role_required, permission_required
from app.models import Category, MenuItem, Modifier
from app.utils.response import success_response
from app.services.promotion_service import get_active_item_promotion, get_active_category_promotion
from extensions import db

menu_bp = Blueprint('menu', __name__, url_prefix='/menu')


@menu_bp.before_request
def limit_menu_access():
    if request.endpoint == 'menu.public_menu':
        return
    if not current_user.is_authenticated:
        if request.is_json or request.headers.get('Accept') == 'application/json' or request.path.startswith('/api/'):
            from app.utils.response import error_response
            return error_response("Unauthorized", 401)
        return redirect(url_for('auth.login'))


@menu_bp.route('', methods=['GET'])
@login_required
@permission_required('menu', 'manage')
def index():
    """Menu management page — passes categories, items, modifiers to template."""
    categories = Category.query.filter_by(is_active=1).order_by(Category.display_order).all()
    items = MenuItem.query.filter_by(is_active=1).filter(
        (MenuItem.branch_id == current_user.branch_id) | (MenuItem.branch_id.is_(None))
    ).all()
    
    # Attach active promotions
    for cat in categories:
        cat.active_promo = get_active_category_promotion(cat, current_user.branch_id)
        
    for item in items:
        item.active_promo = get_active_item_promotion(item, current_user.branch_id)
        
    modifiers = Modifier.query.filter_by(is_active=1).all()
    from app.models.menu_inventory import Ingredient
    ingredients = Ingredient.query.filter_by(is_active=1, branch_id=current_user.branch_id).all()
    return render_template('admin/menu.html',
                           categories=categories,
                           items=items,
                           modifiers=modifiers,
                           ingredients=ingredients)


@menu_bp.route('/categories', methods=['POST'])
@login_required
@permission_required('menu', 'manage')
def create_category():
    """Creates a new menu category."""
    name = request.form.get('name')
    if name:
        import os
        import time
        from werkzeug.utils import secure_filename
        from flask import current_app

        image_path = None
        if 'image' in request.files:
            file = request.files['image']
            if file and file.filename != '':
                filename = secure_filename(file.filename)
                filename = f"{int(time.time())}_{filename}"
                upload_dir = os.path.join(current_app.root_path, 'static', 'img', 'uploads')
                os.makedirs(upload_dir, exist_ok=True)
                file.save(os.path.join(upload_dir, filename))
                image_path = f"img/uploads/{filename}"

        discount_str = request.form.get('discount')
        discount = 0
        if discount_str and discount_str.strip():
            try:
                discount = int(discount_str.strip())
            except ValueError:
                discount = 0

        cat = Category(name=name, image_path=image_path, is_active=1, discount=discount)
        db.session.add(cat)
        db.session.commit()
        flash('Category created', 'success')
    return redirect(url_for('menu.index'))


@menu_bp.route('/categories/<int:id>/edit', methods=['POST'])
@login_required
@permission_required('menu', 'manage')
def edit_category(id):
    """Edits an existing category."""
    cat = db.session.get(Category, id)
    if cat is None: abort(404)
    cat.name = request.form.get('name', cat.name)
    
    discount_str = request.form.get('discount')
    discount = 0
    if discount_str and discount_str.strip():
        try:
            discount = int(discount_str.strip())
        except ValueError:
            discount = 0
    cat.discount = discount

    import os
    import time
    from werkzeug.utils import secure_filename
    from flask import current_app
    
    if 'image' in request.files:
        file = request.files['image']
        if file and file.filename != '':
            filename = secure_filename(file.filename)
            filename = f"{int(time.time())}_{filename}"
            upload_dir = os.path.join(current_app.root_path, 'static', 'img', 'uploads')
            os.makedirs(upload_dir, exist_ok=True)
            file.save(os.path.join(upload_dir, filename))
            cat.image_path = f"img/uploads/{filename}"
            
    db.session.commit()
    flash('Category updated', 'success')
    return redirect(url_for('menu.index'))


@menu_bp.route('/categories/<int:id>/delete', methods=['POST'])
@login_required
@permission_required('menu', 'manage')
def delete_category(id):
    """Soft-deletes a category."""
    cat = db.session.get(Category, id)
    if cat is None: abort(404)
    cat.is_active = 0
    db.session.commit()
    flash('Category removed', 'success')
    return redirect(url_for('menu.index'))


@menu_bp.route('/items', methods=['POST'])
@login_required
@permission_required('menu', 'manage')
def create_item():
    """Creates a new menu item."""
    from app.utils.money import display_to_cents
    name = request.form.get('name')
    category_id = request.form.get('category_id', type=int)
    price = request.form.get('price')
    if name and category_id and price:
        import os
        import time
        from werkzeug.utils import secure_filename
        from flask import current_app

        image_path = None
        if 'image' in request.files:
            file = request.files['image']
            if file and file.filename != '':
                filename = secure_filename(file.filename)
                filename = f"{int(time.time())}_{filename}"
                upload_dir = os.path.join(current_app.root_path, 'static', 'img', 'uploads')
                os.makedirs(upload_dir, exist_ok=True)
                file.save(os.path.join(upload_dir, filename))
                image_path = f"img/uploads/{filename}"

        discount_str = request.form.get('discount')
        discount = 0
        if discount_str and discount_str.strip():
            try:
                discount = int(discount_str.strip())
            except ValueError:
                discount = 0

        item = MenuItem(
            name=name,
            category_id=category_id,
            price_cents=display_to_cents(price),
            branch_id=current_user.branch_id,
            image_path=image_path,
            is_active=1,
            is_available=1,
            discount=discount
        )
        db.session.add(item)
        db.session.commit()
        flash('Item created', 'success')
    return redirect(url_for('menu.index'))


@menu_bp.route('/items/<int:id>/edit', methods=['POST'])
@login_required
@permission_required('menu', 'manage')
def edit_item(id):
    """Edits an existing menu item."""
    from app.utils.money import display_to_cents
    item = db.session.get(MenuItem, id)
    if item is None: abort(404)
    if item.branch_id is not None and item.branch_id != current_user.branch_id:
        abort(403)
    item.name = request.form.get('name', item.name)
    price = request.form.get('price')
    if price:
        item.price_cents = display_to_cents(price)
    cat_id = request.form.get('category_id', type=int)
    if cat_id:
        item.category_id = cat_id

    discount_str = request.form.get('discount')
    discount = 0
    if discount_str and discount_str.strip():
        try:
            discount = int(discount_str.strip())
        except ValueError:
            discount = 0
    item.discount = discount

    import os
    import time
    from werkzeug.utils import secure_filename
    from flask import current_app

    if 'image' in request.files:
        file = request.files['image']
        if file and file.filename != '':
            filename = secure_filename(file.filename)
            filename = f"{int(time.time())}_{filename}"
            upload_dir = os.path.join(current_app.root_path, 'static', 'img', 'uploads')
            os.makedirs(upload_dir, exist_ok=True)
            file.save(os.path.join(upload_dir, filename))
            item.image_path = f"img/uploads/{filename}"

    db.session.commit()
    flash('Item updated', 'success')
    return redirect(url_for('menu.index'))


@menu_bp.route('/items/<int:id>/toggle', methods=['POST'])
@login_required
@permission_required('menu', 'manage')
def toggle_item(id):
    """Toggles item availability."""
    item = db.session.get(MenuItem, id)
    if item is None: abort(404)
    if item.branch_id is not None and item.branch_id != current_user.branch_id:
        abort(403)
    item.is_available_manual = 0 if item.is_available_manual else 1
    if item.is_available_manual == 0:
        item.is_available = 0
    else:
        from app.services.inventory_service import get_menu_item_max_qty
        if get_menu_item_max_qty(item.item_id) > 0:
            item.is_available = 1
        else:
            item.is_available = 0
    db.session.commit()
    return success_response({'is_available': item.is_available_manual})


@menu_bp.route('/items/<int:id>/delete', methods=['POST'])
@login_required
@permission_required('menu', 'manage')
def delete_item(id):
    """Soft-deletes a menu item."""
    item = db.session.get(MenuItem, id)
    if item is None: abort(404)
    if item.branch_id is not None and item.branch_id != current_user.branch_id:
        abort(403)
    item.is_active = 0
    db.session.commit()
    flash('Item removed', 'success')
    return redirect(url_for('menu.index'))


@menu_bp.route('/items/<int:id>/recipe', methods=['GET'])
@login_required
@permission_required('menu', 'manage')
def get_recipe(id):
    item = db.session.get(MenuItem, id)
    if item is None: abort(404)
    if item.branch_id is not None and item.branch_id != current_user.branch_id:
        abort(403)
    from app.services.inventory_service import get_active_recipe_version
    from datetime import datetime
    version = get_active_recipe_version(id, datetime.utcnow())
    if not version:
        return success_response({'ingredients': []})
    ingredients_data = []
    for ii in version.ingredients:
        ingredients_data.append({
            'ingredient_id': ii.ingredient_id,
            'name': ii.ingredient.name if ii.ingredient else f"Ingredient {ii.ingredient_id}",
            'unit': ii.ingredient.unit if ii.ingredient else '',
            'qty_used': float(ii.qty_used)
        })
    return success_response({'ingredients': ingredients_data})


@menu_bp.route('/items/<int:id>/recipe', methods=['POST'])
@login_required
@permission_required('menu', 'manage')
def update_recipe(id):
    item = db.session.get(MenuItem, id)
    if item is None: abort(404)
    if item.branch_id is not None and item.branch_id != current_user.branch_id:
        from app.utils.response import error_response
        return error_response("Unauthorized", 403)
    data = request.json
    if isinstance(data, dict):
        ingredients_list = data.get('ingredients', [])
    else:
        ingredients_list = data or []
    try:
        from app.services.inventory_service import update_menu_item_recipe
        update_menu_item_recipe(id, ingredients_list, current_user.employee_id)
        return success_response({'message': 'Recipe updated successfully'})
    except Exception as e:
        from app.utils.response import error_response
        return error_response(str(e))


@menu_bp.route('/api/items/availability', methods=['GET'])
@login_required
def get_menu_items_availability():
    if not (current_user.has_permission('menu', 'view') or current_user.has_permission('pos', 'view')):
        from app.utils.response import error_response
        return error_response("Forbidden: Insufficient Permissions", 403)

    from app.models.menu_inventory import MenuItem
    from app.services.inventory_service import get_menu_item_max_qty, get_shortage_ingredient
    
    exclude_order_id = request.args.get('order_id', type=int)
    items = MenuItem.query.filter_by(is_active=1).filter(
        (MenuItem.branch_id == current_user.branch_id) | (MenuItem.branch_id.is_(None))
    ).all()
    result = []
    for item in items:
        if item.is_available_manual == 0:
            max_qty = 0
            shortage = None
        else:
            max_qty = get_menu_item_max_qty(item.item_id, exclude_order_id=exclude_order_id)
            shortage = None
            if max_qty == 0:
                shortage = get_shortage_ingredient(item.item_id, exclude_order_id=exclude_order_id)
        result.append({
            'item_id': item.item_id,
            'is_available': int(item.is_available),
            'max_qty': max_qty,
            'shortage_ingredient': shortage
        })
    return success_response(result)


@menu_bp.route('/modifiers', methods=['POST'])
@login_required
@permission_required('menu', 'manage')
def create_modifier():
    """Creates a new modifier."""
    from app.utils.money import display_to_cents
    name = request.form.get('name')
    price = request.form.get('price', '0')
    group = request.form.get('group_name', '')
    if name:
        mod = Modifier(name=name, price_cents=display_to_cents(price), group_name=group, is_active=1)
        db.session.add(mod)
        db.session.commit()
    return success_response()


@menu_bp.route('/api/categories', methods=['GET'])
@login_required
@permission_required('menu', 'view')
def api_categories():
    """Returns categories as JSON for AJAX consumers."""
    cats = Category.query.filter_by(is_active=1).order_by(Category.display_order).all()
    return success_response([{
        'category_id': c.category_id,
        'name': c.name,
        'item_count': len(c.items)
    } for c in cats])


@menu_bp.route('/public', methods=['GET'])
@menu_bp.route('/public/<int:table_number>', methods=['GET'])
def public_menu(table_number=None):
    """Public-facing menu for QR code scanning. No login required."""
    categories = Category.query.filter_by(is_active=1).order_by(Category.display_order).all()
    items = MenuItem.query.filter_by(is_active=1, is_available=1).all()
    return render_template('app/public_menu.html',
                           categories=categories,
                           items=items,
                           table_number=table_number)


@menu_bp.route('/modifiers/<int:id>/edit', methods=['POST'])
@login_required
@permission_required('menu', 'manage')
def edit_modifier(id):
    """Edits an existing modifier."""
    from app.utils.money import display_to_cents
    mod = db.session.get(Modifier, id)
    if mod is None:
        abort(404)
    mod.name = request.form.get('name', mod.name)
    price = request.form.get('price', '0')
    mod.price_cents = display_to_cents(price)
    mod.group_name = request.form.get('group_name', mod.group_name or '')
    mod.modifier_type = request.form.get('modifier_type', mod.modifier_type or 'add')
    db.session.commit()
    flash('Modifier updated', 'success')
    return redirect(url_for('menu.index'))


@menu_bp.route('/modifiers/<int:id>/delete', methods=['POST'])
@login_required
@permission_required('menu', 'manage')
def delete_modifier(id):
    """Soft-deletes a modifier."""
    mod = db.session.get(Modifier, id)
    if mod is None:
        abort(404)
    mod.is_active = 0
    db.session.commit()
    flash('Modifier removed', 'success')
    return redirect(url_for('menu.index'))


@menu_bp.route('/api/modifiers', methods=['GET'])
@login_required
def api_modifiers():
    """Returns all active modifiers as JSON for POS consumption."""
    if not (current_user.has_permission('menu', 'view') or current_user.has_permission('pos', 'view')):
        from app.utils.response import error_response
        return error_response("Forbidden", 403)
    mods = Modifier.query.filter_by(is_active=1).order_by(Modifier.group_name, Modifier.display_order).all()
    return success_response([m.to_dict() for m in mods])


@menu_bp.route('/api/items/<int:item_id>/modifiers', methods=['GET'])
@login_required
def api_item_modifiers(item_id):
    """Returns modifiers assigned to a specific menu item."""
    if not (current_user.has_permission('menu', 'view') or current_user.has_permission('pos', 'view')):
        from app.utils.response import error_response
        return error_response("Forbidden", 403)
    from app.models import MenuItemModifier
    links = MenuItemModifier.query.filter_by(item_id=item_id).all()
    mod_ids = [l.modifier_id for l in links]
    mods = Modifier.query.filter(Modifier.modifier_id.in_(mod_ids), Modifier.is_active == 1)\
        .order_by(Modifier.group_name, Modifier.display_order).all() if mod_ids else []
    return success_response([m.to_dict() for m in mods])


@menu_bp.route('/items/<int:item_id>/modifiers', methods=['POST'])
@login_required
@permission_required('menu', 'manage')
def assign_item_modifiers(item_id):
    """Assigns modifiers to a menu item. Expects JSON body { modifier_ids: [1,2,3] }."""
    from app.models import MenuItemModifier
    item = db.session.get(MenuItem, item_id)
    if item is None:
        abort(404)

    data = request.json
    modifier_ids = data.get('modifier_ids', [])

    # Remove existing assignments
    MenuItemModifier.query.filter_by(item_id=item_id).delete()

    # Add new ones
    for mod_id in modifier_ids:
        db.session.add(MenuItemModifier(item_id=item_id, modifier_id=mod_id))

    db.session.commit()
    return success_response({'message': 'Modifiers assigned successfully'})

