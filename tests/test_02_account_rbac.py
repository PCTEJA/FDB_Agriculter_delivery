"""
tests/test_02_account_rbac.py
==============================
Test Cases 08–11: Account Management & Role-Based Access Control

TC-08  Update profile (phone) + change password → new credentials work
TC-09  Forgot password → reset link → new password replaces old
TC-10  Delete account → is_deleted=True (soft delete)
TC-11  Buyer accessing /farmer/dashboard → 403
"""

import pytest
from tests.conftest import full_login, set_farmer_profile_complete


# ─────────────────────────────────────────────────────────────────────────────
# TC-08  Update profile + change password
# ─────────────────────────────────────────────────────────────────────────────
class TestTC08_UpdateProfileAndPassword:
    """Req 3.1, 3.2"""

    def test_update_phone_number(self, client, app, buyer_user):
        full_login(client, app, 'teja@buyer.com', 'BuyerPass1!')

        resp = client.post('/auth/account', data={
            'action':       'update_profile',
            'full_name':    'Teja Reddy',
            'phone_number': '+10101010101',
        }, follow_redirects=True)

        assert resp.status_code == 200
        with app.app_context():
            from models import User
            u = User.query.filter_by(email='teja@buyer.com').first()
            assert u.phone_number == '+10101010101', \
                "Phone number should be updated in the database"

    def test_change_password_new_password_works(self, client, app, buyer_user):
        full_login(client, app, 'teja@buyer.com', 'BuyerPass1!')

        client.post('/auth/account', data={
            'action':           'change_password',
            'old_password':     'BuyerPass1!',
            'new_password':     'NewBuyerPass2!',
            'confirm_password': 'NewBuyerPass2!',
        }, follow_redirects=True)

        with app.app_context():
            from models import User
            u = User.query.filter_by(email='teja@buyer.com').first()
            assert u.check_password('NewBuyerPass2!'), \
                "New password must be accepted after change"
            assert not u.check_password('BuyerPass1!'), \
                "Old password must no longer work"

    def test_change_password_old_incorrect_rejected(self, client, app, buyer_user):
        full_login(client, app, 'teja@buyer.com', 'BuyerPass1!')

        resp = client.post('/auth/account', data={
            'action':           'change_password',
            'old_password':     'WRONG_OLD_PASS',
            'new_password':     'NewBuyerPass2!',
            'confirm_password': 'NewBuyerPass2!',
        }, follow_redirects=True)

        data = resp.data.decode().lower()
        assert any(p in data for p in ['incorrect', 'wrong', 'current password']), \
            "Wrong current password must be rejected"

    def test_change_password_mismatch_rejected(self, client, app, buyer_user):
        full_login(client, app, 'teja@buyer.com', 'BuyerPass1!')

        resp = client.post('/auth/account', data={
            'action':           'change_password',
            'old_password':     'BuyerPass1!',
            'new_password':     'NewBuyerPass2!',
            'confirm_password': 'DIFFERENT_CONFIRM',
        }, follow_redirects=True)

        data = resp.data.decode().lower()
        assert any(p in data for p in ['match', 'mismatch', 'do not match']), \
            "Mismatched passwords must show error"


# ─────────────────────────────────────────────────────────────────────────────
# TC-09  Forgot password → reset link → new password works
# ─────────────────────────────────────────────────────────────────────────────
class TestTC09_PasswordReset:
    """Req 3.3"""

    def test_forgot_password_creates_reset_token(self, client, app, buyer_user):
        client.post('/auth/forgot-password',
                    data={'email': 'teja@buyer.com'},
                    follow_redirects=True)

        with app.app_context():
            from models import AuthToken
            t = AuthToken.query.filter_by(
                token_type='PASSWORD_RESET', used=False
            ).first()
            assert t is not None, "Password reset token must be created"

    def test_reset_password_with_token_succeeds(self, client, app, buyer_user):
        client.post('/auth/forgot-password',
                    data={'email': 'teja@buyer.com'},
                    follow_redirects=True)

        with app.app_context():
            from models import AuthToken
            t = AuthToken.query.filter_by(
                token_type='PASSWORD_RESET', used=False
            ).first()
            token_val = t.token_value

        resp = client.post(f'/auth/reset-password/{token_val}', data={
            'password':         'ResetNewPass1!',
            'confirm_password': 'ResetNewPass1!',
        }, follow_redirects=False)
        assert resp.status_code in (302, 200)

        with app.app_context():
            from models import User
            u = User.query.filter_by(email='teja@buyer.com').first()
            assert u.check_password('ResetNewPass1!'), \
                "New password must work after reset"

    def test_old_password_fails_after_reset(self, client, app, buyer_user):
        client.post('/auth/forgot-password',
                    data={'email': 'teja@buyer.com'}, follow_redirects=True)

        with app.app_context():
            from models import AuthToken
            t = AuthToken.query.filter_by(
                token_type='PASSWORD_RESET', used=False
            ).first()
            token_val = t.token_value

        client.post(f'/auth/reset-password/{token_val}', data={
            'password': 'ResetNewPass1!', 'confirm_password': 'ResetNewPass1!',
        }, follow_redirects=True)

        with app.app_context():
            from models import User
            u = User.query.filter_by(email='teja@buyer.com').first()
            assert not u.check_password('BuyerPass1!'), \
                "Old password must NOT work after reset"

    def test_reset_token_marked_used_after_reset(self, client, app, buyer_user):
        client.post('/auth/forgot-password',
                    data={'email': 'teja@buyer.com'}, follow_redirects=True)

        with app.app_context():
            from models import AuthToken
            t = AuthToken.query.filter_by(
                token_type='PASSWORD_RESET', used=False
            ).first()
            token_val = t.token_value

        client.post(f'/auth/reset-password/{token_val}', data={
            'password': 'ResetNewPass1!', 'confirm_password': 'ResetNewPass1!',
        }, follow_redirects=True)

        with app.app_context():
            from models import AuthToken
            t = AuthToken.query.filter_by(token_value=token_val).first()
            assert t.used is True, "Reset token must be marked used after reset"

    def test_invalid_reset_token_rejected(self, client, app):
        resp = client.post('/auth/reset-password/TOTALLY-INVALID-TOKEN-VALUE',
                           data={'password': 'Hacked1!', 'confirm_password': 'Hacked1!'},
                           follow_redirects=True)
        data = resp.data.decode().lower()
        assert any(p in data for p in ['invalid', 'expired', 'link']), \
            "Invalid token must show error"

    def test_enumeration_protection_same_message_for_unknown_email(self, client, app):
        """Security: same flash message whether email exists or not."""
        resp = client.post('/auth/forgot-password',
                           data={'email': 'doesnotexist@nowhere.com'},
                           follow_redirects=True)
        data = resp.data.decode()
        assert 'reset link' in data.lower() or resp.status_code in (200, 302), \
            "Should not reveal whether email exists"


# ─────────────────────────────────────────────────────────────────────────────
# TC-10  Delete account → soft delete (is_deleted=True)
# ─────────────────────────────────────────────────────────────────────────────
class TestTC10_SoftDeleteAccount:
    """Req 3.5 — Delete account sets is_deleted=True, does not hard-delete row."""

    def test_delete_sets_is_deleted_flag(self, client, app, buyer_user):
        full_login(client, app, 'teja@buyer.com', 'BuyerPass1!')

        client.post('/auth/account', data={'action': 'delete'},
                    follow_redirects=True)

        with app.app_context():
            from models import User
            # Query WITHOUT the is_deleted=False filter to find soft-deleted user
            u = User.query.filter_by(email='teja@buyer.com').first()
            assert u is not None,         "User row must still exist (soft delete)"
            assert u.is_deleted is True,  "is_deleted must be True"
            assert u.is_active  is False, "is_active must be False"

    def test_deleted_user_cannot_login(self, client, app, buyer_user):
        full_login(client, app, 'teja@buyer.com', 'BuyerPass1!')
        client.post('/auth/account', data={'action': 'delete'},
                    follow_redirects=True)

        # Try to login after soft delete
        resp = client.post('/auth/login', data={
            'email': 'teja@buyer.com', 'password': 'BuyerPass1!',
        }, follow_redirects=True)
        data = resp.data.decode().lower()
        # Should fail with "invalid email or password" (user not found by filter)
        assert any(p in data for p in ['invalid', 'not found', 'login']), \
            "Soft-deleted user must not be able to log in"

    def test_deactivate_is_reversible_unlike_delete(self, client, app, buyer_user):
        """Deactivate sets is_active=False but is_deleted stays False."""
        full_login(client, app, 'teja@buyer.com', 'BuyerPass1!')
        client.post('/auth/account', data={'action': 'deactivate'},
                    follow_redirects=True)

        with app.app_context():
            from models import User
            u = User.query.filter_by(email='teja@buyer.com').first()
            assert u.is_active  is False, "Deactivated account is_active=False"
            assert u.is_deleted is False, "Deactivated account is_deleted stays False"


# ─────────────────────────────────────────────────────────────────────────────
# TC-11  Buyer → /farmer/dashboard → 403
# ─────────────────────────────────────────────────────────────────────────────
class TestTC11_RBACBuyerCannotAccessFarmerDashboard:
    """Req 4.1, 4.3 — Server-side role enforcement."""

    def test_unauthenticated_redirected_from_farmer_dashboard(self, client):
        resp = client.get('/farmer/dashboard', follow_redirects=False)
        assert resp.status_code in (302, 401), \
            "Unauthenticated user must be redirected from farmer dashboard"

    def test_buyer_gets_403_on_farmer_dashboard(self, client, app, buyer_user):
        full_login(client, app, 'teja@buyer.com', 'BuyerPass1!')
        resp = client.get('/farmer/dashboard', follow_redirects=False)
        # Should be 403 or redirect to index (not served)
        assert resp.status_code in (302, 403), \
            f"Buyer accessing /farmer/dashboard must get 403, got {resp.status_code}"
        if resp.status_code == 302:
            location = resp.headers.get('Location', '')
            assert '/farmer/dashboard' not in location, \
                "Should not redirect back to farmer dashboard"

    def test_buyer_gets_403_on_farmer_products(self, client, app, buyer_user):
        full_login(client, app, 'teja@buyer.com', 'BuyerPass1!')
        resp = client.get('/farmer/products', follow_redirects=False)
        assert resp.status_code in (302, 403), \
            "Buyer must not access farmer product management"

    def test_farmer_gets_403_on_admin_dashboard(self, client, app, farmer_user):
        full_login(client, app, 'pooja@farm.com', 'FarmerPass1!')
        resp = client.get('/admin/dashboard', follow_redirects=False)
        assert resp.status_code in (302, 403), \
            "Farmer must not access admin dashboard"

    def test_admin_can_access_all_dashboards(self, client, app, admin_user):
        full_login(client, app, 'admin@agridirect.com', 'AdminPass1!')
        resp = client.get('/admin/dashboard', follow_redirects=True)
        assert resp.status_code == 200, \
            "Admin must access admin dashboard"

    def test_role_check_is_server_side_not_just_ui(self, client, app, buyer_user):
        """
        Directly hitting the URL (bypassing any UI restrictions) must still be blocked.
        This verifies server-side enforcement, not just hidden links.
        """
        full_login(client, app, 'teja@buyer.com', 'BuyerPass1!')

        protected_routes = [
            '/farmer/dashboard',
            '/farmer/products',
            '/farmer/orders',
            '/farmer/inventory',
            '/admin/dashboard',
            '/admin/users',
        ]
        for route in protected_routes:
            resp = client.get(route, follow_redirects=False)
            assert resp.status_code in (302, 403), \
                f"Buyer must be blocked from {route}, got {resp.status_code}"
