"""
services/geo_service.py — Geolocation & Mapping Service
=========================================================
Provides:
  • Haversine distance (pure Python, ACID-safe, works with SQLite & MySQL)
  • MySQL ST_Distance_Sphere query builder (production upgrade path)
  • Mapbox Geocoding API — address / zip-code → (lat, lng)
  • Mapbox Reverse Geocoding — (lat, lng) → human-readable address
  • Mapbox Place Autocomplete — search suggestions for address inputs
  • Nearby-farmers query with all filters applied server-side
  • Result caching via simple in-memory LRU (Redis-ready interface)

External API used:
  Mapbox Geocoding v5  https://api.mapbox.com/geocoding/v5/mapbox.places
  Free tier: 100,000 requests/month
  Token env var: MAPBOX_PUBLIC_TOKEN (same token works server-side)

All public functions return plain dicts/lists — no Flask objects —
so they can be tested independently.
"""

import math
import time
import logging
import hashlib
from typing import Optional
from collections import OrderedDict

import requests
from flask import current_app

from models import FarmerProfile, Product, Category

log = logging.getLogger(__name__)

# ── Constants ─────────────────────────────────────────────────────────────────
EARTH_RADIUS_KM = 6371.0
MAPBOX_GEOCODE_BASE = 'https://api.mapbox.com/geocoding/v5/mapbox.places'
GEOCODE_TIMEOUT_S   = 4      # seconds before we give up on Mapbox
MAX_RADIUS_KM       = 500    # hard cap — prevents unreasonably large queries
DEFAULT_RADIUS_KM   = 50


# ── LRU Cache (thread-safe in single-worker; use Redis for multi-worker) ──────
class _LRUCache:
    def __init__(self, maxsize: int = 256, ttl_seconds: int = 3600):
        self._store: OrderedDict[str, tuple] = OrderedDict()
        self._maxsize = maxsize
        self._ttl = ttl_seconds

    def _key(self, raw: str) -> str:
        return hashlib.md5(raw.encode()).hexdigest()

    def get(self, raw: str):
        k = self._key(raw)
        if k not in self._store:
            return None
        value, ts = self._store[k]
        if time.monotonic() - ts > self._ttl:
            del self._store[k]
            return None
        self._store.move_to_end(k)
        return value

    def set(self, raw: str, value):
        k = self._key(raw)
        self._store[k] = (value, time.monotonic())
        self._store.move_to_end(k)
        if len(self._store) > self._maxsize:
            self._store.popitem(last=False)


_geo_cache = _LRUCache(maxsize=512, ttl_seconds=3600)


# ── Haversine Distance ─────────────────────────────────────────────────────────

def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """
    Calculate the great-circle distance between two points on Earth.
    Returns distance in kilometres.
    Accuracy: ~0.5% — sufficient for farm discovery within 500 km.
    """
    φ1, φ2 = math.radians(lat1), math.radians(lat2)
    Δφ = math.radians(lat2 - lat1)
    Δλ = math.radians(lon2 - lon1)
    a = math.sin(Δφ / 2) ** 2 + math.cos(φ1) * math.cos(φ2) * math.sin(Δλ / 2) ** 2
    return EARTH_RADIUS_KM * 2 * math.asin(math.sqrt(a))


def bearing_degrees(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Compass bearing (0–360) from point 1 to point 2."""
    φ1, φ2 = math.radians(lat1), math.radians(lat2)
    Δλ = math.radians(lon2 - lon1)
    x = math.sin(Δλ) * math.cos(φ2)
    y = math.cos(φ1) * math.sin(φ2) - math.sin(φ1) * math.cos(φ2) * math.cos(Δλ)
    return (math.degrees(math.atan2(x, y)) + 360) % 360


def compass_label(bearing: float) -> str:
    """Convert bearing to compass label (N, NE, E, …)."""
    labels = ['N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW']
    idx = round(bearing / 45) % 8
    return labels[idx]


def bounding_box(lat: float, lon: float, radius_km: float) -> dict:
    """
    Return a bounding box dict suitable for Mapbox fitBounds.
    Returns {'sw': [lng, lat], 'ne': [lng, lat]}.
    """
    lat_delta = radius_km / EARTH_RADIUS_KM * (180 / math.pi)
    lon_delta = lat_delta / math.cos(math.radians(lat))
    return {
        'sw': [round(lon - lon_delta, 6), round(lat - lat_delta, 6)],
        'ne': [round(lon + lon_delta, 6), round(lat + lat_delta, 6)],
    }


# ── Mapbox Geocoding ──────────────────────────────────────────────────────────

def _mapbox_token() -> str:
    token = current_app.config.get('MAPBOX_PUBLIC_TOKEN', '')
    if not token:
        raise ValueError('MAPBOX_PUBLIC_TOKEN not configured in .env')
    return token


def geocode(query: str, country: str = 'us') -> Optional[dict]:
    """
    Convert an address, city, or ZIP code to coordinates.

    Returns:
        {
          'lat': float, 'lng': float,
          'place_name': str,
          'place_type': str,   # 'postcode' | 'place' | 'address' | ...
          'source': 'mapbox'
        }
    or None if no result / API failure.

    Raises ValueError if token is missing.
    """
    cache_key = f'geocode:{query}:{country}'
    cached = _geo_cache.get(cache_key)
    if cached:
        log.debug(f'[GEO] geocode cache hit: {query}')
        return cached

    try:
        encoded = requests.utils.quote(query.strip())
        url = f'{MAPBOX_GEOCODE_BASE}/{encoded}.json'
        resp = requests.get(url, params={
            'access_token': _mapbox_token(),
            'country':      country,
            'limit':        1,
            'types':        'postcode,place,address,locality',
        }, timeout=GEOCODE_TIMEOUT_S)
        resp.raise_for_status()
        data = resp.json()
    except requests.RequestException as e:
        log.warning(f'[GEO] geocode API error for "{query}": {e}')
        return None
    except ValueError:
        raise   # re-raise missing token

    features = data.get('features', [])
    if not features:
        return None

    feat = features[0]
    lng, lat = feat['geometry']['coordinates']
    result = {
        'lat':        lat,
        'lng':        lng,
        'place_name': feat.get('place_name', query),
        'place_type': feat.get('place_type', ['unknown'])[0],
        'source':     'mapbox',
    }
    _geo_cache.set(cache_key, result)
    log.info(f'[GEO] geocoded "{query}" → ({lat:.4f}, {lng:.4f})')
    return result


def reverse_geocode(lat: float, lng: float) -> Optional[dict]:
    """
    Convert coordinates to a human-readable address.

    Returns:
        {'place_name': str, 'city': str, 'state': str, 'postcode': str}
    or None.
    """
    cache_key = f'reverse:{lat:.4f}:{lng:.4f}'
    cached = _geo_cache.get(cache_key)
    if cached:
        return cached

    try:
        url = f'{MAPBOX_GEOCODE_BASE}/{lng},{lat}.json'
        resp = requests.get(url, params={
            'access_token': _mapbox_token(),
            'types': 'address,place,postcode',
            'limit': 1,
        }, timeout=GEOCODE_TIMEOUT_S)
        resp.raise_for_status()
        data = resp.json()
    except requests.RequestException as e:
        log.warning(f'[GEO] reverse geocode error: {e}')
        return None
    except ValueError:
        raise

    features = data.get('features', [])
    if not features:
        return None

    feat  = features[0]
    ctx   = {c['id'].split('.')[0]: c.get('text', '') for c in feat.get('context', [])}
    result = {
        'place_name': feat.get('place_name', ''),
        'city':       ctx.get('place', ''),
        'state':      ctx.get('region', ''),
        'postcode':   ctx.get('postcode', ''),
    }
    _geo_cache.set(cache_key, result)
    return result


def autocomplete(query: str, proximity_lat: float = None,
                 proximity_lng: float = None, country: str = 'us') -> list[dict]:
    """
    Return up to 5 place suggestions for a search string.
    Used to power the address autocomplete input on the farmer profile form.

    Returns list of {'place_name': str, 'lat': float, 'lng': float}
    """
    if not query or len(query.strip()) < 2:
        return []

    cache_key = f'auto:{query}:{proximity_lat}:{proximity_lng}'
    cached = _geo_cache.get(cache_key)
    if cached:
        return cached

    params = {
        'access_token': _mapbox_token(),
        'country':      country,
        'limit':        5,
        'types':        'postcode,place,address,locality',
        'autocomplete': 'true',
    }
    if proximity_lat and proximity_lng:
        params['proximity'] = f'{proximity_lng},{proximity_lat}'

    try:
        encoded = requests.utils.quote(query.strip())
        resp = requests.get(
            f'{MAPBOX_GEOCODE_BASE}/{encoded}.json',
            params=params,
            timeout=GEOCODE_TIMEOUT_S,
        )
        resp.raise_for_status()
        data = resp.json()
    except (requests.RequestException, ValueError) as e:
        log.warning(f'[GEO] autocomplete error: {e}')
        return []

    results = []
    for feat in data.get('features', []):
        lng, lat = feat['geometry']['coordinates']
        results.append({
            'place_name': feat.get('place_name', ''),
            'lat': lat,
            'lng': lng,
        })

    _geo_cache.set(cache_key, results)
    return results


# ── Nearby Farmers Query ──────────────────────────────────────────────────────

def nearby_farmers(
    lat: float,
    lng: float,
    radius_km: float         = DEFAULT_RADIUS_KM,
    category_id: int         = None,
    min_rating: float        = 0.0,
    max_price: float         = None,
    sort_by: str             = 'distance',   # 'distance' | 'rating' | 'products'
    accepting_only: bool     = True,
) -> list[dict]:
    """
    Core geospatial query: return all eligible farmers within radius_km.

    Each result dict contains everything the frontend map + sidebar needs:
      profile_id, farm_name, address_text, lat, lng, rating_avg,
      distance_km, bearing, compass_dir, product_count, top_products[],
      is_accepting_orders, image_url, categories[]

    For MySQL production: replace the Python-side Haversine loop with
    ST_Distance_Sphere (see _mysql_spatial_query docstring below).
    """
    radius_km = min(float(radius_km), MAX_RADIUS_KM)

    # Pre-filter at DB level to avoid loading thousands of farmers into Python
    query = FarmerProfile.query.filter(
        FarmerProfile.is_profile_complete == True,
        FarmerProfile.latitude.isnot(None),
        FarmerProfile.longitude.isnot(None),
    )
    if accepting_only:
        query = query.filter(FarmerProfile.is_accepting_orders == True)
    if min_rating > 0:
        query = query.filter(FarmerProfile.rating_avg >= min_rating)

    all_farmers = query.all()

    # Haversine distance + bearing filter
    results = []
    for f in all_farmers:
        dist = haversine_km(lat, lng, f.latitude, f.longitude)
        if dist > radius_km:
            continue

        # Product sub-query with optional filters
        product_q = f.products.filter(
            Product.is_active == True,
            Product.current_stock_quantity > 0,
        )
        if category_id:
            product_q = product_q.filter(Product.category_id == category_id)
        if max_price is not None:
            product_q = product_q.filter(Product.price_per_unit <= max_price)

        products = product_q.all()
        if category_id and not products:
            continue   # farmer has nothing matching the filter

        # Top 3 products for the popup preview
        top_products = [
            {
                'name':           p.name,
                'price':          float(p.price_per_unit),
                'unit':           p.unit_type,
                'image_url':      p.image_url or '',
                'category':       p.category.name if p.category else '',
                'product_id':     p.product_id,
            }
            for p in products[:3]
        ]

        # Unique categories this farmer carries
        cats = list({p.category.name for p in products if p.category})

        brng = bearing_degrees(lat, lng, f.latitude, f.longitude)

        results.append({
            'profile_id':          f.profile_id,
            'farm_name':           f.farm_name or 'Unnamed Farm',
            'address_text':        f.address_text or '',
            'latitude':            f.latitude,
            'longitude':           f.longitude,
            'rating_avg':          round(float(f.rating_avg or 0), 1),
            'distance_km':         round(dist, 2),
            'bearing':             round(brng, 1),
            'compass_dir':         compass_label(brng),
            'product_count':       len(products),
            'top_products':        top_products,
            'categories':          cats,
            'is_accepting_orders': f.is_accepting_orders,
            'image_url':           f.profile_image_url or '',
            'bio':                 (f.bio or '')[:120],
        })

    # Sort
    if sort_by == 'rating':
        results.sort(key=lambda x: (-x['rating_avg'], x['distance_km']))
    elif sort_by == 'products':
        results.sort(key=lambda x: (-x['product_count'], x['distance_km']))
    else:
        results.sort(key=lambda x: x['distance_km'])

    return results


# ── MySQL ST_Distance_Sphere query builder (production upgrade) ───────────────

def mysql_nearby_farmers_sql(lat: float, lng: float, radius_km: float) -> str:
    """
    Returns the raw SQL for a geospatial distance query using MySQL 8.0+
    ST_Distance_Sphere. Swap the Python Haversine loop for this in production
    to push the heavy lifting to the DB index.

    Usage example:
        from sqlalchemy import text
        rows = db.session.execute(text(mysql_nearby_farmers_sql(lat, lng, 50))).all()
    """
    radius_m = radius_km * 1000
    return f"""
    SELECT
        fp.profile_id,
        fp.farm_name,
        fp.address_text,
        fp.latitude,
        fp.longitude,
        fp.rating_avg,
        fp.is_accepting_orders,
        fp.profile_image_url,
        ST_Distance_Sphere(
            POINT(fp.longitude, fp.latitude),
            POINT({lng}, {lat})
        ) / 1000 AS distance_km
    FROM farmer_profiles fp
    WHERE
        fp.is_profile_complete = 1
        AND fp.is_accepting_orders = 1
        AND fp.latitude IS NOT NULL
        AND fp.longitude IS NOT NULL
        AND ST_Distance_Sphere(
            POINT(fp.longitude, fp.latitude),
            POINT({lng}, {lat})
        ) <= {radius_m}
    ORDER BY distance_km ASC;
    """


# ── Demo coordinates (used when no token / GPS unavailable) ──────────────────
DEMO_LOCATIONS = {
    'denton_tx':      {'lat': 33.2148, 'lng': -97.1331, 'label': 'Denton, TX'},
    'dallas_tx':      {'lat': 32.7767, 'lng': -96.7970, 'label': 'Dallas, TX'},
    'lewisville_tx':  {'lat': 33.0462, 'lng': -97.0072, 'label': 'Lewisville, TX'},
    'frisco_tx':      {'lat': 33.1506, 'lng': -96.8236, 'label': 'Frisco, TX'},
}
