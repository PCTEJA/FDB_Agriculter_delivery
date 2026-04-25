"""routes/auth.py — Hardened Auth v2 (JWT + OTP + rate limiting)"""
import hmac, logging, secrets
from datetime import datetime, timedelta
from flask import (Blueprint, render_template, redirect, url_for,
                   flash, request, session, jsonify, make_response, current_app)
from flask_login import login_user, logout_user, current_user
from models import db, User, Role, FarmerProfile, AuthToken
from config import Config
from utils import utcnow
from services.jwt_service import (
    create_access_token, create_refresh_token, rotate_refresh_token,
    revoke_user_refresh_tokens, set_auth_cookies, clear_auth_cookies,
    get_refresh_token_from_request,
)
from services.email_service import (
    send_otp_email, send_email_verification,
    send_password_reset, send_account_locked_notice,
)
from services.rate_limiter import rate_limit, reset_limit, RateLimitExceeded, Limits, client_ip

auth_bp = Blueprint('auth', __name__)
log = logging.getLogger(__name__)

def _otp(): return ''.join([str(secrets.randbelow(10)) for _ in range(6)])
def _tok(n=32): return secrets.token_hex(n)
def _eq(a, b): return hmac.compare_digest(a.strip(), b.strip())
def _audit(ev, uid=None, detail=''):
    log.info(f'[AUTH] {ev} user={uid[:8] if uid else "-"} ip={client_ip()} {detail}')
def _get_role(name):
    r = Role.query.filter_by(name=name).first()
    if not r: r = Role(name=name); db.session.add(r); db.session.commit()
    return r
def _dash(user):
    r = user.primary_role()
    return url_for('admin.dashboard') if r=='Admin' else url_for('farmer.dashboard') if r=='Farmer' else url_for('buyer.dashboard')

@auth_bp.route('/register')
def register():
    return render_template('auth/register.html') if not current_user.is_authenticated else redirect(url_for('main.index'))

@auth_bp.route('/register/buyer', methods=['GET','POST'])
def register_buyer():
    return _do_reg(request.form, 'Buyer') if request.method=='POST' else render_template('auth/register_role.html', role='Buyer')

@auth_bp.route('/register/farmer', methods=['GET','POST'])
def register_farmer():
    return _do_reg(request.form, 'Farmer') if request.method=='POST' else render_template('auth/register_role.html', role='Farmer')

@auth_bp.route('/register/admin', methods=['GET','POST'])
def register_admin():
    _audit('ADMIN_REG_BLOCKED'); return jsonify({'error':'Forbidden'}), 403

def _do_reg(form, role_name):
    try: rate_limit(f'register:{client_ip()}', Limits.REGISTER_MAX, Limits.REGISTER_WINDOW)
    except RateLimitExceeded as e: flash(str(e),'danger'); return render_template('auth/register_role.html', role=role_name), 429
    email=form.get('email','').strip().lower(); pw=form.get('password','')
    name=form.get('full_name','').strip(); phone=form.get('phone_number','').strip()
    errs=[]
    if not all([email,pw,name,phone]): errs.append('All fields are required.')
    if pw and len(pw)<8: errs.append('Password must be at least 8 characters.')
    if email and User.query.filter_by(email=email).first(): errs.append('Email already in use.')
    if phone and User.query.filter_by(phone_number=phone).first(): errs.append('Phone number already registered.')
    if errs:
        for e in errs: flash(e,'danger')
        return render_template('auth/register_role.html', role=role_name)
    u=User(email=email, full_name=name, phone_number=phone, is_email_verified=False, is_active=False)
    u.set_password(pw); u.roles.append(_get_role(role_name)); db.session.add(u)
    if role_name=='Farmer': db.session.add(FarmerProfile(user=u, is_profile_complete=False))
    tok=_tok(32)
    db.session.add(AuthToken(user=u, token_type='EMAIL_VERIFY', token_value=tok,
        ip_address=client_ip(), user_agent=request.headers.get('User-Agent','')[:255],
        expires_at=utcnow()+timedelta(hours=24)))
    db.session.commit()
    vurl=url_for('auth.verify_email', token_value=tok, _external=True)
    sent=send_email_verification(email, name, vurl)
    _audit('REGISTER', u.user_id, f'role={role_name} sent={sent}')
    flash(f'Account created! Check {email} for your verification link.', 'success')
    return redirect(url_for('auth.login'))

@auth_bp.route('/verify-email/<token_value>')
def verify_email(token_value):
    t=AuthToken.query.filter_by(token_type='EMAIL_VERIFY', token_value=token_value, used=False).first()
    if not t or not t.is_valid():
        flash('Invalid or expired verification link.','danger'); return redirect(url_for('auth.login'))
    t.used=True; t.user.is_email_verified=True; t.user.is_active=True; db.session.commit()
    _audit('VERIFY_OK', t.user_id); flash('Email verified ✅ You can now sign in.','success')
    return redirect(url_for('auth.login'))

@auth_bp.route('/login', methods=['GET','POST'])
def login():
    if current_user.is_authenticated: return redirect(url_for('main.index'))
    if request.method=='POST':
        email=request.form.get('email','').strip().lower(); pw=request.form.get('password','')
        try:
            rate_limit(f'login:{client_ip()}', Limits.LOGIN_MAX, Limits.LOGIN_WINDOW)
            rate_limit(f'login_em:{email}', Limits.LOGIN_MAX, Limits.LOGIN_WINDOW)
        except RateLimitExceeded as e:
            flash(str(e),'danger'); return render_template('auth/login.html'), 429
        u=User.query.filter_by(email=email, is_deleted=False).first()
        FAIL='Invalid email or password.'
        if not u: flash(FAIL,'danger'); return render_template('auth/login.html')
        if u.is_suspended: flash('Account suspended. Contact support.','danger'); return render_template('auth/login.html')
        if not u.is_email_verified: flash('Please verify your email first.','warning'); return render_template('auth/login.html')
        if u.is_account_locked:
            flash(f'Account locked until {u.locked_until.strftime("%H:%M UTC")}.','warning'); return render_template('auth/login.html')
        if not u.check_password(pw):
            u.login_attempts+=1
            if u.login_attempts>=Config.MAX_LOGIN_ATTEMPTS:
                u.locked_until=utcnow()+timedelta(minutes=Config.LOGIN_LOCKOUT_MINUTES); db.session.commit()
                send_account_locked_notice(u.email, u.full_name, u.locked_until.strftime('%H:%M UTC'))
                flash(f'Account locked for {Config.LOGIN_LOCKOUT_MINUTES} min.','danger'); _audit('LOCKOUT',u.user_id)
            else:
                flash(f'{FAIL} {Config.MAX_LOGIN_ATTEMPTS-u.login_attempts} attempt(s) left.','danger')
            db.session.commit(); return render_template('auth/login.html')
        # Good credentials — issue OTP
        u.login_attempts=0; u.locked_until=None
        AuthToken.query.filter_by(user_id=u.user_id, token_type='MFA_OTP', used=False).update({'used':True})
        otp_val=_otp()
        print(f"[OTP] For {u.email}: {otp_val}")  # Print OTP to console for development
        db.session.add(AuthToken(user=u, token_type='MFA_OTP', token_value=otp_val,
            ip_address=client_ip(), user_agent=request.headers.get('User-Agent','')[:255],
            expires_at=utcnow()+timedelta(minutes=10)))
        db.session.commit(); session['pre_mfa_user_id']=u.user_id
        send_otp_email(u.email, u.full_name, otp_val)
        reset_limit(f'login:{client_ip()}'); reset_limit(f'login_em:{email}')
        _audit('OTP_ISSUED', u.user_id); flash('A 6-digit code has been sent to your email.','info')
        return redirect(url_for('auth.verify_mfa'))
    return render_template('auth/login.html')

@auth_bp.route('/verify-mfa', methods=['GET','POST'])
def verify_mfa():
    uid=session.get('pre_mfa_user_id')
    if not uid: flash('Session expired.','warning'); return redirect(url_for('auth.login'))
    if request.method=='POST':
        try: rate_limit(f'otp:{uid}', 5, 600)
        except RateLimitExceeded as e: flash(str(e),'danger'); return render_template('auth/verify_mfa.html'), 429
        otp_in=request.form.get('otp','').strip()
        t=AuthToken.query.filter_by(user_id=uid, token_type='MFA_OTP', used=False).order_by(AuthToken.created_at.desc()).first()
        if not t or not t.is_valid():
            flash('Code expired. Please sign in again.','danger'); session.pop('pre_mfa_user_id',None)
            return redirect(url_for('auth.login'))
        if not _eq(t.token_value, otp_in):
            flash('Incorrect code. Try again.','danger'); _audit('OTP_WRONG', uid); return render_template('auth/verify_mfa.html')
        t.used=True; db.session.commit()
        u=db.session.get(User, uid)
        access=create_access_token(u.user_id, u.primary_role(), u.email)
        raw_ref, _=create_refresh_token(u.user_id, ip_address=client_ip(),
            user_agent=request.headers.get('User-Agent','')[:255])
        db.session.commit(); login_user(u, remember=False); session.pop('pre_mfa_user_id',None)
        _audit('LOGIN_OK', u.user_id, f'role={u.primary_role()}')
        flash(f'Welcome back, {u.full_name.split()[0]}! 👋','success')
        resp=make_response(redirect(_dash(u))); set_auth_cookies(resp, access, raw_ref); return resp
    return render_template('auth/verify_mfa.html')

@auth_bp.route('/resend-otp', methods=['POST'])
def resend_otp():
    uid=session.get('pre_mfa_user_id')
    if not uid: return redirect(url_for('auth.login'))
    try: rate_limit(f'otp_resend:{uid}', Limits.OTP_RESEND_MAX, Limits.OTP_RESEND_WINDOW)
    except RateLimitExceeded as e: flash(str(e),'warning'); return redirect(url_for('auth.verify_mfa'))
    u=db.session.get(User, uid)
    if not u: return redirect(url_for('auth.login'))
    AuthToken.query.filter_by(user_id=uid, token_type='MFA_OTP', used=False).update({'used':True})
    otp_val=_otp()
    print(f"[OTP] Resent for {u.email}: {otp_val}")  # Print OTP to console for development
    db.session.add(AuthToken(user=u, token_type='MFA_OTP', token_value=otp_val,
        ip_address=client_ip(), expires_at=utcnow()+timedelta(minutes=10)))
    db.session.commit(); send_otp_email(u.email, u.full_name, otp_val)
    _audit('OTP_RESENT', uid); flash('A new code has been sent.','info')
    return redirect(url_for('auth.verify_mfa'))

@auth_bp.route('/refresh', methods=['POST'])
def refresh():
    raw=get_refresh_token_from_request()
    if not raw: return jsonify({'error':'No refresh token.'}), 401
    try: rate_limit(f'refresh:{client_ip()}', Limits.REFRESH_MAX, Limits.REFRESH_WINDOW)
    except RateLimitExceeded as e: return jsonify({'error':str(e)}), 429
    new_raw, new_access, _=rotate_refresh_token(raw_token=raw, ip_address=client_ip(),
        user_agent=request.headers.get('User-Agent','')[:255])
    if not new_raw:
        resp=make_response(jsonify({'error':'Invalid or expired refresh token.'}), 401)
        clear_auth_cookies(resp); return resp
    resp=make_response(jsonify({'status':'ok'}))
    set_auth_cookies(resp, new_access, new_raw); return resp

@auth_bp.route('/logout', methods=['GET','POST'])
def logout():
    uid=current_user.user_id if current_user.is_authenticated else None
    if uid: revoke_user_refresh_tokens(uid); logout_user()
    _audit('LOGOUT', uid); flash('You have been signed out.','info')
    resp=make_response(redirect(url_for('main.index'))); clear_auth_cookies(resp); return resp

@auth_bp.route('/forgot-password', methods=['GET','POST'])
def forgot_password():
    if request.method=='POST':
        email=request.form.get('email','').strip().lower()
        try: rate_limit(f'reset:{email}', Limits.RESET_MAX, Limits.RESET_WINDOW)
        except RateLimitExceeded as e: flash(str(e),'danger'); return render_template('auth/forgot_password.html'), 429
        flash('If that email has an account, a reset link has been sent.','info')
        u=User.query.filter_by(email=email, is_deleted=False).first()
        if u:
            AuthToken.query.filter_by(user_id=u.user_id, token_type='PASSWORD_RESET', used=False).update({'used':True})
            tok=_tok(32)
            db.session.add(AuthToken(user=u, token_type='PASSWORD_RESET', token_value=tok,
                ip_address=client_ip(), expires_at=utcnow()+timedelta(hours=1)))
            db.session.commit()
            rurl=url_for('auth.reset_password', token_value=tok, _external=True)
            send_password_reset(u.email, u.full_name, rurl); _audit('RESET_REQ', u.user_id)
        return redirect(url_for('auth.login'))
    return render_template('auth/forgot_password.html')

@auth_bp.route('/reset-password/<token_value>', methods=['GET','POST'])
def reset_password(token_value):
    t=AuthToken.query.filter_by(token_type='PASSWORD_RESET', token_value=token_value, used=False).first()
    if not t or not t.is_valid():
        flash('Link invalid or expired.','danger'); return redirect(url_for('auth.forgot_password'))
    if request.method=='POST':
        new_pw=request.form.get('password',''); cf_pw=request.form.get('confirm_password','')
        if len(new_pw)<8: flash('At least 8 characters required.','danger'); return render_template('auth/reset_password.html', token=token_value)
        if not hmac.compare_digest(new_pw, cf_pw): flash('Passwords do not match.','danger'); return render_template('auth/reset_password.html', token=token_value)
        t.user.set_password(new_pw); t.used=True; revoke_user_refresh_tokens(t.user_id); db.session.commit()
        _audit('RESET_OK', t.user_id); flash('Password updated. Please sign in.','success')
        return redirect(url_for('auth.login'))
    return render_template('auth/reset_password.html', token=token_value)

@auth_bp.route('/account', methods=['GET','POST'])
def account():
    if not current_user.is_authenticated: return redirect(url_for('auth.login'))
    if request.method=='POST':
        action=request.form.get('action','')
        if action=='update_profile':
            new_name=request.form.get('full_name','').strip(); new_phone=request.form.get('phone_number','').strip()
            if new_phone and new_phone!=current_user.phone_number:
                if User.query.filter_by(phone_number=new_phone).first(): flash('Phone already in use.','danger'); return render_template('auth/account.html')
                current_user.phone_number=new_phone
            if new_name: current_user.full_name=new_name
            db.session.commit(); flash('Profile updated.','success')
        elif action=='change_password':
            old=request.form.get('old_password',''); new=request.form.get('new_password',''); cf=request.form.get('confirm_password','')
            if not current_user.check_password(old): flash('Current password incorrect.','danger'); return render_template('auth/account.html')
            if len(new)<8: flash('Min 8 characters.','danger'); return render_template('auth/account.html')
            if not hmac.compare_digest(new, cf): flash('Passwords do not match.','danger'); return render_template('auth/account.html')
            current_user.set_password(new); revoke_user_refresh_tokens(current_user.user_id); db.session.commit()
            flash('Password changed.','success'); return redirect(url_for('auth.logout'))
        elif action=='deactivate':
            current_user.is_active=False; revoke_user_refresh_tokens(current_user.user_id); db.session.commit()
            flash('Account deactivated.','info'); return redirect(url_for('auth.logout'))
        elif action=='delete':
            current_user.is_deleted=True; current_user.is_active=False
            revoke_user_refresh_tokens(current_user.user_id); db.session.commit()
            resp=make_response(redirect(url_for('main.index'))); clear_auth_cookies(resp); return resp
    return render_template('auth/account.html')

@auth_bp.route('/api/me')
def api_me():
    from services.jwt_service import get_access_token_from_request, decode_access_token
    p=decode_access_token(get_access_token_from_request() or '')
    if not p: return jsonify({'authenticated':False}), 401
    return jsonify({'authenticated':True,'user_id':p['sub'],'email':p['email'],'role':p['role']})
