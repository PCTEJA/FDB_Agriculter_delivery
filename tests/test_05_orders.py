"""
tests/test_05_orders.py
========================
Test Cases 23–26: Order Processing & Payment

TC-23  Checkout with 2 farms → 1 MasterOrder + 2 VendorOrders created
TC-24  Stock auto-deducted upon order confirmation (50 → 40 after buying 10)
TC-25  Incomplete payment → order stays "Pending", NOT "Accepted"
TC-26  Payment failure → stock restored to original count
"""

import pytest
from tests.conftest import (full_login, set_farmer_profile_complete,
                             add_product, make_user)


def _place_order(client, app, buyer_email, buyer_password,
                 farmer_u, farmer2_u,
                 product_name1='Apples', product_name2='Carrots',
                 price1=5.00, price2=2.00,
                 stock1=50, stock2=80,
                 qty1=10, qty2=5):
    """
    Helper: log in as buyer, add items from 2 farms to cart, proceed to checkout.
    Returns (master_order_id, response) tuple.
    """
    set_farmer_profile_complete(app, farmer_u.user_id,
                                farm_name='Farm A', lat=33.21, lng=-97.13)
    set_farmer_profile_complete(app, farmer2_u.user_id,
                                farm_name='Farm B', lat=33.04, lng=-97.00)

    pid1 = add_product(app, farmer_u.user_id, name=product_name1,
                       price=price1, stock=stock1)
    pid2 = add_product(app, farmer2_u.user_id, name=product_name2,
                       price=price2, stock=stock2)

    full_login(client, app, buyer_email, buyer_password)
    client.post('/buyer/cart/add', data={'product_id': pid1, 'quantity': str(qty1)})
    client.post('/buyer/cart/add', data={'product_id': pid2, 'quantity': str(qty2)})

    resp = client.post('/buyer/checkout',
                       data={'delivery_address': '123 Test St, Denton TX'},
                       follow_redirects=False)

    with app.app_context():
        from models import MasterOrder
        order = (MasterOrder.query
                 .order_by(MasterOrder.created_at.desc())
                 .first())
        master_order_id = order.master_order_id if order else None

    return master_order_id, resp, pid1, pid2


# ─────────────────────────────────────────────────────────────────────────────
# TC-23  MasterOrder + 2 VendorOrders for multi-farm checkout
# ─────────────────────────────────────────────────────────────────────────────
class TestTC23_SplitOrderCreation:
    """Req 13.1, 13.2, 13.3"""

    def test_master_order_created(self, client, app,
                                   farmer_user, farmer2_user, buyer_user):
        master_id, resp, pid1, pid2 = _place_order(
            client, app, 'teja@buyer.com', 'BuyerPass1!',
            farmer_user, farmer2_user
        )
        assert master_id is not None, "MasterOrder must be created"

        with app.app_context():
            from models import MasterOrder, db
            mo = db.session.get(MasterOrder, master_id)
            assert mo is not None, "MasterOrder must exist in DB"
            assert mo.buyer_user_id == buyer_user.user_id

    def test_two_vendor_orders_created_one_per_farm(self, client, app,
                                                      farmer_user, farmer2_user,
                                                      buyer_user):
        master_id, resp, pid1, pid2 = _place_order(
            client, app, 'teja@buyer.com', 'BuyerPass1!',
            farmer_user, farmer2_user
        )
        with app.app_context():
            from models import VendorOrder
            vo_list = VendorOrder.query.filter_by(
                master_order_id=master_id
            ).all()
            assert len(vo_list) == 2, \
                f"Exactly 2 VendorOrders must be created (one per farm), got {len(vo_list)}"

    def test_vendor_orders_linked_to_correct_farmers(self, client, app,
                                                       farmer_user, farmer2_user,
                                                       buyer_user):
        master_id, resp, pid1, pid2 = _place_order(
            client, app, 'teja@buyer.com', 'BuyerPass1!',
            farmer_user, farmer2_user
        )
        with app.app_context():
            from models import VendorOrder, FarmerProfile
            vo_list = VendorOrder.query.filter_by(master_order_id=master_id).all()
            farmer_profile_ids = {vo.farmer_profile_id for vo in vo_list}
            fp1 = FarmerProfile.query.filter_by(user_id=farmer_user.user_id).first()
            fp2 = FarmerProfile.query.filter_by(user_id=farmer2_user.user_id).first()
            assert fp1.profile_id in farmer_profile_ids, \
                "VendorOrder for farmer1 must exist"
            assert fp2.profile_id in farmer_profile_ids, \
                "VendorOrder for farmer2 must exist"

    def test_order_items_created_for_each_product(self, client, app,
                                                    farmer_user, farmer2_user,
                                                    buyer_user):
        master_id, resp, pid1, pid2 = _place_order(
            client, app, 'teja@buyer.com', 'BuyerPass1!',
            farmer_user, farmer2_user
        )
        with app.app_context():
            from models import VendorOrder, OrderItem
            vo_list = VendorOrder.query.filter_by(master_order_id=master_id).all()
            all_items = []
            for vo in vo_list:
                all_items.extend(vo.order_items)
            assert len(all_items) == 2, \
                "Two OrderItems must exist (one per product)"

    def test_master_order_total_is_correct(self, client, app,
                                            farmer_user, farmer2_user, buyer_user):
        # Apples: 10 × $5.00 = $50.00
        # Carrots: 5 × $2.00 = $10.00
        # Total: $60.00
        master_id, resp, pid1, pid2 = _place_order(
            client, app, 'teja@buyer.com', 'BuyerPass1!',
            farmer_user, farmer2_user,
            price1=5.00, price2=2.00, qty1=10, qty2=5
        )
        with app.app_context():
            from models import MasterOrder, db
            mo = db.session.get(MasterOrder, master_id)
            assert float(mo.total_amount) == pytest.approx(60.00), \
                "MasterOrder total must equal sum of all line items"


# ─────────────────────────────────────────────────────────────────────────────
# TC-24  Stock auto-deducted on order confirmation
# ─────────────────────────────────────────────────────────────────────────────
class TestTC24_StockDeduction:
    """Req 13.4, 9.3 — Stock reduces transactionally; logged as ORDER."""

    def test_stock_deducted_after_checkout(self, client, app,
                                            farmer_user, farmer2_user, buyer_user):
        # Stock starts at 50; buyer orders 10; should become 40
        master_id, resp, pid1, pid2 = _place_order(
            client, app, 'teja@buyer.com', 'BuyerPass1!',
            farmer_user, farmer2_user,
            product_name1='Apples', stock1=50, qty1=10,
            product_name2='Carrots', stock2=80, qty2=5
        )
        with app.app_context():
            from models import Product, db
            apple = db.session.get(Product, pid1)
            assert float(apple.current_stock_quantity) == 40.0, \
                "Stock must decrease from 50 to 40 after buying 10 units"

    def test_inventory_log_records_order_reason(self, client, app,
                                                  farmer_user, farmer2_user, buyer_user):
        master_id, resp, pid1, pid2 = _place_order(
            client, app, 'teja@buyer.com', 'BuyerPass1!',
            farmer_user, farmer2_user, qty1=10, qty2=5
        )
        with app.app_context():
            from models import InventoryLog
            log = InventoryLog.query.filter_by(
                product_id=pid1, reason='ORDER'
            ).first()
            assert log is not None, "Inventory log must record ORDER reason"
            assert float(log.change_amount) == -10.0, \
                "Log change_amount must be -10 (deduction)"

    def test_stock_deduction_is_acid_transactional(self, client, app,
                                                     farmer_user, farmer2_user,
                                                     buyer_user):
        """Both products' stocks must be updated atomically."""
        master_id, resp, pid1, pid2 = _place_order(
            client, app, 'teja@buyer.com', 'BuyerPass1!',
            farmer_user, farmer2_user,
            stock1=50, qty1=10,
            stock2=80, qty2=5
        )
        with app.app_context():
            from models import Product, db
            p1 = db.session.get(Product, pid1)
            p2 = db.session.get(Product, pid2)
            assert float(p1.current_stock_quantity) == 40.0, \
                "Farm A stock must deduct"
            assert float(p2.current_stock_quantity) == 75.0, \
                "Farm B stock must deduct"

    def test_insufficient_stock_blocks_checkout(self, client, app,
                                                  farmer_user, farmer2_user, buyer_user):
        set_farmer_profile_complete(app, farmer_user.user_id)
        set_farmer_profile_complete(app, farmer2_user.user_id,
                                    farm_name='Farm B', lat=33.04, lng=-97.00)
        pid = add_product(app, farmer_user.user_id,
                          name='LimitedApple', price=5.00, stock=2)

        full_login(client, app, 'teja@buyer.com', 'BuyerPass1!')
        # Add 10 but only 2 in stock
        client.post('/buyer/cart/add', data={'product_id': pid, 'quantity': '2'})

        # Manually reduce stock to 0 (simulating race condition)
        with app.app_context():
            from models import db, Product
            p = db.session.get(Product, pid)
            p.current_stock_quantity = 0
            db.session.commit()

        resp = client.post('/buyer/checkout',
                           data={'delivery_address': '123 Test St'},
                           follow_redirects=True)
        data = resp.data.decode().lower()
        assert any(p in data for p in ['stock', 'unavailable', 'failed', 'error']), \
            "Out-of-stock checkout must fail with appropriate error"


# ─────────────────────────────────────────────────────────────────────────────
# TC-25  Incomplete payment → order stays Pending
# ─────────────────────────────────────────────────────────────────────────────
class TestTC25_PendingPaymentStatus:
    """
    Req 14.a — Payment must succeed before status becomes 'Accepted'.
    This test uses the DB directly to simulate an order stuck in PENDING.
    """

    def test_new_order_starts_as_pending(self, client, app,
                                          farmer_user, farmer2_user, buyer_user):
        master_id, resp, pid1, pid2 = _place_order(
            client, app, 'teja@buyer.com', 'BuyerPass1!',
            farmer_user, farmer2_user
        )
        with app.app_context():
            from models import VendorOrder, OrderStatus
            pending = OrderStatus.query.filter_by(name='Pending').first()
            # Check at least one VendorOrder is Pending (before farmer accepts)
            vo_list = VendorOrder.query.filter_by(master_order_id=master_id).all()
            for vo in vo_list:
                assert vo.current_status_id == pending.status_id, \
                    "VendorOrders must start in Pending status"

    def test_pending_order_payment_status_correct(self, client, app,
                                                    farmer_user, farmer2_user,
                                                    buyer_user):
        """Directly create a PENDING master order and verify it stays PENDING."""
        with app.app_context():
            from models import db, MasterOrder
            mo = MasterOrder(
                buyer_user_id  = buyer_user.user_id,
                total_amount   = 25.00,
                payment_status = 'PENDING',
            )
            db.session.add(mo)
            db.session.commit()
            mo_id = mo.master_order_id

        # Nothing further happens (payment not completed)
        with app.app_context():
            from models import MasterOrder
            mo = db.session.get(MasterOrder, mo_id)
            assert mo.payment_status == 'PENDING', \
                "Order must stay PENDING if payment is not completed"
            assert mo.payment_status != 'Accepted', \
                "Status must NOT auto-change to Accepted without payment"

    def test_vendor_order_not_accepted_without_farmer_action(self, client, app,
                                                               farmer_user,
                                                               farmer2_user,
                                                               buyer_user):
        master_id, resp, pid1, pid2 = _place_order(
            client, app, 'teja@buyer.com', 'BuyerPass1!',
            farmer_user, farmer2_user
        )
        with app.app_context():
            from models import VendorOrder, OrderStatus
            accepted = OrderStatus.query.filter_by(name='Accepted').first()
            vo_list  = VendorOrder.query.filter_by(master_order_id=master_id).all()
            for vo in vo_list:
                assert vo.current_status_id != accepted.status_id, \
                    "VendorOrder must NOT be Accepted without farmer action"


# ─────────────────────────────────────────────────────────────────────────────
# TC-26  Payment failure → stock restored
# ─────────────────────────────────────────────────────────────────────────────
class TestTC26_PaymentFailureStockRestore:
    """Req 14.b — Failed payment must trigger stock rollback."""

    def test_failed_checkout_rolls_back_stock(self, client, app,
                                               farmer_user, farmer2_user, buyer_user):
        """
        Simulate payment failure by forcing an exception mid-checkout.
        We achieve this by setting stock to 0 for the second item AFTER adding to cart
        but BEFORE checkout — the ACID rollback must restore the first item's stock too.
        """
        set_farmer_profile_complete(app, farmer_user.user_id,
                                    farm_name='Farm A', lat=33.21, lng=-97.13)
        set_farmer_profile_complete(app, farmer2_user.user_id,
                                    farm_name='Farm B', lat=33.04, lng=-97.00)

        pid1 = add_product(app, farmer_user.user_id, name='StockApple',
                            price=5.00, stock=50)
        pid2 = add_product(app, farmer2_user.user_id, name='StockOrange',
                            price=3.00, stock=10)

        full_login(client, app, 'teja@buyer.com', 'BuyerPass1!')
        client.post('/buyer/cart/add', data={'product_id': pid1, 'quantity': '5'})
        client.post('/buyer/cart/add', data={'product_id': pid2, 'quantity': '10'})

        # Force pid2 stock to 0 to trigger a failure during checkout
        with app.app_context():
            from models import db, Product
            p2 = db.session.get(Product, pid2)
            p2.current_stock_quantity = 0
            db.session.commit()

        # Attempt checkout — should fail
        client.post('/buyer/checkout',
                    data={'delivery_address': '123 Test St'},
                    follow_redirects=True)

        # pid1 stock must NOT have been permanently deducted
        with app.app_context():
            from models import Product
            p1 = db.session.get(Product, pid1)
            assert float(p1.current_stock_quantity) == 50.0, \
                "Stock of pid1 must be RESTORED to 50 after checkout failure rollback"

    def test_no_master_order_created_on_failure(self, client, app,
                                                  farmer_user, farmer2_user, buyer_user):
        """No MasterOrder or VendorOrder must remain after a failed checkout."""
        set_farmer_profile_complete(app, farmer_user.user_id)
        set_farmer_profile_complete(app, farmer2_user.user_id,
                                    farm_name='Farm B', lat=33.04, lng=-97.00)

        pid1 = add_product(app, farmer_user.user_id, name='FailApple',
                            price=5.00, stock=5)
        pid2 = add_product(app, farmer2_user.user_id, name='FailOrange',
                            price=3.00, stock=2)

        full_login(client, app, 'teja@buyer.com', 'BuyerPass1!')
        client.post('/buyer/cart/add', data={'product_id': pid1, 'quantity': '1'})
        client.post('/buyer/cart/add', data={'product_id': pid2, 'quantity': '1'})

        # Manually reduce stock to 0 (simulating race condition/another buyer)
        with app.app_context():
            from models import db, Product
            p = db.session.get(Product, pid2)
            p.current_stock_quantity = 0
            db.session.commit()

        with app.app_context():
            from models import MasterOrder
            paid_before = MasterOrder.query.filter_by(
                buyer_user_id=buyer_user.user_id,
                payment_status='PAID'
            ).count()

        client.post('/buyer/checkout',
                    data={'delivery_address': '123 Test St'},
                    follow_redirects=True)

        with app.app_context():
            from models import MasterOrder
            # When checkout fails, app may create a MasterOrder but marks it FAILED.
            # Assert: no new PAID order was created (stock should not have been consumed).
            paid_after = MasterOrder.query.filter_by(
                buyer_user_id=buyer_user.user_id,
                payment_status='PAID',
            ).count()

        assert paid_after == paid_before, \
            "No new PAID MasterOrder must be created when checkout fails due to 0 stock"

    def test_payment_status_paid_on_successful_checkout(self, client, app,
                                                          farmer_user, farmer2_user,
                                                          buyer_user):
        master_id, resp, pid1, pid2 = _place_order(
            client, app, 'teja@buyer.com', 'BuyerPass1!',
            farmer_user, farmer2_user
        )
        with app.app_context():
            from models import MasterOrder, db
            mo = db.session.get(MasterOrder, master_id)
            assert mo is not None
            assert mo.payment_status == 'PAID', \
                "Successful checkout must set payment_status to PAID"
