"""
utils.py — Shared utilities for AgriDirect
"""
from datetime import datetime, timezone


def utcnow() -> datetime:
    """
    Return current UTC time as a timezone-NAIVE datetime.

    Why naive?  SQLite strips timezone info on storage and returns naive
    datetimes on read.  Comparing a naive DB value against a timezone-aware
    datetime raises TypeError.  This helper avoids the deprecated utcnow()
    while staying compatible with what the DB returns.

    Exception: jwt_service uses datetime.now(timezone.utc) for the JWT
    exp/iat claims because PyJWT requires timezone-aware datetimes there.
    That value is never stored in the database.
    """
    return datetime.now(timezone.utc).replace(tzinfo=None)