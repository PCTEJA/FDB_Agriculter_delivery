"""
services/jwt_service.py — JWT Token Management
=================================================
Strategy:
  • Access  token  — HS256 JWT, 15 min TTL, delivered in httpOnly SameSite=Lax cookie
  • Refresh token  — cryptographically random 64-byte hex, 7-day TTL, SHA-256 then
                     bcrypt-hashed in DB (SHA-256 pre-hash avoids bcrypt's 72-byte limit
                     while preserving all 512 bits of entropy)
  • Rotation       — each /auth/refresh issues a new pair; the old refresh token is revoked
  • Reuse detection — if an already-revoked token in a family is presented, the ENTIRE
                      family is revoked (detects token theft / replay attacks)
  • Revocation      — logout revokes the refresh token; access tokens expire naturally
"""

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional, Tuple

import bcrypt
import jwt
from flask import current_app, request

from utils import utcnow

# Lazy import to avoid circular: models imported inside functions
# from models import db, RefreshToken, User

# ── Constants ─────────────────────────────────────────────────────────────────
ACCESS_TOKEN_EXPIRY_MINUTES  = 15
REFRESH_TOKEN_EXPIRY_DAYS    = 7
ACCESS_COOKIE_NAME           = 'agridirect_access'
REFRESH_COOKIE_NAME          = 'agridirect_refresh'
JWT_ALGORITHM                = 'HS256'


# ── Helpers ───────────────────────────────────────────────────────────────────

def _secret() -> str:
    return current_app.config['SECRET_KEY']


def _sha256(raw: str) -> bytes:
    """
    SHA-256 digest of the raw token string.
    bcrypt has a hard 72-byte input limit; a 128-char hex token is 128 bytes.
    SHA-256 output is always 32 bytes and preserves all 512 bits of entropy.
    """
    return hashlib.sha256(raw.encode()).digest()


def _revoke_family(family_id: str):
    from models import RefreshToken
    tokens = RefreshToken.query.filter_by(family_id=family_id).all()
    for t in tokens:
        t.is_revoked = True
    current_app.logger.warning(
        f'[AUTH] Entire token family revoked: {family_id} ({len(tokens)} tokens)'
    )


# ── Access Token ──────────────────────────────────────────────────────────────

def create_access_token(user_id: str, role: str, email: str) -> str:
    """
    Create a short-lived JWT access token.
    PyJWT requires timezone-aware datetimes for exp/iat claims.
    """
    now = datetime.now(timezone.utc)
    payload = {
        'sub':   user_id,
        'email': email,
        'role':  role,
        'iat':   now,
        'exp':   now + timedelta(minutes=ACCESS_TOKEN_EXPIRY_MINUTES),
        'jti':   secrets.token_hex(16),
        'type':  'access',
    }
    return jwt.encode(payload, _secret(), algorithm=JWT_ALGORITHM)


def decode_access_token(token: str) -> Optional[dict]:
    """
    Decode and validate a JWT access token.
    Returns payload dict on success, None on any failure.
    """
    try:
        payload = jwt.decode(
            token,
            _secret(),
            algorithms=[JWT_ALGORITHM],
            options={'require': ['sub', 'exp', 'iat', 'role', 'type']},
        )
        if payload.get('type') != 'access':
            return None
        return payload
    except jwt.ExpiredSignatureError:
        return None
    except jwt.InvalidTokenError:
        return None


def decode_access_token_unverified_expiry(token: str) -> Optional[dict]:
    """Decode without validating expiry — used to extract user_id for refresh flow."""
    try:
        return jwt.decode(
            token,
            _secret(),
            algorithms=[JWT_ALGORITHM],
            options={'verify_exp': False},
        )
    except jwt.InvalidTokenError:
        return None


# ── Refresh Token ─────────────────────────────────────────────────────────────

def create_refresh_token(
    user_id: str,
    family_id: Optional[str] = None,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> Tuple[str, 'RefreshToken']:
    """
    Generate a new refresh token.
    - raw_token : 64-byte hex string sent to client once, in httpOnly cookie
    - DB record : stores SHA-256 → bcrypt hash + metadata

    SHA-256 pre-hash is mandatory: bcrypt's 72-byte input limit would truncate
    a 128-char hex token, discarding 56 bytes of entropy.
    SHA-256 output is always 32 bytes — well within bcrypt's limit.
    """
    from models import db, RefreshToken

    raw_token  = secrets.token_hex(64)          # 128-char hex = 512 bits entropy
    token_hash = bcrypt.hashpw(
        _sha256(raw_token),                      # 32-byte SHA-256 digest
        bcrypt.gensalt(rounds=10)
    ).decode('utf-8')

    if family_id is None:
        family_id = secrets.token_hex(16)

    record = RefreshToken(
        user_id    = user_id,
        token_hash = token_hash,
        family_id  = family_id,
        ip_address = ip_address,
        user_agent = (user_agent or '')[:255],
        expires_at = utcnow() + timedelta(days=REFRESH_TOKEN_EXPIRY_DAYS),
    )
    db.session.add(record)
    return raw_token, record


def rotate_refresh_token(
    raw_token: str,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> Tuple[Optional[str], Optional[str], Optional['RefreshToken']]:
    """
    Validate an incoming refresh token and rotate it.

    Returns (new_raw_refresh_token, new_access_token, new_db_record)
    or      (None, None, None) on failure or reuse attack.

    Reuse-attack detection:
        If the token's family contains a revoked member, the entire family
        is nuked and None is returned — forcing re-login.
    """
    from models import db, RefreshToken, User

    token_sha = _sha256(raw_token)   # compute once, reuse for all comparisons

    # Find matching non-expired, non-revoked record
    candidates = RefreshToken.query.filter(
        RefreshToken.is_revoked == False,
        RefreshToken.expires_at > utcnow(),
    ).all()

    matched: Optional[RefreshToken] = None
    for record in candidates:
        try:
            if bcrypt.checkpw(token_sha, record.token_hash.encode()):
                matched = record
                break
        except Exception:
            continue

    if matched is None:
        # Check if this is a REUSE ATTACK (token exists but revoked/expired)
        all_records = RefreshToken.query.all()
        for record in all_records:
            try:
                if bcrypt.checkpw(token_sha, record.token_hash.encode()):
                    _revoke_family(record.family_id)
                    from models import db
                    db.session.commit()
                    current_app.logger.warning(
                        f'[AUTH] Refresh token reuse attack! '
                        f'family={record.family_id} user={record.user_id}'
                    )
                    return None, None, None
            except Exception:
                continue
        return None, None, None

    if not matched.is_valid():
        return None, None, None

    # Load user
    from models import db, User; user = db.session.get(User, matched.user_id)
    if not user or not user.is_active or user.is_suspended or user.is_deleted:
        matched.revoke()
        db.session.commit()
        return None, None, None

    # ── Rotate: revoke old, issue new ─────────────────────────────────────
    matched.revoke()
    new_raw, new_record = create_refresh_token(
        user_id    = user.user_id,
        family_id  = matched.family_id,
        ip_address = ip_address,
        user_agent = user_agent,
    )
    matched.replaced_by = new_record.token_id

    new_access = create_access_token(
        user_id = user.user_id,
        role    = user.primary_role(),
        email   = user.email,
    )

    db.session.commit()
    current_app.logger.info(
        f'[AUTH] Token rotated user={user.user_id[:8]} family={matched.family_id[:8]}'
    )
    return new_raw, new_access, new_record


def revoke_user_refresh_tokens(user_id: str, family_id: Optional[str] = None):
    """Revoke all (or a specific family of) refresh tokens for a user."""
    from models import db, RefreshToken
    q = RefreshToken.query.filter_by(user_id=user_id, is_revoked=False)
    if family_id:
        q = q.filter_by(family_id=family_id)
    for token in q.all():
        token.revoke()
    db.session.commit()


# ── Cookie helpers ─────────────────────────────────────────────────────────────

def set_auth_cookies(response, access_token: str, refresh_token: str):
    """Write both tokens into httpOnly SameSite=Lax cookies."""
    is_prod = current_app.config.get('ENV') == 'production'
    response.set_cookie(
        ACCESS_COOKIE_NAME,
        value    = access_token,
        max_age  = ACCESS_TOKEN_EXPIRY_MINUTES * 60,
        httponly = True,
        secure   = is_prod,
        samesite = 'Lax',
        path     = '/',
    )
    response.set_cookie(
        REFRESH_COOKIE_NAME,
        value    = refresh_token,
        max_age  = REFRESH_TOKEN_EXPIRY_DAYS * 86400,
        httponly = True,
        secure   = is_prod,
        samesite = 'Lax',
        path     = '/auth/refresh',
    )


def clear_auth_cookies(response):
    """Expire both auth cookies — called on logout."""
    response.delete_cookie(ACCESS_COOKIE_NAME, path='/')
    response.delete_cookie(REFRESH_COOKIE_NAME, path='/auth/refresh')


def get_access_token_from_request() -> Optional[str]:
    """Read access token from httpOnly cookie or Authorization header."""
    token = request.cookies.get(ACCESS_COOKIE_NAME)
    if token:
        return token
    auth_header = request.headers.get('Authorization', '')
    if auth_header.startswith('Bearer '):
        return auth_header[7:]
    return None


def get_refresh_token_from_request() -> Optional[str]:
    return request.cookies.get(REFRESH_COOKIE_NAME)
