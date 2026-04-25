from flask import Blueprint, render_template, redirect, url_for
from flask_login import current_user

main_bp = Blueprint('main', __name__)


@main_bp.route('/')
def index():
    if current_user.is_authenticated:
        role = current_user.primary_role()
        if role == 'Admin':
            return redirect(url_for('admin.dashboard'))
        elif role == 'Farmer':
            return redirect(url_for('farmer.dashboard'))
        else:
            return redirect(url_for('buyer.dashboard'))
    return render_template('index.html')


@main_bp.app_errorhandler(403)
def forbidden(e):
    return render_template('errors/403.html'), 403


@main_bp.app_errorhandler(404)
def not_found(e):
    return render_template('errors/404.html'), 404


@main_bp.route('/tracking/<tracking_id>')
def tracking_soon(tracking_id):
    """
    Coming Soon page for delivery tracking.
    Linked from every VendorOrder's tracking_uuid field.
    """
    return render_template(
        'tracking/tracking_soon.html',
        tracking_id=tracking_id,
    )