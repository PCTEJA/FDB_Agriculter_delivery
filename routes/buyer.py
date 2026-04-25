"""
routes/buyer.py — Buyer Blueprint
Handles: Dashboard, Product Discovery (Geolocation), Cart, Order Placement
"""

from flask import (Blueprint, render_template, redirect, url_for,
                   flash, request, jsonify, session)
from flask_login import login_required, current_user
from functools import wraps
from werkzeug.exceptions import abort
from models import (db, Product, FarmerProfile, Category,
                    MasterOrder, VendorOrder, OrderItem, OrderStatus, FarmerRating)
from sqlalchemy import func, select

buyer_bp = Blueprint('buyer', __name__)


def buyer_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not current_user.is_authenticated or not current_user.has_role('Buyer'):
            flash('Access denied: Buyer account required.', 'danger')
            return redirect(url_for('main.index')), 403
        return f(*args, **kwargs)
    return login_required(decorated)


# ── Dashboard ─────────────────────────────────────────────────────────────────
@buyer_bp.route('/dashboard')
@buyer_required
def dashboard():
    recent_orders = MasterOrder.query.filter_by(
        buyer_user_id=current_user.user_id
    ).order_by(MasterOrder.created_at.desc()).limit(5).all()

    categories = Category.query.filter_by(parent_id=None).all()

    # Featured products (active, in-stock, farmer accepting)
    featured = (
        Product.query
        .join(FarmerProfile)
        .filter(
            Product.is_active == True,
            Product.current_stock_quantity > 0,
            FarmerProfile.is_accepting_orders == True,
            FarmerProfile.is_profile_complete == True
        )
        .order_by(func.random())
        .limit(8)
        .all()
    )

    return render_template(
        'buyer/dashboard.html',
        recent_orders=recent_orders,
        categories=categories,
        featured=featured
    )


# ── Discover (Geolocation-based search) ──────────────────────────────────────
@buyer_bp.route('/discover')
@buyer_required
def discover():
    categories = Category.query.filter_by(parent_id=None).all()
    return render_template('buyer/discover.html', categories=categories)


@buyer_bp.route('/api/nearby-farmers')
@buyer_required
def api_nearby_farmers():
    """
    Returns farmers within `radius_km` of the buyer's coordinates.
    Uses Haversine-approximation via Python (swap to ST_Distance_Sphere for MySQL).
    Query params: lat, lng, radius_km (default 50), category_id, min_rating
    """
    try:
        lat        = float(request.args.get('lat', 0))
        lng        = float(request.args.get('lng', 0))
        radius_km  = float(request.args.get('radius_km', 50))
        category_id = request.args.get('category_id')
        min_rating  = float(request.args.get('min_rating', 0))
    except (TypeError, ValueError):
        return jsonify({'error': 'Invalid parameters'}), 400

    farmers = FarmerProfile.query.filter(
        FarmerProfile.is_accepting_orders == True,
        FarmerProfile.is_profile_complete == True,
        FarmerProfile.latitude.isnot(None),
        FarmerProfile.longitude.isnot(None),
        FarmerProfile.rating_avg >= min_rating
    ).all()

    # Python-side Haversine (replace with DB spatial query for production)
    import math

    def haversine(lat1, lon1, lat2, lon2):
        R = 6371
        dlat = math.radians(lat2 - lat1)
        dlon = math.radians(lon2 - lon1)
        a = (math.sin(dlat/2)**2 +
             math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon/2)**2)
        return R * 2 * math.asin(math.sqrt(a))

    results = []
    for f in farmers:
        dist = haversine(lat, lng, f.latitude, f.longitude)
        if dist <= radius_km:
            product_count = f.products.filter_by(is_active=True).count()
            if category_id:
                product_count = f.products.filter_by(
                    is_active=True, category_id=category_id
                ).count()
                if product_count == 0:
                    continue
            results.append({
                'profile_id':    f.profile_id,
                'farm_name':     f.farm_name,
                'address_text':  f.address_text,
                'latitude':      f.latitude,
                'longitude':     f.longitude,
                'rating_avg':    float(f.rating_avg or 0),
                'distance_km':   round(dist, 2),
                'product_count': product_count,
                'image_url':     f.profile_image_url or ''
            })

    results.sort(key=lambda x: x['distance_km'])
    return jsonify({'farmers': results, 'count': len(results)})


# ── Products ──────────────────────────────────────────────────────────────────
@buyer_bp.route('/products')
@buyer_required
def products():
    q           = request.args.get('q', '')
    category_id = request.args.get('category_id', type=int)
    max_price   = request.args.get('max_price', type=float)
    min_rating  = request.args.get('min_rating', type=float, default=0)

    query = (
        Product.query
        .join(FarmerProfile)
        .filter(
            Product.is_active == True,
            Product.current_stock_quantity > 0,
            FarmerProfile.is_accepting_orders == True
        )
    )

    if q:
        query = query.filter(Product.name.ilike(f'%{q}%'))
    if category_id:
        query = query.filter(Product.category_id == category_id)
    if max_price:
        query = query.filter(Product.price_per_unit <= max_price)
    if min_rating:
        query = query.filter(FarmerProfile.rating_avg >= min_rating)

    products_list = query.all()
    categories    = Category.query.filter_by(parent_id=None).all()

    return render_template(
        'buyer/products.html',
        products=products_list,
        categories=categories,
        filters={'q': q, 'category_id': category_id, 'max_price': max_price}
    )


# ── Cart (session-based for simplicity) ──────────────────────────────────────
def get_cart():
    return session.get('cart', {})  # {product_id: quantity}


@buyer_bp.route('/cart')
@buyer_required
def cart():
    cart_data = get_cart()
    cart_items = []
    total = 0.0
    for pid, qty in cart_data.items():
        product = db.session.get(Product, pid)
        if product and product.is_active:
            subtotal = float(product.price_per_unit) * qty
            total += subtotal
            cart_items.append({
                'product': product,
                'quantity': qty,
                'subtotal': subtotal
            })
    return render_template('buyer/cart.html', cart_items=cart_items, total=total)


@buyer_bp.route('/cart/add', methods=['POST'])
@buyer_required
def cart_add():
    product_id = request.form.get('product_id')
    quantity   = int(request.form.get('quantity', 1))
    product    = db.session.get(Product, product_id)
    if not product:
        abort(404)

    if not product.is_active or float(product.current_stock_quantity) < quantity:
        flash('Product unavailable or insufficient stock.', 'warning')
        return redirect(request.referrer or url_for('buyer.products'))

    cart = get_cart()
    cart[product_id] = cart.get(product_id, 0) + quantity
    session['cart'] = cart
    session.modified = True
    flash(f'Added {product.name} to cart.', 'success')
    return redirect(request.referrer or url_for('buyer.cart'))


@buyer_bp.route('/cart/update', methods=['POST'])
@buyer_required
def cart_update():
    product_id = request.form.get('product_id')
    quantity   = int(request.form.get('quantity', 1))
    cart = get_cart()
    if quantity <= 0:
        cart.pop(product_id, None)
    else:
        cart[product_id] = quantity
    session['cart'] = cart
    session.modified = True
    return redirect(url_for('buyer.cart'))


@buyer_bp.route('/cart/remove/<product_id>', methods=['POST'])
@buyer_required
def cart_remove(product_id):
    cart = get_cart()
    cart.pop(product_id, None)
    session['cart'] = cart
    session.modified = True
    flash('Item removed from cart.', 'info')
    return redirect(url_for('buyer.cart'))


@buyer_bp.route('/cart/clear', methods=['POST'])
@buyer_required
def cart_clear():
    session['cart'] = {}
    session.modified = True
    flash('Cart cleared.', 'info')
    return redirect(url_for('buyer.cart'))


# ── Checkout & Order Placement ────────────────────────────────────────────────
@buyer_bp.route('/checkout', methods=['GET', 'POST'])
@buyer_required
def checkout():
    cart_data = get_cart()
    if not cart_data:
        flash('Your cart is empty.', 'warning')
        return redirect(url_for('buyer.cart'))

    if request.method == 'POST':
        return _process_checkout(cart_data)

    # Prepare cart summary for review
    items = []
    total = 0.0
    for pid, qty in cart_data.items():
        p = db.session.get(Product, pid)
        if p and p.is_active:
            sub = float(p.price_per_unit) * qty
            total += sub
            items.append({'product': p, 'quantity': qty, 'subtotal': sub})

    return render_template('buyer/checkout.html', items=items, total=total)


def _process_checkout(cart_data):
    """
    ACID-safe order placement:
    1. Validate stock for all items
    2. Create MasterOrder (PENDING)
    3. Group items by farmer → create VendorOrders
    4. Deduct stock (with InventoryLog)
    5. Mark payment PAID (integrate Stripe here)
    6. On any failure → rollback (stock restored automatically)
    """
    try:
        pending_status = OrderStatus.query.filter_by(name='Pending').first()
        if not pending_status:
            pending_status = OrderStatus(status_id=1, name='Pending')
            db.session.add(pending_status)

        # Step 1: Validate all stock
        items_by_farmer = {}
        total_amount = 0.0

        for pid, qty in cart_data.items():
            # Use select with for_update to lock the row for update
            stmt = select(Product).where(Product.product_id == pid).with_for_update()
            product = db.session.scalar(stmt)
            if not product or not product.is_active:
                raise ValueError(f'Product no longer available.')
            if float(product.current_stock_quantity) < qty:
                raise ValueError(f'Insufficient stock for {product.name}.')
            farmer_id = product.farmer_profile_id
            if farmer_id not in items_by_farmer:
                items_by_farmer[farmer_id] = []
            items_by_farmer[farmer_id].append({'product': product, 'qty': qty})
            total_amount += float(product.price_per_unit) * qty

        # Step 2: Create MasterOrder
        master = MasterOrder(
            buyer_user_id=current_user.user_id,
            total_amount=total_amount,
            payment_status='PENDING'
        )
        db.session.add(master)
        db.session.flush()

        # Step 3+4: Create VendorOrders, deduct stock
        for farmer_id, line_items in items_by_farmer.items():
            subtotal = sum(float(i['product'].price_per_unit) * i['qty'] for i in line_items)
            vo = VendorOrder(
                master_order_id=master.master_order_id,
                farmer_profile_id=farmer_id,
                current_status_id=pending_status.status_id,
                subtotal=subtotal
            )
            db.session.add(vo)
            db.session.flush()

            for item in line_items:
                oi = OrderItem(
                    vendor_order_id=vo.vendor_order_id,
                    product_id=item['product'].product_id,
                    quantity_ordered=item['qty'],
                    price_at_purchase=item['product'].price_per_unit
                )
                db.session.add(oi)
                # Deduct stock + write audit log
                item['product'].update_stock(
                    delta=-item['qty'],
                    reason='ORDER',
                    order_id=master.master_order_id
                )

        # Step 5: Simulate payment success (replace with Stripe webhook in prod)
        master.payment_status = 'PAID'
        db.session.commit()

        session['cart'] = {}
        flash(f'Order placed successfully! Order #{master.master_order_id[:8].upper()}', 'success')
        return redirect(url_for('buyer.order_detail', order_id=master.master_order_id))

    except Exception as e:
        db.session.rollback()
        flash(f'Checkout failed: {str(e)} Stock has been restored.', 'danger')
        return redirect(url_for('buyer.cart'))


# ── Orders ────────────────────────────────────────────────────────────────────
@buyer_bp.route('/orders')
@buyer_required
def orders():
    order_list = MasterOrder.query.filter_by(
        buyer_user_id=current_user.user_id
    ).order_by(MasterOrder.created_at.desc()).all()
    return render_template('buyer/orders.html', orders=order_list)


@buyer_bp.route('/orders/<order_id>')
@buyer_required
def order_detail(order_id):
    order = MasterOrder.query.filter_by(
        master_order_id=order_id,
        buyer_user_id=current_user.user_id
    ).first_or_404()
    # Build a set of already-rated vendor_order_ids for this buyer
    rated_vo_ids = {
        r.vendor_order_id
        for r in FarmerRating.query.filter_by(buyer_user_id=current_user.user_id).all()
    }
    return render_template('buyer/order_detail.html', order=order, rated_vo_ids=rated_vo_ids)


@buyer_bp.route('/orders/<order_id>/rate/<vo_id>', methods=['POST'])
@buyer_required
def rate_farmer(order_id, vo_id):
    # Verify the master order belongs to this buyer
    order = MasterOrder.query.filter_by(
        master_order_id=order_id,
        buyer_user_id=current_user.user_id
    ).first_or_404()

    # Verify the vendor order belongs to this master order
    vo = VendorOrder.query.filter_by(
        vendor_order_id=vo_id,
        master_order_id=order.master_order_id
    ).first_or_404()

    # Only allow rating after delivery
    if vo.current_status.name != 'Delivered':
        flash('You can only rate an order after it has been delivered.', 'warning')
        return redirect(url_for('buyer.order_detail', order_id=order_id))

    # Prevent duplicate ratings
    if FarmerRating.query.filter_by(vendor_order_id=vo_id).first():
        flash('You have already rated this order.', 'info')
        return redirect(url_for('buyer.order_detail', order_id=order_id))

    try:
        rating_value = int(request.form.get('rating', 0))
    except (ValueError, TypeError):
        rating_value = 0

    if rating_value < 1 or rating_value > 5:
        flash('Please select a rating between 1 and 5 stars.', 'warning')
        return redirect(url_for('buyer.order_detail', order_id=order_id))

    review_text = request.form.get('review_text', '').strip() or None

    new_rating = FarmerRating(
        vendor_order_id   = vo_id,
        farmer_profile_id = vo.farmer_profile_id,
        buyer_user_id     = current_user.user_id,
        rating            = rating_value,
        review_text       = review_text,
    )
    db.session.add(new_rating)
    db.session.flush()  # so the new row is visible for the avg recalc

    vo.farmer_profile.recalculate_rating()
    db.session.commit()

    flash(f'Thank you! Your {rating_value}★ review for {vo.farmer_profile.farm_name} has been submitted.', 'success')
    return redirect(url_for('buyer.order_detail', order_id=order_id))


# ── Farm Detail Page (buyer view of a specific farm) ─────────────────────────
@buyer_bp.route('/farm/<profile_id>')
@buyer_required
def farm_detail(profile_id):
    from services.geo_service import haversine_km
    farm = FarmerProfile.query.filter_by(
        profile_id=profile_id, is_profile_complete=True
    ).first_or_404()

    active_products = (
        farm.products
        .filter(Product.is_active == True, Product.current_stock_quantity > 0)
        .all()
    )
    categories = list({p.category for p in active_products if p.category})

    return render_template(
        'buyer/farm_detail.html',
        farm=farm,
        products=active_products,
        categories=categories,
    )
