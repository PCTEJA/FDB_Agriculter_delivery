"""
routes/admin.py — Admin Blueprint
Handles: User management, Order overrides, Fraud alerts, Transaction logs
"""

from flask import (Blueprint, render_template, redirect, url_for,
                   flash, request, jsonify)
from flask_login import login_required, current_user
from functools import wraps
from werkzeug.exceptions import abort
from models import (db, User, FarmerProfile, Product, MasterOrder,
                    VendorOrder, OrderStatus, InventoryLog, FraudAlert, Role)
from sqlalchemy import func

admin_bp = Blueprint('admin', __name__)


def admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not current_user.is_authenticated or not current_user.has_role('Admin'):
            flash('Access denied: Admin privileges required.', 'danger')
            return redirect(url_for('main.index')), 403
        return f(*args, **kwargs)
    return login_required(decorated)


# ── Dashboard ─────────────────────────────────────────────────────────────────
@admin_bp.route('/dashboard')
@admin_required
def dashboard():
    total_users    = User.query.filter_by(is_deleted=False).count()
    total_farmers  = User.query.join(User.roles).filter(Role.name=='Farmer').count()
    total_buyers   = User.query.join(User.roles).filter(Role.name=='Buyer').count()
    total_orders   = MasterOrder.query.count()
    total_revenue  = db.session.query(
        func.sum(MasterOrder.total_amount)
    ).filter_by(payment_status='PAID').scalar() or 0

    fraud_alerts   = FraudAlert.query.filter_by(is_resolved=False).count()
    pending_orders = VendorOrder.query.join(OrderStatus).filter(
        OrderStatus.name == 'Pending'
    ).count()

    recent_orders = MasterOrder.query.order_by(
        MasterOrder.created_at.desc()
    ).limit(10).all()

    recent_alerts = FraudAlert.query.order_by(
        FraudAlert.created_at.desc()
    ).limit(5).all()

    return render_template(
        'admin/dashboard.html',
        stats={
            'total_users':    total_users,
            'total_farmers':  total_farmers,
            'total_buyers':   total_buyers,
            'total_orders':   total_orders,
            'total_revenue':  float(total_revenue),
            'fraud_alerts':   fraud_alerts,
            'pending_orders': pending_orders,
        },
        recent_orders=recent_orders,
        recent_alerts=recent_alerts
    )


# ── User Management ───────────────────────────────────────────────────────────
@admin_bp.route('/users')
@admin_required
def users():
    role_filter = request.args.get('role', '')
    query = User.query.filter_by(is_deleted=False)
    if role_filter:
        query = query.join(User.roles).filter(Role.name == role_filter)
    user_list = query.order_by(User.created_at.desc()).all()
    return render_template('admin/users.html', users=user_list, role_filter=role_filter)


@admin_bp.route('/users/<user_id>/suspend', methods=['POST'])
@admin_required
def suspend_user(user_id):
    user = db.session.get(User, user_id)
    if not user:
        abort(404)
    if user.has_role('Admin'):
        flash('Cannot suspend another admin.', 'danger')
        return redirect(url_for('admin.users'))
    user.is_suspended = True
    db.session.commit()
    flash(f'User {user.email} has been suspended.', 'warning')
    return redirect(url_for('admin.users'))


@admin_bp.route('/users/<user_id>/activate', methods=['POST'])
@admin_required
def activate_user(user_id):
    user = db.session.get(User, user_id)
    if not user:
        abort(404)
    user.is_suspended = False
    user.login_attempts = 0
    user.locked_until = None
    db.session.commit()
    flash(f'User {user.email} has been activated.', 'success')
    return redirect(url_for('admin.users'))


@admin_bp.route('/users/<user_id>/delete', methods=['POST'])
@admin_required
def delete_user(user_id):
    user = db.session.get(User, user_id)
    if not user:
        abort(404)
    user.is_deleted = True
    user.is_active  = False
    db.session.commit()
    flash(f'User {user.email} has been soft-deleted.', 'info')
    return redirect(url_for('admin.users'))


# ── Order Management ──────────────────────────────────────────────────────────
@admin_bp.route('/orders')
@admin_required
def orders():
    orders = MasterOrder.query.order_by(MasterOrder.created_at.desc()).all()
    return render_template('admin/orders.html', orders=orders)


@admin_bp.route('/orders/<vo_id>/override', methods=['POST'])
@admin_required
def override_order(vo_id):
    vo = db.session.get(VendorOrder, vo_id)
    if not vo:
        abort(404)
    new_status = request.form.get('status_name', '')
    status     = OrderStatus.query.filter_by(name=new_status).first()
    if not status:
        flash('Invalid status.', 'danger')
        return redirect(url_for('admin.orders'))
    vo.current_status_id = status.status_id
    db.session.commit()
    flash(f'Order #{vo_id[:8].upper()} status overridden to "{new_status}".', 'success')
    return redirect(url_for('admin.orders'))


# ── Transaction / Inventory Logs ──────────────────────────────────────────────
@admin_bp.route('/transaction-logs')
@admin_required
def transaction_logs():
    reason_filter = request.args.get('reason', '')
    query = InventoryLog.query.join(Product)
    if reason_filter:
        query = query.filter(InventoryLog.reason == reason_filter.upper())
    logs = query.order_by(InventoryLog.created_at.desc()).limit(200).all()
    return render_template('admin/transaction_logs.html', logs=logs, reason_filter=reason_filter)


# ── Fraud Alerts ──────────────────────────────────────────────────────────────
@admin_bp.route('/fraud-alerts')
@admin_required
def fraud_alerts():
    alerts = FraudAlert.query.order_by(FraudAlert.created_at.desc()).all()
    return render_template('admin/fraud_alerts.html', alerts=alerts)


@admin_bp.route('/fraud-alerts/<alert_id>/resolve', methods=['POST'])
@admin_required
def resolve_alert(alert_id):
    alert = db.session.get(FraudAlert, alert_id)
    if not alert:
        abort(404)
    alert.is_resolved = True
    db.session.commit()
    flash('Alert resolved.', 'success')
    return redirect(url_for('admin.fraud_alerts'))
