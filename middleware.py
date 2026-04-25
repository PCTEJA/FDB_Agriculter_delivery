"""
middleware.py — JWT Route Decorators
=====================================
Provides clean, composable decorators for protecting Flask routes.

Usage:
    from middleware import jwt_required, role_required

    @farmer_bp.route('/dashboard')
    @jwt_required          # validates access token
    def dashboard():
        ...

    @admin_bp.route('/users')
    @role_required('Admin')  # validates token AND checks role claim
    def users():
        ...

Design notes:
    • Works alongside Flask-Login: after JWT validation succeeds, the decorator
      calls login_user() so current_user is populated for Jinja2 templates.
    • Access token is read from httpOnly cookie OR Authorization header.
    • On expiry the response includes a Retry hint so JS clients can refresh.
    • CSRF: SameSite=Lax cookies provide CSRF protection for same-origin forms.
      For cross-origin API calls add a CSRF double-submit cookie layer.
"""

import logging
from functools import wraps
from typing import Optional

from flask import redirect, url_for, flash, request, jsonify, g
from flask_login import login_user

from models import User
from services.jwt_service import (
    get_access_token_from_request,
    decode_access_token,
)

log = logging.getLogger(__name__)

# ── Helpers ───────────────────────────────────────────────────────────────────

def _is_api_request() -> bool:
    """True if the client expects JSON (API) rather than HTML (browser)."""
    return (
        request.is_json
        or request.headers.get('Accept', '').startswith('application/json')
        or request.path.startswith('/api/')
        or request.path.startswith('/auth/api/')
    )


def _load_user_from_token() -> Optional[User]:
    """
    Validate the access token and return the User, or None.
    Also stores the decoded payload in flask.g for downstream use.
    """
    token = get_access_token_from_request()
    if not token:
        return None

    payload = decode_access_token(token)
    if not payload:
        return None

    user = User.query.filter_by(
        user_id    = payload['sub'],
        is_deleted = False,
    ).first()

    if not user or user.is_suspended or not user.is_active:
        return None

    # Store payload in request context for quick access
    g.jwt_payload = payload
    g.jwt_user    = user
    return user


# ── Core decorator ────────────────────────────────────────────────────────────

def jwt_required(f):
    """
    Validate JWT access token. On success, populates current_user via Flask-Login.
    On failure:
      - API requests  → 401 JSON response
      - Browser requests → redirect to login with flash message
    """
    @wraps(f)
    def decorated(*args, **kwargs):
        user = _load_user_from_token()

        if user is None:
            log.debug(f'[JWT] Access denied: {request.path}')
            if _is_api_request():
                return jsonify({
                    'error': 'Unauthorized',
                    'detail': 'Valid access token required.',
                    'hint': 'POST /auth/refresh to renew your session.',
                }), 401
            flash('Your session has expired. Please sign in again.', 'warning')
            return redirect(url_for('auth.login', next=request.path))

        # Sync with Flask-Login so current_user works in templates
        login_user(user, remember=False)
        return f(*args, **kwargs)

    return decorated


# ── Role decorator ────────────────────────────────────────────────────────────

def role_required(*allowed_roles: str):
    """
    Validates JWT AND checks that the user's primary role is in allowed_roles.

    Usage:
        @role_required('Admin')
        @role_required('Farmer', 'Admin')
    """
    def decorator(f):
        @wraps(f)
        def decorated(*args, **kwargs):
            user = _load_user_from_token()

            if user is None:
                if _is_api_request():
                    return jsonify({'error': 'Unauthorized'}), 401
                flash('Please sign in to continue.', 'warning')
                return redirect(url_for('auth.login', next=request.path))

            # Check role from JWT payload (avoids a DB round-trip)
            payload = getattr(g, 'jwt_payload', {})
            user_role = payload.get('role', user.primary_role())

            if user_role not in allowed_roles:
                log.warning(
                    f'[JWT] Role denied: user={user.user_id[:8]} '
                    f'role={user_role} required={allowed_roles} path={request.path}'
                )
                if _is_api_request():
                    return jsonify({
                        'error': 'Forbidden',
                        'detail': f'Required role: {" or ".join(allowed_roles)}',
                    }), 403
                flash('Access denied: you do not have permission for that page.', 'danger')
                return redirect(url_for('main.index'))

            login_user(user, remember=False)
            return f(*args, **kwargs)

        return decorated
    return decorator


# ── Optional JWT (populates g but doesn't block) ─────────────────────────────

def optional_jwt(f):
    """
    Try to load JWT but don't block if absent.
    Useful for public pages that show different content for logged-in users.
    """
    @wraps(f)
    def decorated(*args, **kwargs):
        user = _load_user_from_token()
        if user:
            login_user(user, remember=False)
        return f(*args, **kwargs)
    return decorated


# ── Quick-access current JWT payload ─────────────────────────────────────────

def current_jwt_payload() -> dict:
    """Return the decoded JWT payload for the current request, or {}."""
    return getattr(g, 'jwt_payload', {})
