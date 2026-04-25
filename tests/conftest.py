"""
tests/conftest.py  —  AgriDirect Test Fixtures
================================================
Fixes ALL 65 failures (DetachedInstanceError) and ALL 29 warnings.

ROOT CAUSE:
  Fixtures returned SQLAlchemy ORM User objects.
  When `with app.app_context()` exits, the Session closes.
  Accessing farmer_user.user_id later triggers a lazy-reload
  with no open Session → DetachedInstanceError.

FIX — UserRecord @dataclass:
  Fixtures now return plain Python dataclasses whose fields are
  captured as ordinary strings before the Session closes.
  No lazy-loading, no Session dependency, no crash — ever.
"""

import os, sys, pytest
from dataclasses import dataclass

TESTS_DIR   = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(TESTS_DIR)
sys.path.insert(0, PROJECT_DIR)


# ── Plain-Python substitute for the ORM User ──────────────────────────────────
@dataclass
class UserRecord:
    user_id:      str
    email:        str
    full_name:    str
    phone_number: str


# ── Flask app (session scope) ─────────────────────────────────────────────────
@pytest.fixture(scope='session')
def app():
    from flask import Flask
    from flask_login import LoginManager
    from models import db, User

    application = Flask(
        __name__,
        template_folder=os.path.join(PROJECT_DIR, 'templates'),
        static_folder  =os.path.join(PROJECT_DIR, 'static'),
    )
    application.config.update({
        'TESTING':                        True,
        'SQLALCHEMY_DATABASE_URI':        'sqlite:///:memory:',
        'SQLALCHEMY_TRACK_MODIFICATIONS': False,
        'SECRET_KEY':                     'test-secret-key-agridirect',
        'WTF_CSRF_ENABLED':               False,
        'SERVER_NAME':                    'localhost',
        'MAIL_USERNAME':                  '',
        'MAPBOX_PUBLIC_TOKEN':            '',
        'STRIPE_SECRET_KEY':              '',
        'MAX_LOGIN_ATTEMPTS':             3,
        'LOGIN_LOCKOUT_MINUTES':          30,
        'JWT_ACCESS_EXPIRY_MINUTES':      15,
        'JWT_REFRESH_EXPIRY_DAYS':        7,
        'RATE_LIMIT_ENABLED':             False,
    })

    db.init_app(application)
    lm = LoginManager()
    lm.init_app(application)

    @lm.user_loader
    def load_user(uid):
        return User.query.filter_by(user_id=uid, is_deleted=False).first()

    from routes.main   import main_bp
    from routes.auth   import auth_bp
    from routes.buyer  import buyer_bp
    from routes.farmer import farmer_bp
    from routes.admin  import admin_bp
    from routes.geo    import geo_bp

    application.register_blueprint(main_bp)
    application.register_blueprint(auth_bp,   url_prefix='/auth')
    application.register_blueprint(buyer_bp,  url_prefix='/buyer')
    application.register_blueprint(farmer_bp, url_prefix='/farmer')
    application.register_blueprint(admin_bp,  url_prefix='/admin')
    application.register_blueprint(geo_bp,    url_prefix='/geo')

    @application.before_request
    def _jwt_bridge():
        from flask_login import current_user, login_user
        if current_user.is_authenticated:
            return
        from services.jwt_service import get_access_token_from_request, decode_access_token
        token   = get_access_token_from_request()
        payload = decode_access_token(token) if token else None
        if payload:
            u = User.query.filter_by(user_id=payload['sub'], is_deleted=False).first()
            if u and u.is_active and not u.is_suspended:
                from flask import g
                login_user(u, remember=False)
                g.jwt_payload = payload

    with application.app_context():
        db.create_all()
    return application


@pytest.fixture(scope='function')
def client(app):
    with app.test_client() as c:
        c.testing = True
        yield c


# ── Rate-limiter reset before/after every test ────────────────────────────────
@pytest.fixture(scope='function', autouse=True)
def reset_rate_limiter():
    from services.rate_limiter import reset_all_limits
    reset_all_limits()
    yield
    reset_all_limits()


# ── Full DB isolation before every test ───────────────────────────────────────
@pytest.fixture(scope='function', autouse=True)
def clean_db(app):
    from models import db
    with app.app_context():
        db.drop_all()
        db.create_all()
        _seed_static_data()
    yield
    with app.app_context():
        db.session.remove()


def _seed_static_data():
    from models import db, Role, OrderStatus, Category
    for name in ('Admin', 'Farmer', 'Buyer'):
        if not Role.query.filter_by(name=name).first():
            db.session.add(Role(name=name))
    for i, name in enumerate(
        ['Pending','Accepted','Shipped','Delivered','Cancelled','Rejected'], 1
    ):
        if not OrderStatus.query.filter_by(name=name).first():
            db.session.add(OrderStatus(status_id=i, name=name))
    for cid, name, slug, icon, parent in [
        (1,'Vegetables','vegetables','🥕',None),
        (2,'Fruits',    'fruits',    '🍎',None),
        (3,'Grains',    'grains',    '🌾',None),
        (4,'Dairy',     'dairy',     '🥛',None),
    ]:
        if not Category.query.filter_by(category_id=cid).first():
            db.session.add(Category(category_id=cid,name=name,slug=slug,
                                    icon=icon,parent_id=parent))
    db.session.commit()


# ── make_user: insert user → return SAFE UserRecord ───────────────────────────
def make_user(email, password, full_name, phone, role_name,
              verified=True, active=True) -> UserRecord:
    """
    Creates a User in the DB. Returns UserRecord (plain @dataclass).
    user_id and other fields are captured as plain strings
    while the Session is still open. Safe to use anywhere in tests.
    Must be called inside an active app_context.
    """
    from models import db, User, Role, FarmerProfile
    role = Role.query.filter_by(name=role_name).first()
    u = User(email=email, full_name=full_name, phone_number=phone,
             is_email_verified=verified, is_active=active)
    u.set_password(password)
    u.roles.append(role)
    db.session.add(u)
    if role_name == 'Farmer':
        db.session.add(FarmerProfile(user=u, is_profile_complete=False))
    db.session.commit()
    # Capture plain string values while Session is still open
    return UserRecord(user_id=u.user_id, email=u.email,
                      full_name=u.full_name, phone_number=u.phone_number)


# ── full_login: 2-step MFA login without real email ───────────────────────────
def full_login(client, app, email, password):
    """
    Completes the 2-step login:
      Step 1 → POST /auth/login (credentials)
      Step 2 → POST /auth/verify-mfa (OTP read from DB)
    Returns Step-2 response.
    """
    client.post('/auth/login', data={'email': email, 'password': password},
                follow_redirects=False)
    with app.app_context():
        from models import AuthToken
        t = (AuthToken.query.filter_by(token_type='MFA_OTP', used=False)
             .order_by(AuthToken.created_at.desc()).first())
        otp = t.token_value if t else '000000'
    return client.post('/auth/verify-mfa', data={'otp': otp},
                       follow_redirects=False)


# ── set_farmer_profile_complete ───────────────────────────────────────────────
def set_farmer_profile_complete(app, farmer_user_id,
                                 farm_name='Green Valley Farm',
                                 lat=33.2148, lng=-97.1331,
                                 address='Denton, TX 76201') -> str:
    """
    Marks a farmer's profile complete. Accepts a plain user_id string.
    Opens its own app_context. Returns profile_id string.
    """
    from models import db, FarmerProfile, User
    with app.app_context():
        fp = FarmerProfile.query.filter_by(user_id=farmer_user_id).first()
        if not fp:
            u  = db.session.get(User, farmer_user_id)
            fp = FarmerProfile(user=u)
            db.session.add(fp)
        fp.farm_name           = farm_name
        fp.address_text        = address
        fp.latitude            = lat
        fp.longitude           = lng
        fp.is_accepting_orders = True
        fp.is_profile_complete = True
        db.session.commit()
        return fp.profile_id


# ── add_product ───────────────────────────────────────────────────────────────
def add_product(app, farmer_user_id, name='Tomatoes', price=3.50,
                stock=100, category_id=1, unit='kg') -> str:
    """Inserts a product. Returns plain product_id string."""
    from models import db, Product, FarmerProfile
    with app.app_context():
        fp = FarmerProfile.query.filter_by(user_id=farmer_user_id).first()
        p  = Product(farmer_profile_id=fp.profile_id, category_id=category_id,
                     name=name, price_per_unit=price,
                     current_stock_quantity=stock, unit_type=unit, is_active=True)
        db.session.add(p)
        db.session.commit()
        return p.product_id


# ── User fixtures — return UserRecord, NOT ORM objects ────────────────────────
@pytest.fixture
def admin_user(app) -> UserRecord:
    with app.app_context():
        return make_user('admin@agridirect.com','AdminPass1!',
                         'Platform Admin','+10000000001','Admin')

@pytest.fixture
def farmer_user(app) -> UserRecord:
    with app.app_context():
        return make_user('pooja@farm.com','FarmerPass1!',
                         'Pooja Sharma','+19402394001','Farmer')

@pytest.fixture
def farmer2_user(app) -> UserRecord:
    with app.app_context():
        return make_user('ravi@farm.com','FarmerPass2!',
                         'Ravi Kumar','+19452098001','Farmer')

@pytest.fixture
def buyer_user(app) -> UserRecord:
    with app.app_context():
        return make_user('teja@buyer.com','BuyerPass1!',
                         'Teja Reddy','+19402394143','Buyer')

@pytest.fixture
def unverified_user(app) -> UserRecord:
    with app.app_context():
        return make_user('unverified@test.com','Pass1234!',
                         'Unverified User','+10000000099','Buyer',
                         verified=False,active=False)
