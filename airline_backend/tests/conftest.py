"""Tests clear only an explicitly selected, disposable MySQL *_test database."""
from datetime import datetime, timezone
import os
from pathlib import Path
import pytest
from dotenv import load_dotenv
from airline import create_app
from airline.db import execute, get_db, query, transaction
from manage import apply_integrity_fixes, run_sql, seed_demo_users

ROOT = Path(__file__).resolve().parents[1]


class API:
    def __init__(self, app):
        self.client = app.test_client()
        self.csrf = self.client.get('/api/session').json['csrf_token']

    def request(self, method, path, data=None, headers=None):
        extra = {'X-CSRF-Token': self.csrf}
        extra.update(headers or {})
        r = self.client.open(path, method=method, json=data, headers=extra)
        if r.is_json and 'csrf_token' in r.json:
            self.csrf = r.json['csrf_token']
        return r

    def login(self, account='customer'):
        kind = 'customer' if account == 'customer' else 'employee'
        r = self.request('POST', '/api/auth/login', {'account_type':kind,
            'email':account+'@demo.example','password':'DemoAirline2026!'})
        assert r.status_code == 200, r.json
        return self


@pytest.fixture(scope='session')
def test_config():
    load_dotenv(ROOT / '.env')
    name = os.getenv('TEST_DB_NAME', '')
    regular = os.getenv('DB_NAME', 'airline_project_carly')
    if not name or not name.endswith('_test') or name == regular:
        raise pytest.UsageError('Set TEST_DB_NAME to a separate disposable database ending in _test. See README.')
    config = {'TESTING':True,'DB_NAME':name,'SECRET_KEY':'test-session-secret-not-for-real-deployment-2026',
              'PASSWORD_HASH_METHOD':'pbkdf2:sha256:1000'}
    for key, default in [('DB_HOST','127.0.0.1'),('DB_PORT','3306'),('DB_USER','airline_app'),('DB_PASSWORD','')]:
        config[key] = os.getenv('TEST_'+key, os.getenv(key,default))
    app = create_app(config)
    with app.app_context():
        if not query('SHOW TABLES'):
            run_sql(get_db(), ROOT / 'sql/schema.sql')
            apply_integrity_fixes()
    return config


@pytest.fixture
def app(test_config):
    clock = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
    app = create_app({**test_config,'NOW':lambda:clock})
    with app.app_context():
        with transaction():
            for table in ['baggage','payment','ticket','booking','customer','flight','employee','seat','airplane','airport']:
                execute('DELETE FROM ' + table)  # Fixed internal identifiers.
            run_sql(get_db(), ROOT / 'sql/seed.sql')
            execute("DELETE FROM seat WHERE airplane_id=1 AND seat_number NOT IN ('1A','1C','2A','2C')")
        seed_demo_users()
    return app


@pytest.fixture
def api(app):
    return API(app)


@pytest.fixture
def customer(app):
    return API(app).login()


@pytest.fixture
def staff(app):
    return {role:API(app).login(role) for role in ['checkin','dispatcher','admin']}
