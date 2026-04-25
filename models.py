"""
models.py — AgriDirect Database Models
Team: Code Green Collective
"""

import hashlib
import uuid
from datetime import datetime, timezone
from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin
import bcrypt
from utils import utcnow

db = SQLAlchemy()


def gen_uuid():
    return str(uuid.uuid4())


# ── Junction: User ↔ Role ────────────────────────────────────────────────────
user_roles = db.Table(
    'user_roles',
    db.Column('user_id', db.String(36), db.ForeignKey('users.user_id'), primary_key=True),
    db.Column('role_id', db.Integer,    db.ForeignKey('roles.role_id'), primary_key=True)
)


# ── 1. Roles ─────────────────────────────────────────────────────────────────
class Role(db.Model):
    __tablename__ = 'roles'
    role_id = db.Column(db.Integer, primary_key=True)
    name    = db.Column(db.String(20), nullable=False, unique=True)

    def __repr__(self):
        return f'<Role {self.name}>'


# ── 2. Users ──────────────────────────────────────────────────────────────────
class User(UserMixin, db.Model):
    __tablename__ = 'users'

    user_id           = db.Column(db.String(36),  primary_key=True, default=gen_uuid)
    email             = db.Column(db.String(120),  unique=True, nullable=False, index=True)
    password_hash     = db.Column(db.String(255),  nullable=False)
    full_name         = db.Column(db.String(120),  nullable=False)
    phone_number      = db.Column(db.String(20),   unique=True, nullable=False)
    is_active         = db.Column(db.Boolean,      default=True,  nullable=False)
    is_email_verified = db.Column(db.Boolean,      default=False, nullable=False)
    is_suspended      = db.Column(db.Boolean,      default=False, nullable=False)
    is_deleted        = db.Column(db.Boolean,      default=False, nullable=False)
    login_attempts    = db.Column(db.Integer,      default=0,     nullable=False)
    locked_until      = db.Column(db.DateTime,     nullable=True)
    created_at        = db.Column(db.DateTime,     default=utcnow)
    updated_at        = db.Column(db.DateTime,     default=utcnow, onupdate=utcnow)

    roles          = db.relationship('Role', secondary=user_roles, backref='users', lazy='subquery')
    farmer_profile = db.relationship('FarmerProfile', back_populates='user', uselist=False)
    master_orders  = db.relationship('MasterOrder', back_populates='buyer', lazy='dynamic')

    def get_id(self):
        return self.user_id

    def set_password(self, raw_password: str):
        # bcrypt 72-byte limit: pre-hash with SHA-256 (same pattern as refresh tokens)
        pw_sha = hashlib.sha256(raw_password.encode()).digest()
        self.password_hash = bcrypt.hashpw(pw_sha, bcrypt.gensalt(rounds=12)).decode('utf-8')

    def check_password(self, raw_password: str) -> bool:
        pw_sha = hashlib.sha256(raw_password.encode()).digest()
        return bcrypt.checkpw(pw_sha, self.password_hash.encode('utf-8'))

    def has_role(self, role_name: str) -> bool:
        return any(r.name == role_name for r in self.roles)

    def primary_role(self) -> str:
        for priority in ('Admin', 'Farmer', 'Buyer'):
            if self.has_role(priority):
                return priority
        return 'Buyer'

    @property
    def is_account_locked(self) -> bool:
        return bool(self.locked_until and utcnow() < self.locked_until)

    def __repr__(self):
        return f'<User {self.email}>'


# ── 3. Categories ─────────────────────────────────────────────────────────────
class Category(db.Model):
    __tablename__ = 'categories'

    category_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    parent_id   = db.Column(db.Integer, db.ForeignKey('categories.category_id'), nullable=True)
    name        = db.Column(db.String(80), nullable=False)
    slug        = db.Column(db.String(80), unique=True, nullable=False)
    icon        = db.Column(db.String(10), nullable=True)

    children = db.relationship('Category', backref=db.backref('parent', remote_side=[category_id]))
    products = db.relationship('Product', back_populates='category', lazy='dynamic')

    def __repr__(self):
        return f'<Category {self.name}>'


# ── 4. Farmer Profiles ────────────────────────────────────────────────────────
class FarmerProfile(db.Model):
    __tablename__ = 'farmer_profiles'

    profile_id          = db.Column(db.String(36), primary_key=True, default=gen_uuid)
    user_id             = db.Column(db.String(36), db.ForeignKey('users.user_id'), unique=True, nullable=False)
    farm_name           = db.Column(db.String(120), nullable=True)
    address_text        = db.Column(db.Text,        nullable=True)
    latitude            = db.Column(db.Float,       nullable=True)
    longitude           = db.Column(db.Float,       nullable=True)
    is_accepting_orders = db.Column(db.Boolean,     default=True, nullable=False)
    rating_avg          = db.Column(db.Numeric(3,2), default=0.0)
    bio                 = db.Column(db.Text,         nullable=True)
    profile_image_url   = db.Column(db.String(512),  nullable=True)
    is_profile_complete = db.Column(db.Boolean,      default=False, nullable=False)
    created_at          = db.Column(db.DateTime,     default=utcnow)
    updated_at          = db.Column(db.DateTime,     default=utcnow, onupdate=utcnow)

    user          = db.relationship('User', back_populates='farmer_profile')
    products      = db.relationship('Product', back_populates='farmer_profile', lazy='dynamic')
    vendor_orders = db.relationship('VendorOrder', back_populates='farmer_profile', lazy='dynamic')

    def recalculate_rating(self):
        """Recompute rating_avg from all FarmerRating rows for this profile."""
        from sqlalchemy import func as sa_func
        result = db.session.query(sa_func.avg(FarmerRating.rating)).filter(
            FarmerRating.farmer_profile_id == self.profile_id
        ).scalar()
        self.rating_avg = round(float(result), 2) if result else 0.0

    def toggle_availability(self):
        self.is_accepting_orders = not self.is_accepting_orders

    def __repr__(self):
        return f'<FarmerProfile {self.farm_name}>'


# ── 5. Products ───────────────────────────────────────────────────────────────
class Product(db.Model):
    __tablename__ = 'products'

    product_id             = db.Column(db.String(36),   primary_key=True, default=gen_uuid)
    farmer_profile_id      = db.Column(db.String(36),   db.ForeignKey('farmer_profiles.profile_id'), nullable=False)
    category_id            = db.Column(db.Integer,      db.ForeignKey('categories.category_id'), nullable=False)
    name                   = db.Column(db.String(120),  nullable=False)
    description            = db.Column(db.Text,         nullable=True)
    price_per_unit         = db.Column(db.Numeric(10,2), nullable=False)
    unit_type              = db.Column(db.String(20),   nullable=False)
    current_stock_quantity = db.Column(db.Numeric(10,2), nullable=False, default=0)
    image_url              = db.Column(db.String(512),  nullable=True)
    is_active              = db.Column(db.Boolean,      default=True, nullable=False)
    created_at             = db.Column(db.DateTime,     default=utcnow)
    updated_at             = db.Column(db.DateTime,     default=utcnow, onupdate=utcnow)

    __table_args__ = (
        db.UniqueConstraint('farmer_profile_id', 'name', name='uq_farmer_product_name'),
    )

    farmer_profile = db.relationship('FarmerProfile', back_populates='products')
    category       = db.relationship('Category', back_populates='products')
    inventory_logs = db.relationship('InventoryLog', back_populates='product', lazy='dynamic')
    order_items    = db.relationship('OrderItem', back_populates='product', lazy='dynamic')

    def update_stock(self, delta: float, reason: str, order_id: str = None):
        new_qty = float(self.current_stock_quantity) + delta
        if new_qty < 0:
            raise ValueError(f"Insufficient stock for product '{self.name}'")
        self.current_stock_quantity = new_qty
        log = InventoryLog(
            product_id    = self.product_id,
            change_amount = delta,
            reason        = reason,
            reference_id  = order_id
        )
        db.session.add(log)

    def soft_delete(self):
        self.is_active = False

    def __repr__(self):
        return f'<Product {self.name}>'


# ── 6. Inventory Logs ─────────────────────────────────────────────────────────
class InventoryLog(db.Model):
    __tablename__ = 'inventory_logs'

    # Integer (not BigInteger) — avoids SQLite RETURNING clause bug in SQLAlchemy 2.x
    log_id        = db.Column(db.Integer, primary_key=True, autoincrement=True)
    product_id    = db.Column(db.String(36), db.ForeignKey('products.product_id'), nullable=False)
    change_amount = db.Column(db.Numeric(10,2), nullable=False)
    reason        = db.Column(db.String(20),    nullable=False)
    reference_id  = db.Column(db.String(36),    nullable=True)
    created_at    = db.Column(db.DateTime,      default=utcnow)

    product = db.relationship('Product', back_populates='inventory_logs')

    def __repr__(self):
        return f'<InventoryLog {self.reason} {self.change_amount}>'


# ── 7. Order Statuses ─────────────────────────────────────────────────────────
class OrderStatus(db.Model):
    __tablename__ = 'order_statuses'

    status_id = db.Column(db.Integer, primary_key=True)
    name      = db.Column(db.String(30), nullable=False, unique=True)

    def __repr__(self):
        return f'<OrderStatus {self.name}>'


# ── 8. Master Orders ──────────────────────────────────────────────────────────
class MasterOrder(db.Model):
    __tablename__ = 'master_orders'

    master_order_id       = db.Column(db.String(36),    primary_key=True, default=gen_uuid)
    buyer_user_id         = db.Column(db.String(36),    db.ForeignKey('users.user_id'), nullable=False)
    total_amount          = db.Column(db.Numeric(12,2), nullable=False)
    payment_status        = db.Column(db.String(20),    default='PENDING', nullable=False)
    stripe_payment_intent = db.Column(db.String(255),   nullable=True)
    delivery_address      = db.Column(db.Text,          nullable=True)
    created_at            = db.Column(db.DateTime,      default=utcnow)
    updated_at            = db.Column(db.DateTime,      default=utcnow, onupdate=utcnow)

    buyer         = db.relationship('User', back_populates='master_orders')
    vendor_orders = db.relationship('VendorOrder', back_populates='master_order', lazy='subquery')

    def __repr__(self):
        return f'<MasterOrder {self.master_order_id[:8]} {self.payment_status}>'


# ── 9. Vendor Orders ──────────────────────────────────────────────────────────
class VendorOrder(db.Model):
    __tablename__ = 'vendor_orders'

    vendor_order_id   = db.Column(db.String(36), primary_key=True, default=gen_uuid)
    master_order_id   = db.Column(db.String(36), db.ForeignKey('master_orders.master_order_id'), nullable=False)
    farmer_profile_id = db.Column(db.String(36), db.ForeignKey('farmer_profiles.profile_id'),   nullable=False)
    current_status_id = db.Column(db.Integer,    db.ForeignKey('order_statuses.status_id'),     nullable=False, default=1)
    tracking_uuid     = db.Column(db.String(36), default=gen_uuid, nullable=False)
    subtotal          = db.Column(db.Numeric(12,2), nullable=False, default=0)
    created_at        = db.Column(db.DateTime,   default=utcnow)
    updated_at        = db.Column(db.DateTime,   default=utcnow, onupdate=utcnow)

    master_order   = db.relationship('MasterOrder', back_populates='vendor_orders')
    farmer_profile = db.relationship('FarmerProfile', back_populates='vendor_orders')
    current_status = db.relationship('OrderStatus')
    order_items    = db.relationship('OrderItem', back_populates='vendor_order', lazy='subquery')

    def __repr__(self):
        return f'<VendorOrder {self.vendor_order_id[:8]}>'


# ── 10. Order Items ───────────────────────────────────────────────────────────
class OrderItem(db.Model):
    __tablename__ = 'order_items'

    item_id           = db.Column(db.String(36),    primary_key=True, default=gen_uuid)
    vendor_order_id   = db.Column(db.String(36),    db.ForeignKey('vendor_orders.vendor_order_id'), nullable=False)
    product_id        = db.Column(db.String(36),    db.ForeignKey('products.product_id'),           nullable=False)
    quantity_ordered  = db.Column(db.Numeric(10,2), nullable=False)
    price_at_purchase = db.Column(db.Numeric(10,2), nullable=False)

    vendor_order = db.relationship('VendorOrder', back_populates='order_items')
    product      = db.relationship('Product', back_populates='order_items')

    @property
    def line_total(self):
        return float(self.quantity_ordered) * float(self.price_at_purchase)

    def __repr__(self):
        return f'<OrderItem {self.product_id[:8]} x{self.quantity_ordered}>'


# ── 11. Auth Tokens (OTP / email verify / password reset) ────────────────────
class AuthToken(db.Model):
    __tablename__ = 'auth_tokens'

    token_id    = db.Column(db.String(36),  primary_key=True, default=gen_uuid)
    user_id     = db.Column(db.String(36),  db.ForeignKey('users.user_id'), nullable=False)
    token_type  = db.Column(db.String(30),  nullable=False)   # MFA_OTP | PASSWORD_RESET | EMAIL_VERIFY
    token_value = db.Column(db.String(128), nullable=False)
    ip_address  = db.Column(db.String(45),  nullable=True)
    user_agent  = db.Column(db.String(255), nullable=True)
    expires_at  = db.Column(db.DateTime,    nullable=False)
    used        = db.Column(db.Boolean,     default=False)
    created_at  = db.Column(db.DateTime,    default=utcnow)

    user = db.relationship('User')

    def is_valid(self) -> bool:
        # Both utcnow() and expires_at are naive UTC — safe to compare
        return not self.used and utcnow() < self.expires_at

    def __repr__(self):
        return f'<AuthToken {self.token_type} user={self.user_id[:8]}>'


# ── 12. Refresh Tokens ────────────────────────────────────────────────────────
class RefreshToken(db.Model):
    """
    Persistent refresh token store for JWT rotation.
    token_hash = bcrypt( SHA-256(raw_token) )
    SHA-256 pre-hash is required because bcrypt has a 72-byte input limit
    and raw_token is 128 bytes. SHA-256 output is always 32 bytes.
    """
    __tablename__ = 'refresh_tokens'

    token_id     = db.Column(db.String(36),  primary_key=True, default=gen_uuid)
    user_id      = db.Column(db.String(36),  db.ForeignKey('users.user_id'), nullable=False, index=True)
    token_hash   = db.Column(db.String(255), nullable=False)
    family_id    = db.Column(db.String(36),  nullable=False, index=True)
    is_revoked   = db.Column(db.Boolean,     default=False, nullable=False)
    replaced_by  = db.Column(db.String(36),  nullable=True)
    ip_address   = db.Column(db.String(45),  nullable=True)
    user_agent   = db.Column(db.String(255), nullable=True)
    expires_at   = db.Column(db.DateTime,    nullable=False)
    created_at   = db.Column(db.DateTime,    default=utcnow)
    last_used_at = db.Column(db.DateTime,    nullable=True)

    user = db.relationship('User', backref=db.backref('refresh_tokens', lazy='dynamic'))

    def is_valid(self) -> bool:
        return not self.is_revoked and utcnow() < self.expires_at

    def revoke(self):
        self.is_revoked   = True
        self.last_used_at = utcnow()

    def verify_token(self, raw_token: str) -> bool:
        """
        Verify a raw token against the stored hash.
        Must use SHA-256 pre-hash to match the storage scheme in jwt_service.
        """
        token_sha = hashlib.sha256(raw_token.encode()).digest()
        return bcrypt.checkpw(token_sha, self.token_hash.encode('utf-8'))

    def __repr__(self):
        return f'<RefreshToken family={self.family_id[:8]} revoked={self.is_revoked}>'


# ── 13. Farmer Ratings ───────────────────────────────────────────────────────
class FarmerRating(db.Model):
    __tablename__ = 'farmer_ratings'

    rating_id         = db.Column(db.String(36),  primary_key=True, default=gen_uuid)
    vendor_order_id   = db.Column(db.String(36),  db.ForeignKey('vendor_orders.vendor_order_id'), nullable=False, unique=True)
    farmer_profile_id = db.Column(db.String(36),  db.ForeignKey('farmer_profiles.profile_id'),   nullable=False)
    buyer_user_id     = db.Column(db.String(36),  db.ForeignKey('users.user_id'),                nullable=False)
    rating            = db.Column(db.Integer,     nullable=False)   # 1–5
    review_text       = db.Column(db.Text,        nullable=True)
    created_at        = db.Column(db.DateTime,    default=utcnow)

    vendor_order   = db.relationship('VendorOrder',   backref=db.backref('rating', uselist=False))
    farmer_profile = db.relationship('FarmerProfile', backref=db.backref('ratings', lazy='dynamic'))
    buyer          = db.relationship('User')

    def __repr__(self):
        return f'<FarmerRating {self.rating}★ order={self.vendor_order_id[:8]}>'


# ── 14. Fraud Alerts ──────────────────────────────────────────────────────────
class FraudAlert(db.Model):
    __tablename__ = 'fraud_alerts'

    alert_id    = db.Column(db.String(36), primary_key=True, default=gen_uuid)
    user_id     = db.Column(db.String(36), db.ForeignKey('users.user_id'), nullable=True)
    alert_type  = db.Column(db.String(50), nullable=False)
    description = db.Column(db.Text,       nullable=True)
    is_resolved = db.Column(db.Boolean,    default=False)
    created_at  = db.Column(db.DateTime,   default=utcnow)

    user = db.relationship('User')