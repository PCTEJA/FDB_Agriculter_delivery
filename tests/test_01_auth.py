"""
tests/test_01_auth.py
======================
Test Cases 01–07: User Registration & Authentication

TC-01  Register buyer → account marked Inactive pending verification
TC-02  Register farmer → blocked from listing products until profile complete
TC-03  Duplicate email → registration fails
TC-04  Login before email verification → denied
TC-05  /register/admin endpoint → 403 Forbidden
TC-06  Valid email+password → OTP issued → MFA verified → login success
TC-07  3 failed password attempts → account locked on 4th
"""
import pytest
from tests.conftest import make_user, full_login, set_farmer_profile_complete


# ─────────────────────────────────────────────────────────────────────────────
class TestTC01_BuyerRegistration:
    """Req 1.1.i, 1.2"""

    def test_registration_creates_inactive_account(self, client, app):
        resp = client.post('/auth/register/buyer', data={
            'full_name':'Test Buyer','email':'newbuyer@test.com',
            'phone_number':'+11234567890','password':'SecurePass1!',
        }, follow_redirects=False)
        assert resp.status_code in (302, 200)
        with app.app_context():
            from models import User
            u = User.query.filter_by(email='newbuyer@test.com').first()
            assert u is not None
            assert u.is_active         is False, "Account must be INACTIVE pending verification"
            assert u.is_email_verified is False, "Account must be UNVERIFIED"

    def test_registered_user_has_buyer_role(self, client, app):
        client.post('/auth/register/buyer', data={
            'full_name':'Role Check','email':'rolecheck@test.com',
            'phone_number':'+19999999991','password':'SecurePass1!',
        }, follow_redirects=True)
        with app.app_context():
            from models import User
            u = User.query.filter_by(email='rolecheck@test.com').first()
            assert u is not None
            assert u.has_role('Buyer')

    def test_password_is_hashed_not_plaintext(self, client, app):
        client.post('/auth/register/buyer', data={
            'full_name':'Hash Test','email':'hashtest@test.com',
            'phone_number':'+19999999992','password':'PlainPassword1!',
        }, follow_redirects=True)
        with app.app_context():
            from models import User
            u = User.query.filter_by(email='hashtest@test.com').first()
            assert u is not None
            assert u.password_hash != 'PlainPassword1!'
            assert u.check_password('PlainPassword1!')


# ─────────────────────────────────────────────────────────────────────────────
class TestTC02_FarmerProductBlocked:
    """Req 1.1.ii, 1.4"""

    def test_farmer_registered_successfully(self, client, app):
        resp = client.post('/auth/register/farmer', data={
            'full_name':'Farmer Pooja','email':'pooja@newtest.com',
            'phone_number':'+19100000001','password':'FarmPass1!',
        }, follow_redirects=False)
        assert resp.status_code in (302, 200)
        with app.app_context():
            from models import User
            u = User.query.filter_by(email='pooja@newtest.com').first()
            assert u is not None
            assert u.has_role('Farmer')

    def test_farmer_has_incomplete_profile_on_register(self, client, app):
        client.post('/auth/register/farmer', data={
            'full_name':'Farmer Incomplete','email':'incomplete@farm.com',
            'phone_number':'+19100000002','password':'FarmPass1!',
        }, follow_redirects=True)
        with app.app_context():
            from models import User, FarmerProfile
            u  = User.query.filter_by(email='incomplete@farm.com').first()
            fp = FarmerProfile.query.filter_by(user_id=u.user_id).first()
            assert fp is not None
            assert fp.is_profile_complete is False

    def test_incomplete_farmer_cannot_access_product_new(self, client, app, farmer_user):
        full_login(client, app, 'pooja@farm.com', 'FarmerPass1!')
        resp = client.get('/farmer/products/new', follow_redirects=False)
        assert resp.status_code in (302, 403)


# ─────────────────────────────────────────────────────────────────────────────
class TestTC03_DuplicateEmail:
    """Req 1.2"""

    def test_duplicate_email_registration_fails(self, client, app, buyer_user):
        resp = client.post('/auth/register/buyer', data={
            'full_name':'Duplicate User','email':'teja@buyer.com',
            'phone_number':'+18888888881','password':'SecurePass1!',
        }, follow_redirects=True)
        assert resp.status_code == 200
        data = resp.data.decode().lower()
        assert any(p in data for p in ['email already','already in use','already exists'])

    def test_duplicate_phone_registration_fails(self, client, app, buyer_user):
        resp = client.post('/auth/register/buyer', data={
            'full_name':'Phone Duplicate','email':'different@email.com',
            'phone_number':'+19402394143','password':'SecurePass1!',
        }, follow_redirects=True)
        assert resp.status_code == 200
        data = resp.data.decode().lower()
        assert any(p in data for p in ['phone','number already','already registered'])

    def test_duplicate_check_does_not_create_second_user(self, client, app, buyer_user):
        with app.app_context():
            from models import User
            count_before = User.query.filter_by(email='teja@buyer.com').count()
        client.post('/auth/register/buyer', data={
            'full_name':'Dup','email':'teja@buyer.com',
            'phone_number':'+17777777771','password':'SecurePass1!',
        }, follow_redirects=True)
        with app.app_context():
            from models import User
            assert User.query.filter_by(email='teja@buyer.com').count() == count_before


# ─────────────────────────────────────────────────────────────────────────────
class TestTC04_UnverifiedLoginDenied:
    """Req 1.3"""

    def test_unverified_user_cannot_login(self, client, app, unverified_user):
        resp = client.post('/auth/login', data={
            'email':'unverified@test.com','password':'Pass1234!',
        }, follow_redirects=True)
        data = resp.data.decode().lower()
        assert any(p in data for p in ['verify','verification','not verified'])

    def test_verify_email_activates_account(self, client, app):
        client.post('/auth/register/buyer', data={
            'full_name':'Verify Me','email':'verifyme@test.com',
            'phone_number':'+16666666661','password':'VerifyPass1!',
        }, follow_redirects=True)
        with app.app_context():
            from models import AuthToken
            t = AuthToken.query.filter_by(token_type='EMAIL_VERIFY',used=False).first()
            token_val = t.token_value
        resp = client.get(f'/auth/verify-email/{token_val}', follow_redirects=False)
        assert resp.status_code in (302, 200)
        with app.app_context():
            from models import User
            u = User.query.filter_by(email='verifyme@test.com').first()
            assert u.is_email_verified is True
            assert u.is_active         is True

    def test_expired_verify_token_fails(self, client, app):
        with app.app_context():
            u = make_user('expiredtoken@test.com','Pass1234!',
                          'Expired Token','+15555555551','Buyer',
                          verified=False,active=False)
            from models import db, AuthToken
            from utils import utcnow
            from datetime import timedelta
            token = AuthToken(
                user_id    = u.user_id,
                token_type = 'EMAIL_VERIFY',
                token_value= 'expired-token-value-12345678901234',
                expires_at = utcnow() - timedelta(hours=1),
            )
            db.session.add(token)
            db.session.commit()
        resp = client.get('/auth/verify-email/expired-token-value-12345678901234',
                          follow_redirects=True)
        data = resp.data.decode().lower()
        assert any(p in data for p in ['invalid','expired','link'])


# ─────────────────────────────────────────────────────────────────────────────
class TestTC05_AdminEndpointBlocked:
    """Req 1.5"""

    def test_get_register_admin_returns_403(self, client):
        assert client.get('/auth/register/admin').status_code == 403

    def test_post_register_admin_returns_403(self, client):
        assert client.post('/auth/register/admin', data={
            'full_name':'Evil','email':'evil@hack.com',
            'phone_number':'+10000099999','password':'HackPass1!',
        }).status_code == 403

    def test_admin_not_created_via_endpoint(self, client, app):
        client.post('/auth/register/admin', data={
            'full_name':'Evil','email':'evil2@hack.com',
            'phone_number':'+10000099998','password':'HackPass1!',
        })
        with app.app_context():
            from models import User
            assert User.query.filter_by(email='evil2@hack.com').first() is None


# ─────────────────────────────────────────────────────────────────────────────
class TestTC06_MFALoginFlow:
    """Req 2.1, 2.2"""

    def test_step1_valid_credentials_trigger_otp(self, client, app, buyer_user):
        resp = client.post('/auth/login',
                           data={'email':'teja@buyer.com','password':'BuyerPass1!'},
                           follow_redirects=False)
        assert resp.status_code == 302
        assert 'verify-mfa' in resp.headers.get('Location','')

    def test_step1_generates_otp_in_db(self, client, app, buyer_user):
        client.post('/auth/login',
                    data={'email':'teja@buyer.com','password':'BuyerPass1!'},
                    follow_redirects=False)
        with app.app_context():
            from models import AuthToken
            otp = AuthToken.query.filter_by(token_type='MFA_OTP',used=False).first()
            assert otp is not None
            assert len(otp.token_value) == 6
            assert otp.token_value.isdigit()

    def test_step2_valid_otp_completes_login(self, client, app, buyer_user):
        resp = full_login(client, app, 'teja@buyer.com', 'BuyerPass1!')
        assert resp.status_code == 302
        location = resp.headers.get('Location','')
        assert any(p in location for p in ['buyer','dashboard','/'])

    def test_step2_wrong_otp_denied(self, client, app, buyer_user):
        client.post('/auth/login',
                    data={'email':'teja@buyer.com','password':'BuyerPass1!'},
                    follow_redirects=False)
        resp = client.post('/auth/verify-mfa',data={'otp':'000000'},
                           follow_redirects=True)
        data = resp.data.decode().lower()
        assert any(p in data for p in ['incorrect','wrong','invalid','code'])

    def test_otp_marked_used_after_successful_login(self, client, app, buyer_user):
        full_login(client, app, 'teja@buyer.com', 'BuyerPass1!')
        with app.app_context():
            from models import AuthToken
            assert AuthToken.query.filter_by(token_type='MFA_OTP',used=True).count() >= 1

    def test_farmer_redirected_to_farmer_dashboard(self, client, app, farmer_user):
        # farmer_user.user_id is now a plain string (UserRecord) — no DetachedInstanceError
        set_farmer_profile_complete(app, farmer_user.user_id)
        resp = full_login(client, app, 'pooja@farm.com', 'FarmerPass1!')
        assert resp.status_code == 302
        location = resp.headers.get('Location','')
        assert 'farmer' in location, \
            f"Farmer must redirect to farmer dashboard, got: {location}"


# ─────────────────────────────────────────────────────────────────────────────
class TestTC07_LoginLockout:
    """Req 2.3"""

    def _fail(self, client, email):
        return client.post('/auth/login',
                           data={'email':email,'password':'WRONG_XYZ'},
                           follow_redirects=True)

    def test_three_failures_lock_account(self, client, app, buyer_user):
        for _ in range(3):
            self._fail(client, 'teja@buyer.com')
        with app.app_context():
            from models import User
            u = User.query.filter_by(email='teja@buyer.com').first()
            assert u.login_attempts >= 3
            assert u.locked_until is not None

    def test_fourth_attempt_denied_even_with_correct_password(self, client, app, buyer_user):
        for _ in range(3):
            self._fail(client, 'teja@buyer.com')
        resp = client.post('/auth/login',
                           data={'email':'teja@buyer.com','password':'BuyerPass1!'},
                           follow_redirects=True)
        data = resp.data.decode().lower()
        assert any(p in data for p in ['locked','too many','temporarily'])

    def test_login_attempts_counter_increments(self, client, app, buyer_user):
        self._fail(client, 'teja@buyer.com')
        with app.app_context():
            from models import User
            u = User.query.filter_by(email='teja@buyer.com').first()
            assert u.login_attempts == 1

    def test_successful_login_resets_counter(self, client, app, buyer_user):
        self._fail(client, 'teja@buyer.com')
        full_login(client, app, 'teja@buyer.com', 'BuyerPass1!')
        with app.app_context():
            from models import User
            u = User.query.filter_by(email='teja@buyer.com').first()
            assert u.login_attempts == 0
