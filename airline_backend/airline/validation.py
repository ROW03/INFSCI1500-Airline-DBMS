"""Input-format checks; airline rules live in services.py."""
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
import re
from flask import current_app, request


class APIError(Exception):
    def __init__(self, code, message, status=400):
        self.code, self.message, self.status = code, message, status


def body(allowed, required=()):
    if not request.is_json:
        raise APIError('JSON_REQUIRED', 'Send a JSON object with Content-Type application/json.', 415)
    data = request.get_json()
    if not isinstance(data, dict):
        raise APIError('INVALID_JSON', 'The JSON body must be an object.')
    extra, missing = set(data) - set(allowed), set(required) - set(data)
    if extra:
        raise APIError('UNKNOWN_FIELD', 'Unknown fields: ' + ', '.join(sorted(extra)))
    if missing:
        raise APIError('MISSING_FIELD', 'Missing fields: ' + ', '.join(sorted(missing)))
    return data


def text(value, name, limit=50):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
        raise APIError('INVALID_FIELD', f'{name} must be nonempty text up to {limit} characters.')
    value = value.strip()
    if any(ord(c) < 32 for c in value):
        raise APIError('INVALID_FIELD', f'{name} contains a control character.')
    return value


def positive_int(value, name):
    if type(value) is not int or not 1 <= value <= 2147483647:
        raise APIError('INVALID_FIELD', f'{name} must be a positive integer.')
    return value


def email(value):
    value = text(value, 'email', 100).lower()
    if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', value):
        raise APIError('INVALID_EMAIL', 'Enter a valid email address.')
    return value


def password(value):
    if not isinstance(value, str) or not 10 <= len(value) <= 128:
        raise APIError('INVALID_PASSWORD', 'Use a password of 10 to 128 characters.')
    return value


def birth_date(value, name='date_of_birth'):
    try:
        result = date.fromisoformat(value)
        if result.isoformat() != value or result > current_app.config['NOW']().date():
            raise ValueError()
    except (TypeError, ValueError, OverflowError):
        raise APIError('INVALID_BIRTH_DATE', f'{name} must be a real YYYY-MM-DD date that is not in the future.')
    return result


def weight(value):
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise APIError('INVALID_WEIGHT', 'weight_lb must be a positive number.')
    try:
        result = Decimal(str(value))
    except InvalidOperation:
        raise APIError('INVALID_WEIGHT', 'weight_lb must be a positive number.')
    if not result.is_finite() or not Decimal('0.01') <= result <= Decimal('100.00'):
        raise APIError('INVALID_WEIGHT', 'weight_lb must be between 0.01 and 100.00.')
    if result != result.quantize(Decimal('0.01')):
        raise APIError('INVALID_WEIGHT', 'Use at most two decimal places for weight_lb.')
    return result


def utc_datetime(value, name):
    value = text(value, name, 40)
    try:
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if parsed.tzinfo is None:
            raise ValueError()
        return parsed.astimezone(timezone.utc).replace(tzinfo=None, microsecond=0)
    except (ValueError, OverflowError):
        raise APIError('INVALID_TIME', f'{name} needs an ISO 8601 time with Z or an explicit UTC offset.')


def tag(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-F0-9]{10}', value):
        raise APIError('INVALID_TAG', 'Use the ten-character tag returned by GET /api/baggage/tag.')
    return value
