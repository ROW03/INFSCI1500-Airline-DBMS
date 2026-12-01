"""Customer/employee password login using Carly's existing account tables."""
from functools import wraps
import hmac
import secrets
from flask import current_app, g, request, session
from werkzeug.security import check_password_hash, generate_password_hash
from .db import execute, query, transaction
from .validation import APIError, birth_date, email, password, text


def hash_password(value):
    return generate_password_hash(value, method=current_app.config['PASSWORD_HASH_METHOD'])


def csrf_token():
    if 'csrf_token' not in session:
        session['csrf_token'] = secrets.token_urlsafe(32)
    return session['csrf_token']


def protect_changes():
    if request.path.startswith('/api/') and request.method in {'POST', 'PATCH', 'DELETE', 'PUT'}:
        supplied, expected = request.headers.get('X-CSRF-Token', ''), session.get('csrf_token', '')
        if not supplied or not supplied.isascii() or len(supplied)>256 or not expected or not hmac.compare_digest(supplied, expected):
            raise APIError('CSRF_REQUIRED', 'Load GET /api/session and send its csrf_token in X-CSRF-Token.', 403)


def current_user():
    if 'user' in g:
        return g.user
    kind, user_id = session.get('account_type'), session.get('user_id')
    g.user = None
    if kind == 'customer':
        row = query('SELECT customer_id AS id,first_name,last_name,email FROM customer WHERE customer_id=%s', (user_id,), one=True)
    elif kind == 'employee':
        row = query('SELECT employee_id AS id,first_name,last_name,email,role FROM employee WHERE employee_id=%s', (user_id,), one=True)
    else:
        return None
    if row:
        row['account_type'] = kind
        g.user = row
    return g.user


def start_session(kind, user_id):
    session.clear()
    session.update(account_type=kind, user_id=user_id)
    session.permanent = True
    g.pop('user', None)
    return {'user': current_user(), 'csrf_token': csrf_token()}


def register_customer(data):
    first = text(data['first_name'], 'first_name')
    last = text(data['last_name'], 'last_name')
    address = email(data['email'])
    dob = birth_date(data['date_of_birth'])
    phone = None if data.get('phone') in (None, '') else text(data['phone'], 'phone', 20)
    hashed = hash_password(password(data['password']))
    with transaction():
        if query('SELECT customer_id FROM customer WHERE email=%s', (address,), one=True):
            raise APIError('EMAIL_EXISTS', 'A customer account already uses this email.', 409)
        customer_id = execute('''INSERT INTO customer
            (first_name,last_name,email,phone,date_of_birth,password_hash) VALUES (%s,%s,%s,%s,%s,%s)''',
            (first, last, address, phone, dob, hashed))
    return start_session('customer', customer_id)


def login(data):
    kind = data['account_type']
    if kind not in ('customer', 'employee'):
        raise APIError('INVALID_ACCOUNT_TYPE', 'account_type must be customer or employee.')
    address = email(data['email'])
    supplied = data['password']
    if not isinstance(supplied, str) or len(supplied) > 128:
        raise APIError('INVALID_CREDENTIALS', 'Incorrect email or password.', 401)
    # Identifiers come from the fixed account-type allowlist, not arbitrary input.
    row = query(f'SELECT {kind}_id AS id,password_hash FROM {kind} WHERE email=%s', (address,), one=True)
    try:
        valid = row and check_password_hash(row['password_hash'], supplied)
    except (ValueError, TypeError):
        valid = False
    if not valid:
        raise APIError('INVALID_CREDENTIALS', 'Incorrect email or password.', 401)
    return start_session(kind, row['id'])


def customer_required(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        user = current_user()
        if not user:
            raise APIError('LOGIN_REQUIRED', 'Sign in to continue.', 401)
        if user['account_type'] != 'customer':
            raise APIError('FORBIDDEN', 'This operation requires a customer account.', 403)
        return function(*args, **kwargs)
    return wrapped


def employee_required(*roles):
    def decorate(function):
        @wraps(function)
        def wrapped(*args, **kwargs):
            user = current_user()
            if not user:
                raise APIError('LOGIN_REQUIRED', 'Sign in to continue.', 401)
            if user['account_type'] != 'employee' or (user['role'] not in roles and user['role'] != 'Administrator'):
                raise APIError('FORBIDDEN', 'Your account does not have permission for this operation.', 403)
            return function(*args, **kwargs)
        return wrapped
    return decorate


def authorize_booking(booking):
    user = current_user()
    if not user or user['account_type'] != 'customer' or user['id'] != booking['customer_id']:
        raise APIError('BOOKING_NOT_FOUND', 'Booking not found for this customer.', 404)
