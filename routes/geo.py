"""
routes/geo.py — Geolocation API Blueprint
==========================================
All endpoints return JSON — consumed by the Discover page JS.

Endpoints:
  GET /geo/nearby-farmers   - core proximity search
  GET /geo/geocode          - address / ZIP → lat,lng
  GET /geo/reverse          - lat,lng → address
  GET /geo/autocomplete     - address suggestions
  GET /geo/farm/<id>        - single farm detail (map popup)
  GET /geo/demo-locations   - fallback coords when GPS unavailable
"""

import logging
from flask import Blueprint, request, jsonify, current_app
from flask_login import current_user, login_required
from functools import wraps

from models import FarmerProfile, Product, Category
from services.geo_service import (
    nearby_farmers, geocode, reverse_geocode,
    autocomplete, bounding_box, DEMO_LOCATIONS,
)
from services.rate_limiter import rate_limit, RateLimitExceeded, client_ip

geo_bp = Blueprint('geo', __name__)
log = logging.getLogger(__name__)

# ── Auth guard (buyers + farmers + admins can all use geo) ────────────────────
def geo_auth_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not current_user.is_authenticated:
            return jsonify({'error': 'Authentication required.'}), 401
        return f(*args, **kwargs)
    return login_required(decorated)


# ── /geo/nearby-farmers ───────────────────────────────────────────────────────
@geo_bp.route('/nearby-farmers')
@geo_auth_required
def api_nearby_farmers():
    """
    Returns farmers within radius_km of the given coordinates.

    Query params:
      lat         float   required
      lng         float   required
      radius_km   float   default 50, max 500
      category_id int     optional
      min_rating  float   default 0
      max_price   float   optional
      sort_by     str     'distance' | 'rating' | 'products'
      accepting   bool    default true

    Response:
      {
        "farmers": [...],
        "count":   int,
        "bounds":  {"sw": [lng,lat], "ne": [lng,lat]},
        "center":  {"lat": float, "lng": float},
        "radius_km": float
      }
    """
    try:
        lat        = float(request.args.get('lat', 0))
        lng        = float(request.args.get('lng', 0))
        radius_km  = float(request.args.get('radius_km', 50))
        category_id = request.args.get('category_id', type=int)
        min_rating  = float(request.args.get('min_rating', 0))
        max_price   = request.args.get('max_price', type=float)
        sort_by     = request.args.get('sort_by', 'distance')
        accepting   = request.args.get('accepting', 'true').lower() != 'false'
    except (TypeError, ValueError):
        return jsonify({'error': 'Invalid query parameters.'}), 400

    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        return jsonify({'error': 'Coordinates out of range.'}), 400

    # Rate limit: 60 discovery calls/minute per user
    try:
        rate_limit(f'geo:{current_user.user_id}', max_calls=60, window_seconds=60)
    except RateLimitExceeded as e:
        return jsonify({'error': str(e)}), 429

    farmers = nearby_farmers(
        lat=lat, lng=lng, radius_km=radius_km,
        category_id=category_id, min_rating=min_rating,
        max_price=max_price, sort_by=sort_by,
        accepting_only=accepting,
    )

    bounds = bounding_box(lat, lng, radius_km) if farmers else None

    log.info(
        f'[GEO] nearby-farmers lat={lat:.3f} lng={lng:.3f} '
        f'r={radius_km}km → {len(farmers)} results'
    )

    return jsonify({
        'farmers':   farmers,
        'count':     len(farmers),
        'bounds':    bounds,
        'center':    {'lat': lat, 'lng': lng},
        'radius_km': radius_km,
    })


# ── /geo/geocode ──────────────────────────────────────────────────────────────
@geo_bp.route('/geocode')
@geo_auth_required
def api_geocode():
    """
    Convert an address or ZIP code to coordinates.
    Query param: q (required)
    """
    q = request.args.get('q', '').strip()
    if not q:
        return jsonify({'error': 'Query parameter "q" is required.'}), 400

    if not current_app.config.get('MAPBOX_PUBLIC_TOKEN'):
        # Return demo coords as fallback when no token configured
        return jsonify({
            'result': DEMO_LOCATIONS['denton_tx'],
            'source': 'demo_fallback',
            'message': 'No MAPBOX_PUBLIC_TOKEN configured. Using demo coordinates.',
        })

    try:
        result = geocode(q)
    except ValueError as e:
        return jsonify({'error': str(e)}), 503

    if not result:
        return jsonify({'error': f'No results found for "{q}".'}), 404

    return jsonify({'result': result})


# ── /geo/reverse ──────────────────────────────────────────────────────────────
@geo_bp.route('/reverse')
@geo_auth_required
def api_reverse():
    """
    Convert coordinates to a human-readable address.
    Query params: lat, lng
    """
    try:
        lat = float(request.args.get('lat'))
        lng = float(request.args.get('lng'))
    except (TypeError, ValueError):
        return jsonify({'error': 'lat and lng are required.'}), 400

    if not current_app.config.get('MAPBOX_PUBLIC_TOKEN'):
        return jsonify({'result': {'place_name': f'{lat:.4f}, {lng:.4f}', 'city': '', 'state': '', 'postcode': ''}}
)

    try:
        result = reverse_geocode(lat, lng)
    except ValueError as e:
        return jsonify({'error': str(e)}), 503

    if not result:
        return jsonify({'error': 'Could not reverse-geocode those coordinates.'}), 404

    return jsonify({'result': result})


# ── /geo/autocomplete ─────────────────────────────────────────────────────────
@geo_bp.route('/autocomplete')
@geo_auth_required
def api_autocomplete():
    """
    Return up to 5 place suggestions.
    Query params: q, lat (optional proximity), lng (optional proximity)
    """
    q = request.args.get('q', '').strip()
    if not q or len(q) < 2:
        return jsonify({'suggestions': []})

    prox_lat = request.args.get('lat', type=float)
    prox_lng = request.args.get('lng', type=float)

    if not current_app.config.get('MAPBOX_PUBLIC_TOKEN'):
        return jsonify({'suggestions': [], 'message': 'MAPBOX_PUBLIC_TOKEN not configured.'})

    try:
        suggestions = autocomplete(q, proximity_lat=prox_lat, proximity_lng=prox_lng)
    except ValueError as e:
        return jsonify({'error': str(e)}), 503

    return jsonify({'suggestions': suggestions})


# ── /geo/farm/<profile_id> ────────────────────────────────────────────────────
@geo_bp.route('/farm/<profile_id>')
@geo_auth_required
def api_farm_detail(profile_id: str):
    """
    Return full farm detail for the map popup and sidebar.
    Includes all active products with stock, price, category.
    """
    farm = FarmerProfile.query.filter_by(
        profile_id=profile_id,
        is_profile_complete=True,
    ).first()

    if not farm:
        return jsonify({'error': 'Farm not found.'}), 404

    products = (
        farm.products
        .filter(Product.is_active == True, Product.current_stock_quantity > 0)
        .all()
    )

    products_data = [{
        'product_id':   p.product_id,
        'name':         p.name,
        'price':        float(p.price_per_unit),
        'unit':         p.unit_type,
        'stock':        float(p.current_stock_quantity),
        'image_url':    p.image_url or '',
        'category':     p.category.name if p.category else '',
        'description':  (p.description or '')[:100],
    } for p in products]

    return jsonify({
        'profile_id':          farm.profile_id,
        'farm_name':           farm.farm_name,
        'address_text':        farm.address_text,
        'latitude':            farm.latitude,
        'longitude':           farm.longitude,
        'rating_avg':          float(farm.rating_avg or 0),
        'bio':                 farm.bio or '',
        'image_url':           farm.profile_image_url or '',
        'is_accepting_orders': farm.is_accepting_orders,
        'products':            products_data,
        'product_count':       len(products_data),
    })


# ── /geo/demo-locations ───────────────────────────────────────────────────────
@geo_bp.route('/demo-locations')
def api_demo_locations():
    """Return the built-in demo coordinates for testing without GPS."""
    return jsonify({'locations': DEMO_LOCATIONS})
