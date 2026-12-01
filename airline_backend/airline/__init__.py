from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import os
from pathlib import Path
from dotenv import load_dotenv
from flask import Flask, jsonify
from flask.json.provider import DefaultJSONProvider
import pymysql
from werkzeug.exceptions import HTTPException
from .db import close_db
from .validation import APIError


class AirlineJSONProvider(DefaultJSONProvider):
    @staticmethod
    def default(value):
        if isinstance(value, datetime):
            return value.isoformat(timespec='seconds') + 'Z'
        if isinstance(value, date):
            return value.isoformat()
        if isinstance(value, Decimal):
            return format(value, 'f')
        return DefaultJSONProvider.default(value)


def create_app(test_config=None):
    root = Path(__file__).resolve().parent.parent
    load_dotenv(root / '.env')
    app = Flask(__name__, static_folder=str(root / 'static'), static_url_path='/static')
    app.json = AirlineJSONProvider(app)
    app.config.update(
        DB_HOST=os.getenv('DB_HOST', '127.0.0.1'),
        DB_PORT=int(os.getenv('DB_PORT', '3306')),
        DB_USER=os.getenv('DB_USER', 'airline_app'),
        DB_PASSWORD=os.getenv('DB_PASSWORD', ''),
        DB_NAME=os.getenv('DB_NAME', 'airline_project_carly'),
        SECRET_KEY=os.getenv('SECRET_KEY', ''),
        OVERWEIGHT_FEE=Decimal(os.getenv('OVERWEIGHT_FEE', '50.00')),
        PASSWORD_HASH_METHOD='scrypt',
        NOW=lambda: datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0),
        SESSION_COOKIE_NAME='airline_session', SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE='Lax', SESSION_COOKIE_SECURE=False,
        PERMANENT_SESSION_LIFETIME=timedelta(hours=2), MAX_CONTENT_LENGTH=64 * 1024,
    )
    if test_config:
        app.config.update(test_config)
    secret = app.config['SECRET_KEY']
    if not isinstance(secret, str) or len(secret) < 32 or secret.startswith('replace_'):
        raise ValueError('Set SECRET_KEY in .env to a random string of at least 32 characters. See README.')
    fee = app.config['OVERWEIGHT_FEE']
    if not fee.is_finite() or fee < 0 or fee != fee.quantize(Decimal('0.01')):
        raise ValueError('OVERWEIGHT_FEE must be a nonnegative dollar amount with at most two decimals.')
    app.teardown_appcontext(close_db)
    from .auth import protect_changes
    app.before_request(protect_changes)

    @app.errorhandler(APIError)
    def api_error(error):
        return jsonify(error={'code': error.code, 'message': error.message}), error.status

    @app.errorhandler(HTTPException)
    def http_error(error):
        return jsonify(error={'code': error.name.upper().replace(' ', '_'), 'message': error.description}), error.code

    @app.errorhandler(pymysql.MySQLError)
    def database_error(error):
        code = error.args[0] if error.args else None
        if code == 1644:  # SIGNAL SQLSTATE '45000' from the supplied business-rule triggers.
            return jsonify(error={'code': 'DATABASE_RULE', 'message': str(error.args[1])}), 409
        if isinstance(error, pymysql.IntegrityError) or code == 3819:
            return jsonify(error={'code': 'CONSTRAINT_CONFLICT',
                'message': 'This change conflicts with a database integrity rule.'}), 409
        app.logger.warning('Database operation failed (code %s).', code)
        if code in (1205, 1213):
            message = 'Another transaction is using this record. Retry the request.'
        else:
            message = 'Database operation failed. Check the server, settings, and schema with manage.py check-schema.'
        return jsonify(error={'code': 'DATABASE_UNAVAILABLE', 'message': message}), 503

    @app.errorhandler(Exception)
    def unexpected_error(error):
        app.logger.error('Unexpected server error', exc_info=True)
        return jsonify(error={'code': 'INTERNAL_ERROR', 'message': 'The operation could not be completed.'}), 500

    @app.after_request
    def response_headers(response):
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Cache-Control'] = 'no-store'
        return response

    @app.get('/')
    def index():
        return app.send_static_file('index.html')

    from .routes import api
    app.register_blueprint(api, url_prefix='/api')
    return app
