"""
tests/test_04_buyer_cart.py
============================
Test Cases 19–22: Buyer Discovery & Cart Management

TC-19  Nearby farmers API returns farms sorted by distance
TC-20  Search + filter (price < $5, rating > 4) → filtered results
TC-21  Add items from two farms → cart shows both with correct totals
TC-22  Remove item → clear cart → cart empty
"""

import pytest
import json
from tests.conftest import (full_login, set_farmer_profile_complete,
                             add_product, make_user)


# ─────────────────────────────────────────────────────────────────────────────
# TC-19  Geolocation-based discovery
# ─────────────────────────────────────────────────────────────────────────────
class TestTC19_GeoDiscovery:
    """Req 10.1, 10.2 — Nearby farmers sorted by distance."""

    def test_nearby_farmers_api_returns_json(self, client, app, buyer_user, farmer_user):
        set_farmer_profile_complete(app, farmer_user.user_id,
                                    lat=33.2148, lng=-97.1331)
        full_login(client, app, 'teja@buyer.com', 'BuyerPass1!')

        resp = client.get(
            '/geo/nearby-farmers?lat=33.2148&lng=-97.1331&radius_km=50',
            follow_redirects=True
        )
        assert resp.status_code == 200
        data = json.loads(resp.data)
        assert 'farmers' in data, "Response must contain 'farmers' key"
        assert 'count'   in data, "Response must contain 'count' key"

    def test_nearby_farmers_sorted_by_distance(self, client, app, buyer_user,
                                                farmer_user, farmer2_user):
        # Farmer1 at 33.2148, -97.1331 (Denton — ~0 km from query)
        # Farmer2 at 33.0462, -97.0072 (Lewisville — ~20 km from query)
        set_farmer_profile_complete(app, farmer_user.user_id,
                                    farm_name='Near Farm',
                                    lat=33.2148, lng=-97.1331)
        set_farmer_profile_complete(app, farmer2_user.user_id,
                                    farm_name='Far Farm',
                                    lat=33.0462, lng=-97.0072)
        add_product(app, farmer_user.user_id, name='Near Tomato')
        add_product(app, farmer2_user.user_id, name='Far Carrot')
        full_login(client, app, 'teja@buyer.com', 'BuyerPass1!')

        resp = client.get(
            '/geo/nearby-farmers?lat=33.2148&lng=-97.1331&radius_km=50',
        )
        assert resp.status_code == 200
        data = json.loads(resp.data)
        farms = data['farmers']
        assert len(farms) >= 2, "Both farms should appear within 50 km"
        # Verify sorted by distance ascending
        distances = [f['distance_km'] for f in farms]
        assert distances == sorted(distances), \
            "Farms must be sorted by distance (nearest first)"

    def test_farm_outside_radius_excluded(self, client, app, buyer_user, farmer_user):
        # Farmer in Frisco TX (~25 km from Denton)
        set_farmer_profile_complete(app, farmer_user.user_id,
                                    lat=33.1506, lng=-96.8236)
        add_product(app, farmer_user.user_id, name='Frisco Product')
        full_login(client, app, 'teja@buyer.com', 'BuyerPass1!')

        # Query with 5 km radius from Denton — Frisco should NOT appear
        resp = client.get(
            '/geo/nearby-farmers?lat=33.2148&lng=-97.1331&radius_km=5'
        )
        assert resp.status_code == 200
        data = json.loads(resp.data)
        assert data['count'] == 0 or all(
            f['distance_km'] <= 5 for f in data['farmers']
        ), "Farms outside the radius must be excluded"

    def test_paused_farm_excluded_from_discovery(self, client, app, buyer_user, farmer_user):
        set_farmer_profile_complete(app, farmer_user.user_id,
                                    lat=33.2148, lng=-97.1331)
        # Pause the farm
        with app.app_context():
            from models import db, FarmerProfile
            fp = FarmerProfile.query.filter_by(user_id=farmer_user.user_id).first()
            fp.is_accepting_orders = False
            db.session.commit()

        full_login(client, app, 'teja@buyer.com', 'BuyerPass1!')
        resp = client.get(
            '/geo/nearby-farmers?lat=33.2148&lng=-97.1331&radius_km=50'
        )
        data = json.loads(resp.data)
        assert data['count'] == 0, \
            "Paused farm must not appear in discovery results"


# ─────────────────────────────────────────────────────────────────────────────
# TC-20  Search + Filters (price, rating)
# ─────────────────────────────────────────────────────────────────────────────
class TestTC20_SearchAndFilters:
    """Req 11 — Category, Price range, Distance, Rating, Availability filters."""

    def _setup_products(self, app, farmer_user):
        """Create cheap (3.50) and expensive (12.00) tomatoes."""
        set_farmer_profile_complete(app, farmer_user.user_id)
        add_product(app, farmer_user.user_id, name='Cheap Tomatoes',
                    price=3.50, stock=50, category_id=1)
        add_product(app, farmer_user.user_id, name='Expensive Tomatoes',
                    price=12.00, stock=30, category_id=1)

    def test_search_by_name(self, client, app, farmer_user, buyer_user):
        self._setup_products(app, farmer_user)
        full_login(client, app, 'teja@buyer.com', 'BuyerPass1!')

        resp = client.get('/buyer/products?q=Tomato', follow_redirects=True)
        data = resp.data.decode()
        assert 'Tomatoes' in data or 'Tomato' in data, \
            "Search by name must return matching products"

    def test_filter_by_max_price(self, client, app, farmer_user, buyer_user):
        self._setup_products(app, farmer_user)
        full_login(client, app, 'teja@buyer.com', 'BuyerPass1!')

        resp = client.get('/buyer/products?max_price=5', follow_redirects=True)
        data = resp.data.decode()
        assert 'Cheap Tomatoes'     in data, "Cheap product must appear under $5 filter"
        assert 'Expensive Tomatoes' not in data, \
            "Expensive product must be excluded by max_price filter"

    def test_filter_by_category(self, client, app, farmer_user, buyer_user):
        set_farmer_profile_complete(app, farmer_user.user_id)
        add_product(app, farmer_user.user_id, name='Veg Product',
                    price=2.00, stock=30, category_id=1)
        add_product(app, farmer_user.user_id, name='Fruit Product',
                    price=3.00, stock=40, category_id=2)
        full_login(client, app, 'teja@buyer.com', 'BuyerPass1!')

        resp = client.get('/buyer/products?category_id=1', follow_redirects=True)
        data = resp.data.decode()
        assert 'Veg Product'   in data, "Vegetable product must appear in category filter"
        assert 'Fruit Product' not in data, \
            "Fruit product must not appear in vegetable category filter"

    def test_geo_api_filter_by_category(self, client, app, farmer_user, buyer_user):
        set_farmer_profile_complete(app, farmer_user.user_id,
                                    lat=33.2148, lng=-97.1331)
        add_product(app, farmer_user.user_id, name='VegOnly',
                    category_id=1, stock=10)
        full_login(client, app, 'teja@buyer.com', 'BuyerPass1!')

        resp = client.get(
            '/geo/nearby-farmers?lat=33.2148&lng=-97.1331&radius_km=50&category_id=2'
        )
        data = json.loads(resp.data)
        assert data['count'] == 0, \
            "Farm with only veg products must not appear when filtering by fruit category"


# ─────────────────────────────────────────────────────────────────────────────
# TC-21  Multi-farm cart — add from 2 farms, change quantity
# ─────────────────────────────────────────────────────────────────────────────
class TestTC21_CartMultiVendor:
    """Req 12.1, 12.3"""

    def test_add_items_from_two_different_farms(self, client, app,
                                                 farmer_user, farmer2_user, buyer_user):
        set_farmer_profile_complete(app, farmer_user.user_id)
        set_farmer_profile_complete(app, farmer2_user.user_id,
                                    farm_name='Ravi Farm', lat=33.04, lng=-97.00)
        pid1 = add_product(app, farmer_user.user_id, name='Potatoes',
                            price=2.75, stock=100)
        pid2 = add_product(app, farmer2_user.user_id, name='Onions',
                            price=1.50, stock=80)
        full_login(client, app, 'teja@buyer.com', 'BuyerPass1!')

        # Add both products to cart
        client.post('/buyer/cart/add',
                    data={'product_id': pid1, 'quantity': '1'})
        client.post('/buyer/cart/add',
                    data={'product_id': pid2, 'quantity': '1'})

        resp = client.get('/buyer/cart', follow_redirects=True)
        data = resp.data.decode()
        assert 'Potatoes' in data, "Potatoes must be in cart"
        assert 'Onions'   in data, "Onions must be in cart"

    def test_modify_quantity_updates_total(self, client, app,
                                            farmer_user, buyer_user):
        set_farmer_profile_complete(app, farmer_user.user_id)
        pid = add_product(app, farmer_user.user_id, name='Corn',
                          price=0.60, stock=50)
        full_login(client, app, 'teja@buyer.com', 'BuyerPass1!')

        client.post('/buyer/cart/add', data={'product_id': pid, 'quantity': '1'})
        # Update quantity from 1 to 5
        client.post('/buyer/cart/update',
                    data={'product_id': pid, 'quantity': '5'})

        resp = client.get('/buyer/cart', follow_redirects=True)
        data = resp.data.decode()
        # Total should be 5 × $0.60 = $3.00
        assert '3.00' in data or '3,00' in data, \
            "Cart total must reflect updated quantity (5 × $0.60 = $3.00)"

    def test_cart_persists_across_requests(self, client, app,
                                            farmer_user, buyer_user):
        set_farmer_profile_complete(app, farmer_user.user_id)
        pid = add_product(app, farmer_user.user_id, name='PersistProduct',
                          price=2.00, stock=20)
        full_login(client, app, 'teja@buyer.com', 'BuyerPass1!')
        client.post('/buyer/cart/add', data={'product_id': pid, 'quantity': '1'})

        # Fetch cart from a new request to verify session persistence
        resp = client.get('/buyer/cart')
        assert 'PersistProduct' in resp.data.decode(), \
            "Cart must persist across multiple requests"

    def test_cannot_add_more_than_available_stock(self, client, app,
                                                    farmer_user, buyer_user):
        set_farmer_profile_complete(app, farmer_user.user_id)
        pid = add_product(app, farmer_user.user_id, name='LimitedItem',
                          price=5.00, stock=3)
        full_login(client, app, 'teja@buyer.com', 'BuyerPass1!')

        resp = client.post('/buyer/cart/add',
                           data={'product_id': pid, 'quantity': '10'},
                           follow_redirects=True)
        data = resp.data.decode().lower()
        assert any(p in data for p in ['unavailable', 'insufficient', 'stock']), \
            "Adding more than available stock must show error"


# ─────────────────────────────────────────────────────────────────────────────
# TC-22  Remove item, then clear cart
# ─────────────────────────────────────────────────────────────────────────────
class TestTC22_RemoveAndClearCart:
    """Req 12.2, 12.4"""

    def _setup_cart(self, client, app, farmer_user, farmer2_user):
        set_farmer_profile_complete(app, farmer_user.user_id)
        set_farmer_profile_complete(app, farmer2_user.user_id,
                                    farm_name='Ravi Farm', lat=33.04, lng=-97.00)
        pid1 = add_product(app, farmer_user.user_id, name='Potatoes2', price=2.00, stock=50)
        pid2 = add_product(app, farmer2_user.user_id, name='Onions2', price=1.00, stock=30)
        client.post('/buyer/cart/add', data={'product_id': pid1, 'quantity': '2'})
        client.post('/buyer/cart/add', data={'product_id': pid2, 'quantity': '2'})
        return pid1, pid2

    def test_remove_single_item_from_cart(self, client, app,
                                           farmer_user, farmer2_user, buyer_user):
        full_login(client, app, 'teja@buyer.com', 'BuyerPass1!')
        pid1, pid2 = self._setup_cart(client, app, farmer_user, farmer2_user)

        client.post(f'/buyer/cart/remove/{pid2}', follow_redirects=True)

        resp = client.get('/buyer/cart')
        data = resp.data.decode()
        assert 'Potatoes2' in data, "Remaining item must still be in cart"
        assert 'Onions2'   not in data, "Removed item must be gone from cart"

    def test_clear_cart_empties_everything(self, client, app,
                                            farmer_user, farmer2_user, buyer_user):
        full_login(client, app, 'teja@buyer.com', 'BuyerPass1!')
        self._setup_cart(client, app, farmer_user, farmer2_user)

        client.post('/buyer/cart/clear', follow_redirects=True)

        resp = client.get('/buyer/cart', follow_redirects=True)
        data = resp.data.decode()
        assert 'Potatoes2' not in data, "All items must be gone after clear"
        assert 'Onions2'   not in data, "All items must be gone after clear"
        assert any(p in data.lower() for p in ['empty', 'no items', 'cart is empty']), \
            "Empty cart message must be shown"

    def test_remove_then_clear_leaves_empty_cart(self, client, app,
                                                   farmer_user, farmer2_user, buyer_user):
        full_login(client, app, 'teja@buyer.com', 'BuyerPass1!')
        pid1, pid2 = self._setup_cart(client, app, farmer_user, farmer2_user)

        # Remove Onions first
        client.post(f'/buyer/cart/remove/{pid2}')
        # Then clear remaining
        client.post('/buyer/cart/clear')

        resp = client.get('/buyer/cart', follow_redirects=True)
        data = resp.data.decode().lower()
        assert any(p in data for p in ['empty', 'no items', 'cart is empty']), \
            "Cart must be completely empty after remove + clear"
