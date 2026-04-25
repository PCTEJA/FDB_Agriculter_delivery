"""
tests/test_06_admin.py
=======================
Test Cases 27–29: Admin Functionality

TC-27  Admin suspends user → user status=Suspended, cannot log in
TC-28  Admin overrides order status from Pending → Cancelled
TC-29  Admin views Transaction Logs → Harvest, Spoilage, Order entries visible
"""

import pytest
from tests.conftest import (full_login, set_farmer_profile_complete,
                             add_product, make_user)
from tests.test_05_orders import _place_order


# ─────────────────────────────────────────────────────────────────────────────
# TC-27  Admin suspends user → login blocked
# ─────────────────────────────────────────────────────────────────────────────
class TestTC27_SuspendUser:
    """Req 15.1, 15.4"""

    def test_admin_can_view_user_list(self, client, app, admin_user, buyer_user):
        full_login(client, app, 'admin@agridirect.com', 'AdminPass1!')
        resp = client.get('/admin/users', follow_redirects=True)
        assert resp.status_code == 200
        data = resp.data.decode()
        assert 'teja@buyer.com' in data, \
            "Admin user list must show all users"

    def test_admin_can_suspend_user(self, client, app, admin_user, buyer_user):
        full_login(client, app, 'admin@agridirect.com', 'AdminPass1!')
        resp = client.post(f'/admin/users/{buyer_user.user_id}/suspend',
                           follow_redirects=True)
        assert resp.status_code == 200

        with app.app_context():
            from models import db, User
            u = db.session.get(User, buyer_user.user_id)
            assert u.is_suspended is True, \
                "User must be marked is_suspended=True after admin suspends"

    def test_suspended_user_cannot_login(self, client, app, admin_user, buyer_user):
        # First admin suspends the buyer
        full_login(client, app, 'admin@agridirect.com', 'AdminPass1!')
        client.post(f'/admin/users/{buyer_user.user_id}/suspend',
                    follow_redirects=True)
        # Log out admin
        client.get('/auth/logout')

        # Buyer tries to login
        resp = client.post('/auth/login', data={
            'email': 'teja@buyer.com', 'password': 'BuyerPass1!',
        }, follow_redirects=True)
        data = resp.data.decode().lower()
        assert any(p in data for p in ['suspend', 'banned', 'blocked', 'contact']), \
            "Suspended user must see error message when trying to login"

    def test_admin_can_activate_suspended_user(self, client, app,
                                                admin_user, buyer_user):
        # Suspend
        with app.app_context():
            from models import db, User
            u = db.session.get(User, buyer_user.user_id)
            u.is_suspended = True
            db.session.commit()

        full_login(client, app, 'admin@agridirect.com', 'AdminPass1!')
        client.post(f'/admin/users/{buyer_user.user_id}/activate',
                    follow_redirects=True)

        with app.app_context():
            from models import db, User
            u = db.session.get(User, buyer_user.user_id)
            assert u.is_suspended is False, \
                "User must be re-enabled after admin activates"

    def test_admin_cannot_suspend_another_admin(self, client, app, admin_user):
        with app.app_context():
            second_admin = make_user('admin2@agridirect.com', 'Admin2Pass1!',
                                     'Second Admin', '+10000000002', 'Admin')
            second_admin_id = second_admin.user_id

        full_login(client, app, 'admin@agridirect.com', 'AdminPass1!')
        resp = client.post(f'/admin/users/{second_admin_id}/suspend',
                           follow_redirects=True)
        assert resp.status_code in (200, 302, 403)

        with app.app_context():
            from models import db, User
            u = db.session.get(User, second_admin_id)
            assert u.is_suspended is False, \
                "Admin must not be able to suspend another admin"

    def test_admin_can_soft_delete_user(self, client, app, admin_user, buyer_user):
        full_login(client, app, 'admin@agridirect.com', 'AdminPass1!')
        client.post(f'/admin/users/{buyer_user.user_id}/delete',
                    follow_redirects=True)

        with app.app_context():
            from models import db, User
            u = User.query.filter_by(user_id=buyer_user.user_id).first()
            assert u.is_deleted is True, \
                "Admin-deleted user must have is_deleted=True (soft delete)"


# ─────────────────────────────────────────────────────────────────────────────
# TC-28  Admin overrides order status to Cancelled
# ─────────────────────────────────────────────────────────────────────────────
class TestTC28_AdminOrderOverride:
    """Req 15.3"""

    def test_admin_can_view_all_orders(self, client, app,
                                        admin_user, farmer_user, farmer2_user,
                                        buyer_user):
        _place_order(client, app, 'teja@buyer.com', 'BuyerPass1!',
                     farmer_user, farmer2_user)
        client.get('/auth/logout')

        full_login(client, app, 'admin@agridirect.com', 'AdminPass1!')
        resp = client.get('/admin/orders', follow_redirects=True)
        assert resp.status_code == 200, "Admin must access all orders"

    def test_admin_overrides_vendor_order_status(self, client, app,
                                                   admin_user, farmer_user,
                                                   farmer2_user, buyer_user):
        master_id, _, pid1, pid2 = _place_order(
            client, app, 'teja@buyer.com', 'BuyerPass1!',
            farmer_user, farmer2_user
        )
        client.get('/auth/logout')

        with app.app_context():
            from models import VendorOrder
            vo = VendorOrder.query.filter_by(master_order_id=master_id).first()
            vo_id = vo.vendor_order_id

        full_login(client, app, 'admin@agridirect.com', 'AdminPass1!')
        resp = client.post(f'/admin/orders/{vo_id}/override',
                           data={'status_name': 'Cancelled'},
                           follow_redirects=True)
        assert resp.status_code == 200

        with app.app_context():
            from models import db, VendorOrder, OrderStatus
            vo        = db.session.get(VendorOrder, vo_id)
            cancelled = OrderStatus.query.filter_by(name='Cancelled').first()
            assert vo.current_status_id == cancelled.status_id, \
                "Admin override must change VendorOrder status to Cancelled"

    def test_admin_can_override_to_any_status(self, client, app,
                                               admin_user, farmer_user,
                                               farmer2_user, buyer_user):
        master_id, _, pid1, pid2 = _place_order(
            client, app, 'teja@buyer.com', 'BuyerPass1!',
            farmer_user, farmer2_user
        )
        client.get('/auth/logout')

        with app.app_context():
            from models import VendorOrder
            vo    = VendorOrder.query.filter_by(master_order_id=master_id).first()
            vo_id = vo.vendor_order_id

        full_login(client, app, 'admin@agridirect.com', 'AdminPass1!')

        for status_name in ['Accepted', 'Shipped', 'Delivered']:
            client.post(f'/admin/orders/{vo_id}/override',
                        data={'status_name': status_name})
            with app.app_context():
                from models import db, VendorOrder, OrderStatus
                db.session.expire_all()
                vo  = db.session.get(VendorOrder, vo_id)
                st  = OrderStatus.query.filter_by(name=status_name).first()
                assert vo.current_status_id == st.status_id, \
                    f"Admin must be able to override to {status_name}"

    def test_pending_order_not_accepted_automatically(self, client, app,
                                                        admin_user, farmer_user,
                                                        farmer2_user, buyer_user):
        """
        Order stuck in Pending must remain Pending without explicit action.
        Only admin or farmer can change it.
        """
        master_id, _, pid1, pid2 = _place_order(
            client, app, 'teja@buyer.com', 'BuyerPass1!',
            farmer_user, farmer2_user
        )
        with app.app_context():
            from models import VendorOrder, OrderStatus
            pending = OrderStatus.query.filter_by(name='Pending').first()
            vo_list = VendorOrder.query.filter_by(master_order_id=master_id).all()
            for vo in vo_list:
                assert vo.current_status_id == pending.status_id, \
                    "Order must remain Pending without explicit action"


# ─────────────────────────────────────────────────────────────────────────────
# TC-29  Admin Transaction Logs — Harvest, Spoilage, Order visible
# ─────────────────────────────────────────────────────────────────────────────
class TestTC29_TransactionLogs:
    """Req 15.6, 9.4"""

    def _seed_all_log_types(self, app, farmer_user):
        """Create inventory log entries for HARVEST, SPOILAGE, and ORDER."""
        set_farmer_profile_complete(app, farmer_user.user_id)
        pid = add_product(app, farmer_user.user_id, name='LogProduct',
                          price=3.00, stock=100)
        with app.app_context():
            from models import db, InventoryLog
            # HARVEST already added by add_product via initial stock log
            # Add SPOILAGE and ORDER logs manually
            db.session.add(InventoryLog(
                product_id    = pid,
                change_amount = -5.0,
                reason        = 'SPOILAGE',
            ))
            db.session.add(InventoryLog(
                product_id    = pid,
                change_amount = -10.0,
                reason        = 'ORDER',
                reference_id  = 'test-order-ref-12345',
            ))
            db.session.commit()
        return pid

    def test_admin_can_access_transaction_logs(self, client, app,
                                                admin_user, farmer_user):
        self._seed_all_log_types(app, farmer_user)
        full_login(client, app, 'admin@agridirect.com', 'AdminPass1!')
        resp = client.get('/admin/transaction-logs', follow_redirects=True)
        assert resp.status_code == 200, \
            "Admin must access transaction logs page"

    def test_harvest_log_visible_in_admin(self, client, app,
                                           admin_user, farmer_user):
        self._seed_all_log_types(app, farmer_user)
        full_login(client, app, 'admin@agridirect.com', 'AdminPass1!')
        resp = client.get('/admin/transaction-logs', follow_redirects=True)
        data = resp.data.decode().upper()
        assert 'HARVEST' in data, \
            "HARVEST log entries must be visible in admin transaction logs"

    def test_spoilage_log_visible_in_admin(self, client, app,
                                            admin_user, farmer_user):
        self._seed_all_log_types(app, farmer_user)
        full_login(client, app, 'admin@agridirect.com', 'AdminPass1!')
        resp = client.get('/admin/transaction-logs', follow_redirects=True)
        data = resp.data.decode().upper()
        assert 'SPOILAGE' in data, \
            "SPOILAGE log entries must be visible in admin transaction logs"

    def test_order_log_visible_in_admin(self, client, app,
                                         admin_user, farmer_user):
        self._seed_all_log_types(app, farmer_user)
        full_login(client, app, 'admin@agridirect.com', 'AdminPass1!')
        resp = client.get('/admin/transaction-logs', follow_redirects=True)
        data = resp.data.decode().upper()
        assert 'ORDER' in data, \
            "ORDER log entries must be visible in admin transaction logs"

    def test_all_three_log_types_present_simultaneously(self, client, app,
                                                          admin_user, farmer_user):
        self._seed_all_log_types(app, farmer_user)
        full_login(client, app, 'admin@agridirect.com', 'AdminPass1!')
        resp = client.get('/admin/transaction-logs', follow_redirects=True)
        data = resp.data.decode().upper()
        missing = [r for r in ['HARVEST', 'SPOILAGE', 'ORDER']
                   if r not in data]
        assert not missing, \
            f"Admin logs page is missing log types: {missing}"

    def test_filter_by_reason_harvest_only(self, client, app,
                                            admin_user, farmer_user):
        self._seed_all_log_types(app, farmer_user)
        full_login(client, app, 'admin@agridirect.com', 'AdminPass1!')
        resp = client.get('/admin/transaction-logs?reason=HARVEST',
                          follow_redirects=True)
        data = resp.data.decode().upper()
        assert 'HARVEST' in data, \
            "Filter by HARVEST must show HARVEST entries"

    def test_filter_by_reason_spoilage_only(self, client, app,
                                             admin_user, farmer_user):
        self._seed_all_log_types(app, farmer_user)
        full_login(client, app, 'admin@agridirect.com', 'AdminPass1!')
        resp = client.get('/admin/transaction-logs?reason=SPOILAGE',
                          follow_redirects=True)
        data = resp.data.decode().upper()
        assert 'SPOILAGE' in data, \
            "Filter by SPOILAGE must show SPOILAGE entries"

    def test_buyer_cannot_access_transaction_logs(self, client, app,
                                                   admin_user, buyer_user):
        full_login(client, app, 'teja@buyer.com', 'BuyerPass1!')
        resp = client.get('/admin/transaction-logs', follow_redirects=False)
        assert resp.status_code in (302, 403), \
            "Buyer must not access admin transaction logs"

    def test_fraud_alerts_page_accessible_to_admin(self, client, app, admin_user):
        full_login(client, app, 'admin@agridirect.com', 'AdminPass1!')
        resp = client.get('/admin/fraud-alerts', follow_redirects=True)
        assert resp.status_code == 200, \
            "Admin must access fraud alerts page (Req 15.5)"
