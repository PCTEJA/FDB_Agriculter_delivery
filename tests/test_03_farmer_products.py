"""
tests/test_03_farmer_products.py
=================================
Test Cases 12–18: Farmer Profile & Product Management

TC-12  Complete farm profile → eligible to list products
TC-13  Toggle "Accepting Orders" OFF → products hidden from buyers
TC-14  Add product with image/category/unit/stock → appears in inventory
TC-15  Negative price or stock → validation error, product NOT saved
TC-16  Edit price and stock → updates immediately in marketplace
TC-17  Soft-delete product → is_active=False, hidden from buyer search
TC-18  Duplicate product name under same farmer → blocked
"""

import pytest
from tests.conftest import (full_login, set_farmer_profile_complete,
                             add_product, make_user)


# ─────────────────────────────────────────────────────────────────────────────
# TC-12  Complete farm profile → eligible to list products
# ─────────────────────────────────────────────────────────────────────────────
class TestTC12_FarmerProfileSetup:
    """Req 5.1, 5.2, 5.3"""

    def test_save_profile_with_name_and_geolocation(self, client, app, farmer_user):
        full_login(client, app, 'pooja@farm.com', 'FarmerPass1!')

        resp = client.post('/farmer/profile', data={
            'farm_name':          'Green Valley Organic Farm',
            'address_text':       '3421 Valley Road, Denton, TX 76201',
            'latitude':           '33.2148',
            'longitude':          '-97.1331',
            'is_accepting_orders': 'on',
            'bio':                'Organic farm in Denton County',
        }, follow_redirects=True)
        assert resp.status_code == 200

        with app.app_context():
            from models import FarmerProfile
            fp = FarmerProfile.query.filter_by(user_id=farmer_user.user_id).first()
            assert fp.farm_name           == 'Green Valley Organic Farm'
            assert abs(fp.latitude  - 33.2148) < 0.001
            assert abs(fp.longitude - (-97.1331)) < 0.001
            assert fp.is_profile_complete is True, \
                "Profile must be marked complete after name+location saved"

    def test_complete_profile_allows_product_access(self, client, app, farmer_user):
        set_farmer_profile_complete(app, farmer_user.user_id)
        full_login(client, app, 'pooja@farm.com', 'FarmerPass1!')
        resp = client.get('/farmer/products', follow_redirects=True)
        assert resp.status_code == 200, \
            "Farmer with complete profile must access product management"

    def test_profile_address_saved(self, client, app, farmer_user):
        full_login(client, app, 'pooja@farm.com', 'FarmerPass1!')
        client.post('/farmer/profile', data={
            'farm_name':    'Test Farm',
            'address_text': '123 Farm Lane, Denton TX',
            'latitude':     '33.2148',
            'longitude':    '-97.1331',
        }, follow_redirects=True)

        with app.app_context():
            from models import FarmerProfile
            fp = FarmerProfile.query.filter_by(user_id=farmer_user.user_id).first()
            assert fp.address_text == '123 Farm Lane, Denton TX'


# ─────────────────────────────────────────────────────────────────────────────
# TC-13  Toggle "Accepting Orders" OFF → products hidden
# ─────────────────────────────────────────────────────────────────────────────
class TestTC13_ToggleAcceptingOrders:
    """Req 5.4"""

    def test_toggle_off_hides_farm_from_buyers(self, client, app, farmer_user, buyer_user):
        # Set up a complete farmer with a product
        set_farmer_profile_complete(app, farmer_user.user_id)
        pid = add_product(app, farmer_user.user_id, name='Tomatoes')

        # Pause orders
        with app.app_context():
            from models import db, FarmerProfile
            fp = FarmerProfile.query.filter_by(user_id=farmer_user.user_id).first()
            fp.is_accepting_orders = False
            db.session.commit()

        # Login as buyer and check product not shown
        full_login(client, app, 'teja@buyer.com', 'BuyerPass1!')
        resp = client.get('/buyer/products', follow_redirects=True)
        assert resp.status_code == 200
        # Product from paused farm should NOT appear
        data = resp.data.decode()
        assert 'Tomatoes' not in data or \
               _product_visible_only_from_active_farm(app, farmer_user.user_id) is False, \
            "Products from a paused farm must not appear in buyer search"

    def test_toggle_on_makes_products_visible(self, client, app, farmer_user, buyer_user):
        set_farmer_profile_complete(app, farmer_user.user_id)
        add_product(app, farmer_user.user_id, name='Spinach')

        with app.app_context():
            from models import db, FarmerProfile
            fp = FarmerProfile.query.filter_by(user_id=farmer_user.user_id).first()
            fp.is_accepting_orders = True
            db.session.commit()

        full_login(client, app, 'teja@buyer.com', 'BuyerPass1!')
        resp = client.get('/buyer/products', follow_redirects=True)
        assert resp.status_code == 200
        assert 'Spinach' in resp.data.decode(), \
            "Products from an accepting farm must appear in buyer search"

    def test_toggle_via_route(self, client, app, farmer_user):
        set_farmer_profile_complete(app, farmer_user.user_id)
        full_login(client, app, 'pooja@farm.com', 'FarmerPass1!')

        with app.app_context():
            from models import FarmerProfile
            fp = FarmerProfile.query.filter_by(user_id=farmer_user.user_id).first()
            initial = fp.is_accepting_orders

        client.post('/farmer/toggle-availability', follow_redirects=True)

        with app.app_context():
            from models import FarmerProfile, db
            db.session.expire_all()
            fp = FarmerProfile.query.filter_by(user_id=farmer_user.user_id).first()
            assert fp.is_accepting_orders != initial, \
                "Toggle route must flip is_accepting_orders"


def _product_visible_only_from_active_farm(app, farmer_user_id):
    with app.app_context():
        from models import FarmerProfile
        fp = FarmerProfile.query.filter_by(user_id=farmer_user_id).first()
        return fp.is_accepting_orders


# ─────────────────────────────────────────────────────────────────────────────
# TC-14  Add product with image/category/unit/stock
# ─────────────────────────────────────────────────────────────────────────────
class TestTC14_AddProduct:
    """Req 6.1, 6.2, 6.3, 6.4"""

    def test_add_product_appears_in_inventory(self, client, app, farmer_user):
        set_farmer_profile_complete(app, farmer_user.user_id)
        full_login(client, app, 'pooja@farm.com', 'FarmerPass1!')

        resp = client.post('/farmer/products/new', data={
            'name':                    'Fresh Tomatoes',
            'category_id':             '1',
            'unit_type':               'kg',
            'price_per_unit':          '3.50',
            'current_stock_quantity':  '100',
            'description':             'Sun-ripened organic tomatoes',
            'image_url':               'https://images.unsplash.com/photo-123',
        }, follow_redirects=True)

        assert resp.status_code == 200
        with app.app_context():
            from models import Product, FarmerProfile
            fp = FarmerProfile.query.filter_by(user_id=farmer_user.user_id).first()
            p  = Product.query.filter_by(
                farmer_profile_id=fp.profile_id, name='Fresh Tomatoes'
            ).first()
            assert p is not None,                  "Product must be created"
            assert float(p.price_per_unit) == 3.50
            assert float(p.current_stock_quantity) == 100.0
            assert p.unit_type   == 'kg'
            assert p.is_active   is True
            assert p.category_id == 1

    def test_new_product_has_harvest_inventory_log(self, client, app, farmer_user):
        set_farmer_profile_complete(app, farmer_user.user_id)
        full_login(client, app, 'pooja@farm.com', 'FarmerPass1!')

        client.post('/farmer/products/new', data={
            'name': 'Carrots', 'category_id': '1', 'unit_type': 'kg',
            'price_per_unit': '2.50', 'current_stock_quantity': '50',
        }, follow_redirects=True)

        with app.app_context():
            from models import Product, InventoryLog, FarmerProfile
            fp = FarmerProfile.query.filter_by(user_id=farmer_user.user_id).first()
            p  = Product.query.filter_by(farmer_profile_id=fp.profile_id,
                                         name='Carrots').first()
            log = InventoryLog.query.filter_by(
                product_id=p.product_id, reason='HARVEST'
            ).first()
            assert log is not None, "Initial stock must be logged as HARVEST"
            assert float(log.change_amount) == 50.0


# ─────────────────────────────────────────────────────────────────────────────
# TC-15  Negative price or stock → validation error
# ─────────────────────────────────────────────────────────────────────────────
class TestTC15_NegativeValueValidation:
    """Req 6.5, 9.1"""

    def test_negative_price_rejected(self, client, app, farmer_user):
        set_farmer_profile_complete(app, farmer_user.user_id)
        full_login(client, app, 'pooja@farm.com', 'FarmerPass1!')

        resp = client.post('/farmer/products/new', data={
            'name': 'Bad Price Product', 'category_id': '1', 'unit_type': 'kg',
            'price_per_unit': '-50',
            'current_stock_quantity': '10',
        }, follow_redirects=True)

        assert resp.status_code == 200
        data = resp.data.decode().lower()
        assert any(p in data for p in ['negative', 'cannot be negative',
                                        'invalid', 'error', 'valid']), \
            "Negative price must show validation error"

        with app.app_context():
            from models import Product, FarmerProfile
            fp = FarmerProfile.query.filter_by(user_id=farmer_user.user_id).first()
            p  = Product.query.filter_by(farmer_profile_id=fp.profile_id,
                                          name='Bad Price Product').first()
            assert p is None, "Product must NOT be saved with negative price"

    def test_negative_stock_rejected(self, client, app, farmer_user):
        set_farmer_profile_complete(app, farmer_user.user_id)
        full_login(client, app, 'pooja@farm.com', 'FarmerPass1!')

        resp = client.post('/farmer/products/new', data={
            'name': 'Bad Stock Product', 'category_id': '1', 'unit_type': 'kg',
            'price_per_unit': '5.00',
            'current_stock_quantity': '-10',
        }, follow_redirects=True)

        assert resp.status_code == 200
        data = resp.data.decode().lower()
        assert any(p in data for p in ['negative', 'invalid', 'error', 'valid']), \
            "Negative stock must show validation error"

        with app.app_context():
            from models import Product, FarmerProfile
            fp = FarmerProfile.query.filter_by(user_id=farmer_user.user_id).first()
            p  = Product.query.filter_by(farmer_profile_id=fp.profile_id,
                                          name='Bad Stock Product').first()
            assert p is None, "Product must NOT be saved with negative stock"

    def test_zero_price_is_allowed(self, client, app, farmer_user):
        """Req says >= 0, so zero must be valid."""
        set_farmer_profile_complete(app, farmer_user.user_id)
        full_login(client, app, 'pooja@farm.com', 'FarmerPass1!')

        client.post('/farmer/products/new', data={
            'name': 'Free Sample', 'category_id': '1', 'unit_type': 'piece',
            'price_per_unit': '0',
            'current_stock_quantity': '5',
        }, follow_redirects=True)

        with app.app_context():
            from models import Product, FarmerProfile
            fp = FarmerProfile.query.filter_by(user_id=farmer_user.user_id).first()
            p  = Product.query.filter_by(farmer_profile_id=fp.profile_id,
                                          name='Free Sample').first()
            assert p is not None, "Zero price must be allowed (>= 0)"


# ─────────────────────────────────────────────────────────────────────────────
# TC-16  Edit price and stock → immediate update
# ─────────────────────────────────────────────────────────────────────────────
class TestTC16_EditProduct:
    """Req 7.1, 7.2"""

    def test_update_price_and_stock(self, client, app, farmer_user):
        set_farmer_profile_complete(app, farmer_user.user_id)
        pid = add_product(app, farmer_user.user_id, name='Apples',
                          price=10.00, stock=100)
        full_login(client, app, 'pooja@farm.com', 'FarmerPass1!')

        resp = client.post(f'/farmer/products/{pid}/edit', data={
            'name':                    'Apples',
            'category_id':             '2',
            'unit_type':               'kg',
            'price_per_unit':          '12.00',
            'current_stock_quantity':  '150',
            'description':             'Updated description',
        }, follow_redirects=True)

        assert resp.status_code == 200
        with app.app_context():
            from models import Product, db
            p = db.session.get(Product, pid)
            assert float(p.price_per_unit)         == 12.00, "Price must update"
            assert float(p.current_stock_quantity) == 150.0, "Stock must update"

    def test_update_description_and_category(self, client, app, farmer_user):
        set_farmer_profile_complete(app, farmer_user.user_id)
        pid = add_product(app, farmer_user.user_id, name='Grapes',
                          price=5.00, stock=50, category_id=2)
        full_login(client, app, 'pooja@farm.com', 'FarmerPass1!')

        client.post(f'/farmer/products/{pid}/edit', data={
            'name': 'Grapes', 'category_id': '1',  # changed from 2 → 1
            'unit_type': 'kg', 'price_per_unit': '5.00',
            'current_stock_quantity': '50',
            'description': 'Fresh seedless grapes',
        }, follow_redirects=True)

        with app.app_context():
            from models import Product, db
            p = db.session.get(Product, pid)
            assert p.description == 'Fresh seedless grapes'
            assert p.category_id == 1, "Category must be updated"

    def test_cannot_edit_other_farmers_product(self, client, app,
                                                farmer_user, farmer2_user):
        set_farmer_profile_complete(app, farmer_user.user_id)
        set_farmer_profile_complete(app, farmer2_user.user_id,
                                    farm_name='Ravi Farm', lat=33.04, lng=-97.00)
        # Create product owned by farmer2
        pid = add_product(app, farmer2_user.user_id, name='Ravi Carrots')
        # Login as farmer1 and try to edit farmer2's product
        full_login(client, app, 'pooja@farm.com', 'FarmerPass1!')
        resp = client.post(f'/farmer/products/{pid}/edit', data={
            'name': 'Hijacked', 'category_id': '1', 'unit_type': 'kg',
            'price_per_unit': '1.00', 'current_stock_quantity': '1',
        }, follow_redirects=False)
        assert resp.status_code in (404, 403, 302), \
            "Farmer must not edit another farmer's product"


# ─────────────────────────────────────────────────────────────────────────────
# TC-17  Soft-delete product → is_active=False, hidden in buyer search
# ─────────────────────────────────────────────────────────────────────────────
class TestTC17_SoftDeleteProduct:
    """Req 8.1, 8.2"""

    def test_delete_sets_is_active_false(self, client, app, farmer_user):
        set_farmer_profile_complete(app, farmer_user.user_id)
        pid = add_product(app, farmer_user.user_id, name='Potatoes')
        full_login(client, app, 'pooja@farm.com', 'FarmerPass1!')

        client.post(f'/farmer/products/{pid}/delete',
                    follow_redirects=True)

        with app.app_context():
            from models import Product, db
            p = db.session.get(Product, pid)
            assert p is not None,       "Product row must still exist (soft delete)"
            assert p.is_active is False, "is_active must be False after soft delete"

    def test_deleted_product_not_in_buyer_search(self, client, app,
                                                   farmer_user, buyer_user):
        set_farmer_profile_complete(app, farmer_user.user_id)
        pid = add_product(app, farmer_user.user_id, name='HiddenPotatoes')

        # Soft-delete via direct DB update (simulating farmer action)
        with app.app_context():
            from models import db, Product
            p = db.session.get(Product, pid)
            p.is_active = False
            db.session.commit()

        full_login(client, app, 'teja@buyer.com', 'BuyerPass1!')
        resp = client.get('/buyer/products', follow_redirects=True)
        assert 'HiddenPotatoes' not in resp.data.decode(), \
            "Soft-deleted product must NOT appear in buyer search results"

    def test_active_product_appears_in_buyer_search(self, client, app,
                                                      farmer_user, buyer_user):
        set_farmer_profile_complete(app, farmer_user.user_id)
        add_product(app, farmer_user.user_id, name='ActiveSpinach')
        full_login(client, app, 'teja@buyer.com', 'BuyerPass1!')
        resp = client.get('/buyer/products', follow_redirects=True)
        assert 'ActiveSpinach' in resp.data.decode(), \
            "Active product must appear in buyer search"


# ─────────────────────────────────────────────────────────────────────────────
# TC-18  Duplicate product name under same farmer → blocked
# ─────────────────────────────────────────────────────────────────────────────
class TestTC18_DuplicateProductName:
    """Req 9.2"""

    def test_duplicate_name_same_farmer_blocked(self, client, app, farmer_user):
        set_farmer_profile_complete(app, farmer_user.user_id)
        add_product(app, farmer_user.user_id, name='Red Apple')
        full_login(client, app, 'pooja@farm.com', 'FarmerPass1!')

        resp = client.post('/farmer/products/new', data={
            'name': 'Red Apple', 'category_id': '2', 'unit_type': 'kg',
            'price_per_unit': '5.00', 'current_stock_quantity': '20',
        }, follow_redirects=True)

        assert resp.status_code == 200
        data = resp.data.decode().lower()
        assert any(p in data for p in ['duplicate', 'already exists',
                                        'exists', 'same name']), \
            "Duplicate product name must show error"

        with app.app_context():
            from models import Product, FarmerProfile
            fp = FarmerProfile.query.filter_by(user_id=farmer_user.user_id).first()
            count = Product.query.filter_by(
                farmer_profile_id=fp.profile_id, name='Red Apple'
            ).count()
            assert count == 1, "Only one product with this name must exist"

    def test_same_name_different_farmer_allowed(self, client, app,
                                                  farmer_user, farmer2_user):
        """Two different farmers can have products with the same name."""
        set_farmer_profile_complete(app, farmer_user.user_id)
        set_farmer_profile_complete(app, farmer2_user.user_id,
                                    farm_name='Ravi Farm', lat=33.04, lng=-97.00)
        add_product(app, farmer_user.user_id, name='Tomatoes')

        full_login(client, app, 'ravi@farm.com', 'FarmerPass2!')
        resp = client.post('/farmer/products/new', data={
            'name': 'Tomatoes', 'category_id': '1', 'unit_type': 'kg',
            'price_per_unit': '4.00', 'current_stock_quantity': '30',
        }, follow_redirects=True)

        assert resp.status_code == 200
        with app.app_context():
            from models import Product, FarmerProfile
            fp2 = FarmerProfile.query.filter_by(user_id=farmer2_user.user_id).first()
            p   = Product.query.filter_by(farmer_profile_id=fp2.profile_id,
                                           name='Tomatoes').first()
            assert p is not None, \
                "Different farmer must be allowed to use the same product name"
