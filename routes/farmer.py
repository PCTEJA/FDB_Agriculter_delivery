"""
routes/farmer.py — Farmer Blueprint
Handles: Profile setup, Product CRUD, Inventory Logs, Order acceptance
"""

from flask import (Blueprint, render_template, redirect, url_for,
                   flash, request, jsonify)
from flask_login import login_required, current_user
from functools import wraps
from models import (db, Product, FarmerProfile, Category,
                    InventoryLog, VendorOrder, OrderStatus)

farmer_bp = Blueprint('farmer', __name__)


def farmer_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not current_user.is_authenticated or not current_user.has_role('Farmer'):
            flash('Access denied: Farmer account required.', 'danger')
            return redirect(url_for('main.index')), 403
        return f(*args, **kwargs)
    return login_required(decorated)


def profile_complete_required(f):
    """Blocks product management until farmer profile is complete."""
    @wraps(f)
    def decorated(*args, **kwargs):
        profile = current_user.farmer_profile
        if not profile or not profile.is_profile_complete:
            flash('Please complete your farm profile before managing products.', 'warning')
            return redirect(url_for('farmer.profile'))
        return f(*args, **kwargs)
    return decorated


# ── Dashboard ─────────────────────────────────────────────────────────────────
@farmer_bp.route('/dashboard')
@farmer_required
def dashboard():
    profile = current_user.farmer_profile
    if not profile:
        flash('Profile not found. Please contact support.', 'danger')
        return redirect(url_for('main.index'))

    products_active = profile.products.filter_by(is_active=True).count()
    total_products  = profile.products.count()

    # Pending vendor orders for this farmer
    pending_orders = (
        VendorOrder.query
        .join(OrderStatus)
        .filter(
            VendorOrder.farmer_profile_id == profile.profile_id,
            OrderStatus.name == 'Pending'
        )
        .order_by(VendorOrder.created_at.desc())
        .limit(10)
        .all()
    )

    recent_logs = (
        InventoryLog.query
        .join(Product)
        .filter(Product.farmer_profile_id == profile.profile_id)
        .order_by(InventoryLog.created_at.desc())
        .limit(10)
        .all()
    )

    return render_template(
        'farmer/dashboard.html',
        profile=profile,
        products_active=products_active,
        total_products=total_products,
        pending_orders=pending_orders,
        recent_logs=recent_logs
    )


# ── Farm Profile ──────────────────────────────────────────────────────────────
@farmer_bp.route('/profile', methods=['GET', 'POST'])
@farmer_required
def profile():
    fp = current_user.farmer_profile
    if not fp:
        fp = FarmerProfile(user=current_user)
        db.session.add(fp)

    if request.method == 'POST':
        fp.farm_name   = request.form.get('farm_name', '').strip()
        fp.address_text = request.form.get('address_text', '').strip()
        fp.bio         = request.form.get('bio', '').strip()
        try:
            fp.latitude  = float(request.form.get('latitude', 0))
            fp.longitude = float(request.form.get('longitude', 0))
        except (ValueError, TypeError):
            flash('Invalid coordinates.', 'danger')
            return render_template('farmer/profile.html', profile=fp)

        fp.is_accepting_orders = 'is_accepting_orders' in request.form
        fp.is_profile_complete = bool(fp.farm_name and fp.latitude and fp.longitude)
        db.session.commit()
        flash('Profile updated successfully!', 'success')
        return redirect(url_for('farmer.dashboard'))

    return render_template('farmer/profile.html', profile=fp)


@farmer_bp.route('/toggle-availability', methods=['POST'])
@farmer_required
def toggle_availability():
    fp = current_user.farmer_profile
    fp.toggle_availability()
    db.session.commit()
    status = 'accepting' if fp.is_accepting_orders else 'not accepting'
    flash(f'You are now {status} orders.', 'info')
    return redirect(url_for('farmer.dashboard'))


# ── Products ──────────────────────────────────────────────────────────────────
@farmer_bp.route('/products')
@farmer_required
@profile_complete_required
def products():
    fp       = current_user.farmer_profile
    products = fp.products.order_by(Product.created_at.desc()).all()
    return render_template('farmer/products.html', products=products)


@farmer_bp.route('/products/new', methods=['GET', 'POST'])
@farmer_required
@profile_complete_required
def product_new():
    categories = Category.query.all()
    fp = current_user.farmer_profile

    if request.method == 'POST':
        name        = request.form.get('name', '').strip()
        description = request.form.get('description', '').strip()
        category_id = request.form.get('category_id', type=int)
        unit_type   = request.form.get('unit_type', 'kg')
        image_url   = request.form.get('image_url', '').strip()

        try:
            price = float(request.form.get('price_per_unit', 0))
            stock = float(request.form.get('current_stock_quantity', 0))
        except (ValueError, TypeError):
            flash('Price and stock must be valid numbers.', 'danger')
            return render_template('farmer/product_form.html', categories=categories, product=None)

        if price < 0 or stock < 0:
            flash('Price and stock cannot be negative.', 'danger')
            return render_template('farmer/product_form.html', categories=categories, product=None)

        # Duplicate name check
        existing = Product.query.filter_by(
            farmer_profile_id=fp.profile_id, name=name
        ).first()
        if existing:
            flash(f'Duplicate product name: "{name}" already exists in your inventory.', 'danger')
            return render_template('farmer/product_form.html', categories=categories, product=None)

        product = Product(
            farmer_profile_id=fp.profile_id,
            category_id=category_id,
            name=name,
            description=description,
            price_per_unit=price,
            unit_type=unit_type,
            current_stock_quantity=stock,
            image_url=image_url or None
        )
        db.session.add(product)
        db.session.flush()

        # Log initial harvest
        if stock > 0:
            log = InventoryLog(
                product_id=product.product_id,
                change_amount=stock,
                reason='HARVEST'
            )
            db.session.add(log)

        db.session.commit()
        flash(f'Product "{name}" created successfully!', 'success')
        return redirect(url_for('farmer.products'))

    return render_template('farmer/product_form.html', categories=categories, product=None)


@farmer_bp.route('/products/<product_id>/edit', methods=['GET', 'POST'])
@farmer_required
@profile_complete_required
def product_edit(product_id):
    fp      = current_user.farmer_profile
    product = Product.query.filter_by(
        product_id=product_id, farmer_profile_id=fp.profile_id
    ).first_or_404()
    categories = Category.query.all()

    if request.method == 'POST':
        try:
            new_price = float(request.form.get('price_per_unit', 0))
            new_stock = float(request.form.get('current_stock_quantity', 0))
        except (ValueError, TypeError):
            flash('Invalid price or stock value.', 'danger')
            return render_template('farmer/product_form.html', categories=categories, product=product)

        if new_price < 0 or new_stock < 0:
            flash('Price and stock cannot be negative.', 'danger')
            return render_template('farmer/product_form.html', categories=categories, product=product)

        product.name        = request.form.get('name', product.name).strip()
        product.description = request.form.get('description', '').strip()
        product.category_id = request.form.get('category_id', type=int)
        product.unit_type   = request.form.get('unit_type', 'kg')
        product.price_per_unit = new_price
        product.current_stock_quantity = new_stock

        new_image = request.form.get('image_url', '').strip()
        if new_image:
            product.image_url = new_image

        db.session.commit()
        flash('Product updated successfully!', 'success')
        return redirect(url_for('farmer.products'))

    return render_template('farmer/product_form.html', categories=categories, product=product)


@farmer_bp.route('/products/<product_id>/delete', methods=['POST'])
@farmer_required
def product_delete(product_id):
    fp      = current_user.farmer_profile
    product = Product.query.filter_by(
        product_id=product_id, farmer_profile_id=fp.profile_id
    ).first_or_404()
    product.soft_delete()
    db.session.commit()
    flash(f'"{product.name}" has been removed from your listings.', 'info')
    return redirect(url_for('farmer.products'))


# ── Inventory Logs ────────────────────────────────────────────────────────────
@farmer_bp.route('/inventory')
@farmer_required
def inventory():
    fp   = current_user.farmer_profile
    logs = (
        InventoryLog.query
        .join(Product)
        .filter(Product.farmer_profile_id == fp.profile_id)
        .order_by(InventoryLog.created_at.desc())
        .limit(100)
        .all()
    )
    return render_template('farmer/inventory.html', logs=logs)


@farmer_bp.route('/inventory/log', methods=['POST'])
@farmer_required
def log_inventory():
    """Manual harvest or spoilage log entry by farmer."""
    fp         = current_user.farmer_profile
    product_id = request.form.get('product_id')
    reason     = request.form.get('reason', 'HARVEST')   # HARVEST | SPOILAGE
    try:
        amount = float(request.form.get('amount', 0))
    except (ValueError, TypeError):
        flash('Invalid amount.', 'danger')
        return redirect(url_for('farmer.inventory'))

    if reason not in ('HARVEST', 'SPOILAGE'):
        flash('Invalid reason.', 'danger')
        return redirect(url_for('farmer.inventory'))

    product = Product.query.filter_by(
        product_id=product_id, farmer_profile_id=fp.profile_id
    ).first_or_404()

    delta = amount if reason == 'HARVEST' else -amount
    try:
        product.update_stock(delta=delta, reason=reason)
        db.session.commit()
        flash(f'Inventory log recorded: {reason} {amount} {product.unit_type}', 'success')
    except ValueError as e:
        db.session.rollback()
        flash(str(e), 'danger')

    return redirect(url_for('farmer.inventory'))


# ── Vendor Orders (Farmer's incoming orders) ──────────────────────────────────
@farmer_bp.route('/orders')
@farmer_required
def orders():
    fp = current_user.farmer_profile
    vo_list = (
        VendorOrder.query
        .filter_by(farmer_profile_id=fp.profile_id)
        .order_by(VendorOrder.created_at.desc())
        .all()
    )
    return render_template('farmer/orders.html', vendor_orders=vo_list)


@farmer_bp.route('/orders/<vo_id>')
@farmer_required
def order_detail(vo_id):
    fp = current_user.farmer_profile
    vo = VendorOrder.query.filter_by(
        vendor_order_id=vo_id, farmer_profile_id=fp.profile_id
    ).first_or_404()
    return render_template('farmer/order_detail.html', vo=vo)


@farmer_bp.route('/orders/<vo_id>/accept', methods=['POST'])
@farmer_required
def order_accept(vo_id):
    fp      = current_user.farmer_profile
    vo      = VendorOrder.query.filter_by(
        vendor_order_id=vo_id, farmer_profile_id=fp.profile_id
    ).first_or_404()
    accepted = OrderStatus.query.filter_by(name='Accepted').first()
    if accepted:
        vo.current_status_id = accepted.status_id
        db.session.commit()
        flash('Order accepted.', 'success')
    return redirect(url_for('farmer.orders'))


@farmer_bp.route('/orders/<vo_id>/reject', methods=['POST'])
@farmer_required
def order_reject(vo_id):
    fp      = current_user.farmer_profile
    vo      = VendorOrder.query.filter_by(
        vendor_order_id=vo_id, farmer_profile_id=fp.profile_id
    ).first_or_404()
    rejected = OrderStatus.query.filter_by(name='Rejected').first()
    if rejected:
        vo.current_status_id = rejected.status_id
        # Restore stock
        for item in vo.order_items:
            item.product.update_stock(
                delta=float(item.quantity_ordered),
                reason='ORDER',
                order_id=vo.master_order_id
            )
        db.session.commit()
        flash('Order rejected and stock restored.', 'info')
    return redirect(url_for('farmer.orders'))


# ── Analytics ─────────────────────────────────────────────────────────────────

@farmer_bp.route('/analytics')
@farmer_required
def analytics():
    """Full analytics dashboard page."""
    fp   = current_user.farmer_profile
    days = request.args.get('days', 30, type=int)
    if days not in (7, 30, 90, 365):
        days = 30
    return render_template('farmer/analytics.html', profile=fp, days=days)


@farmer_bp.route('/api/analytics')
@farmer_required
def api_analytics():
    """
    JSON endpoint consumed by Chart.js on the analytics page.
    Query param: days=7|30|90|365
    """
    from services.analytics_service import get_full_analytics
    fp   = current_user.farmer_profile
    days = request.args.get('days', 30, type=int)
    if days not in (7, 30, 90, 365):
        days = 30
    try:
        data = get_full_analytics(fp.profile_id, days)
        return jsonify(data)
    except Exception as e:
        import logging
        logging.getLogger(__name__).error(f'[ANALYTICS] {e}')
        return jsonify({'error': 'Analytics query failed.'}), 500


@farmer_bp.route('/api/kpis')
@farmer_required
def api_kpis():
    """Lightweight KPI endpoint for the dashboard header cards."""
    from services.analytics_service import get_kpi_summary, get_weekly_comparison, get_low_stock_alerts
    fp = current_user.farmer_profile
    return jsonify({
        'kpis':    get_kpi_summary(fp.profile_id, days=30),
        'weekly':  get_weekly_comparison(fp.profile_id),
        'alerts':  get_low_stock_alerts(fp.profile_id),
    })

"""
Patch for routes/farmer.py
===========================
Add these two routes to the farmer blueprint.
They allow farmers to mark their own vendor orders as
'Shipped' or 'Delivered'. Admin retains full override
for all other statuses (Pending → Accepted → Cancelled, etc.)

Where to add: paste BEFORE the final line of routes/farmer.py
"""

# ── Farmer-accessible order status updates ─────────────────────────────────────
# Farmers can advance their OWN orders to Shipped or Delivered only.
# All other status changes (override, cancel, etc.) remain admin-only.

@farmer_bp.route('/orders/<vo_id>/ship', methods=['POST'])
@farmer_required
def order_ship(vo_id):
    """Farmer marks their vendor order as Shipped."""
    from models import db, VendorOrder, OrderStatus, FarmerProfile

    fp = current_user.farmer_profile
    vo = VendorOrder.query.filter_by(
        vendor_order_id=vo_id,
        farmer_profile_id=fp.profile_id,
    ).first_or_404()

    # Only allow shipping if currently Accepted
    accepted = OrderStatus.query.filter_by(name='Accepted').first()
    shipped  = OrderStatus.query.filter_by(name='Shipped').first()

    if not accepted or not shipped:
        flash('Order status configuration error. Contact admin.', 'danger')
        return redirect(url_for('farmer.orders'))

    if vo.current_status_id != accepted.status_id:
        flash('Only Accepted orders can be marked as Shipped.', 'warning')
        return redirect(url_for('farmer.orders'))

    vo.current_status_id = shipped.status_id
    db.session.commit()
    flash(f'Order #{vo_id[:8].upper()} marked as Shipped. ✓', 'success')
    return redirect(url_for('farmer.orders'))


@farmer_bp.route('/orders/<vo_id>/deliver', methods=['POST'])
@farmer_required
def order_deliver(vo_id):
    """Farmer marks their vendor order as Delivered."""
    from models import db, VendorOrder, OrderStatus, FarmerProfile

    fp = current_user.farmer_profile
    vo = VendorOrder.query.filter_by(
        vendor_order_id=vo_id,
        farmer_profile_id=fp.profile_id,
    ).first_or_404()

    # Only allow delivery if currently Shipped
    shipped   = OrderStatus.query.filter_by(name='Shipped').first()
    delivered = OrderStatus.query.filter_by(name='Delivered').first()

    if not shipped or not delivered:
        flash('Order status configuration error. Contact admin.', 'danger')
        return redirect(url_for('farmer.orders'))

    if vo.current_status_id != shipped.status_id:
        flash('Only Shipped orders can be marked as Delivered.', 'warning')
        return redirect(url_for('farmer.orders'))

    vo.current_status_id = delivered.status_id
    db.session.commit()
    flash(f'Order #{vo_id[:8].upper()} marked as Delivered. ✓', 'success')
    return redirect(url_for('farmer.orders'))

