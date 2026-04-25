"""
app.py — AgriDirect Application Factory v2
Wires Flask-Login alongside JWT cookie auth.
Flask-Login populates current_user in templates;
JWT cookies carry the stateless auth token for APIs.
"""

from flask import Flask, request, g
from flask_login import LoginManager
from flask_mail import Mail
from config import config
from models import db, User

mail         = Mail()
login_manager = LoginManager()


def create_app(config_name='default'):
    app = Flask(__name__)
    app.config.from_object(config[config_name])
    config[config_name].init_app(app)

    # ── Extensions ─────────────────────────────────────────────────────────
    db.init_app(app)
    mail.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view         = 'auth.login'
    login_manager.login_message      = 'Please sign in to continue.'
    login_manager.login_message_category = 'warning'

    # ── User loader: try JWT cookie first, fallback to session ─────────────
    @login_manager.user_loader
    def load_user(user_id):
        return User.query.filter_by(
            user_id=user_id, is_deleted=False, is_active=True
        ).first()

    # ── Before-request: populate current_user from JWT cookie ─────────────
    @app.before_request
    def _jwt_to_current_user():
        """
        For every request, if a valid JWT access cookie is present but
        Flask-Login hasn't loaded a user yet, decode the token and log
        the user in for this request only (no persistent session cookie).
        This lets Jinja templates use current_user seamlessly.
        """
        from flask_login import current_user, login_user
        if current_user.is_authenticated:
            return   # already loaded by session

        from services.jwt_service import get_access_token_from_request, decode_access_token
        token   = get_access_token_from_request()
        payload = decode_access_token(token) if token else None
        if payload:
            user = User.query.filter_by(
                user_id=payload['sub'], is_deleted=False
            ).first()
            if user and user.is_active and not user.is_suspended:
                login_user(user, remember=False)
                g.jwt_payload = payload

    # ── Blueprints ─────────────────────────────────────────────────────────
    from routes.main   import main_bp
    from routes.auth   import auth_bp
    from routes.buyer  import buyer_bp
    from routes.farmer import farmer_bp
    from routes.admin  import admin_bp
    from routes.geo    import geo_bp

    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp,   url_prefix='/auth')
    app.register_blueprint(buyer_bp,  url_prefix='/buyer')
    app.register_blueprint(farmer_bp, url_prefix='/farmer')
    app.register_blueprint(admin_bp,  url_prefix='/admin')
    app.register_blueprint(geo_bp,    url_prefix='/geo')

    # ── DB init ────────────────────────────────────────────────────────────
    with app.app_context():
        db.create_all()

    return app


if __name__ == '__main__':
    app = create_app('development')
    app.run(debug=True, host='0.0.0.0', port=5000)
