"""Setup commands for Carly's schema. Existing data is never automatically erased."""
import argparse
from getpass import getpass
from pathlib import Path
from flask import session
from airline import create_app
from airline.auth import hash_password
from airline.db import execute, get_db, query, transaction
from airline.validation import password

ROOT = Path(__file__).resolve().parent
DEMO_PASSWORD = 'DemoAirline2026!'
EXPECTED = {
    'airport': 'airport_code name city country',
    'airplane': 'airplane_id registration model',
    'seat': 'seat_id airplane_id seat_number seat_class',
    'employee': 'employee_id first_name last_name role email hire_date password_hash',
    'flight': 'flight_id flight_number origin_code destination_code airplane_id departure_time arrival_time status departure_gate arrival_gate base_price updated_by',
    'customer': 'customer_id first_name last_name email phone date_of_birth password_hash',
    'booking': 'booking_id confirmation_code customer_id booking_time',
    'payment': 'payment_id booking_id amount method payment_time',
    'ticket': 'ticket_id booking_id flight_id seat_id passenger_first_name passenger_last_name passenger_dob price_paid check_in_time checked_in_by',
    'baggage': 'bag_id ticket_id tag_number weight_lb handled_by',
}
EXTRA_TRIGGERS = {'trg_avishi_ticket_assignment_fixed', 'trg_avishi_baggage_ticket_fixed',
                  'trg_avishi_flight_plane_fixed', 'trg_avishi_seat_plane_fixed'}


def statements(path):
    """Read bundled scripts: one statement ending per line, including DELIMITER blocks.

    DELIMITER is a client directive, not SQL sent to MySQL. Semicolons inside a
    trigger body are retained until its current delimiter (for example $$).
    This deliberately small reader is not a general-purpose SQL parser.
    """
    delimiter, buffer = ';', []
    for line in path.read_text().splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith('--'):
            continue
        if stripped.upper().startswith('DELIMITER '):
            if buffer:
                raise ValueError('Unexpected DELIMITER inside an unfinished statement.')
            delimiter = stripped.split()[1]
            continue
        buffer.append(line)
        if stripped.endswith(delimiter):
            yield '\n'.join(buffer).rstrip()[:-len(delimiter)].strip()
            buffer = []
    if buffer:
        raise ValueError(f'Unterminated SQL statement in {path.name}.')


def run_sql(connection, path):
    with connection.cursor() as cursor:
        for statement in statements(path):
            cursor.execute(statement)


def payment_unique():
    return bool(query('''SELECT INDEX_NAME FROM information_schema.STATISTICS
        WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='payment' AND NON_UNIQUE=0
        GROUP BY INDEX_NAME HAVING GROUP_CONCAT(COLUMN_NAME ORDER BY SEQ_IN_INDEX)='booking_id' ''', one=True))


def bag_slots_unique():
    return bool(query('''SELECT INDEX_NAME FROM information_schema.STATISTICS
        WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='baggage' AND NON_UNIQUE=0
        GROUP BY INDEX_NAME HAVING GROUP_CONCAT(COLUMN_NAME ORDER BY SEQ_IN_INDEX)='ticket_id,bag_number' ''', one=True))


def schema_issues(hardened=True):
    issues = []
    version = query('SELECT VERSION() AS v', one=True)['v']
    numbers = tuple(int(x) for x in version.split('-')[0].split('.')[:3])
    if 'MariaDB' in version or numbers < (8, 0, 16):
        issues.append('Use MySQL Server 8.0.16+; other servers are not verified.')
    rows = query('''SELECT TABLE_NAME,COLUMN_NAME,DATA_TYPE,CHARACTER_MAXIMUM_LENGTH
        FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=DATABASE()''')
    columns = {(r['TABLE_NAME'], r['COLUMN_NAME']): r for r in rows}
    for table, names in EXPECTED.items():
        missing = [name for name in names.split() if (table, name) not in columns]
        if missing:
            issues.append(table + ' missing columns: ' + ', '.join(missing))
    for table, col in [('flight','base_price'),('ticket','price_paid'),('payment','amount'),('baggage','weight_lb')]:
        if (table,col) in columns and columns[(table,col)]['DATA_TYPE'] != 'decimal':
            issues.append(f'{table}.{col} must be DECIMAL as in Carly\'s schema.')
    for table, col, length in [('booking','confirmation_code',6),('baggage','tag_number',10)]:
        if (table,col) in columns and columns[(table,col)]['CHARACTER_MAXIMUM_LENGTH'] != length:
            issues.append(f'{table}.{col} must have length {length}.')
    engines = query("SELECT TABLE_NAME,ENGINE FROM information_schema.TABLES WHERE TABLE_SCHEMA=DATABASE() AND TABLE_TYPE='BASE TABLE'")
    for row in engines:
        if row['TABLE_NAME'] in EXPECTED and row['ENGINE'] != 'InnoDB':
            issues.append(row['TABLE_NAME'] + ' must use InnoDB for transactions.')
    if not query("SELECT 1 FROM information_schema.VIEWS WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='flight_availability'", one=True):
        issues.append('Missing flight_availability view.')
    triggers = {r['TRIGGER_NAME'] for r in query('SELECT TRIGGER_NAME FROM information_schema.TRIGGERS WHERE TRIGGER_SCHEMA=DATABASE()')}
    required = {'trg_ticket_seat_matches_plane', 'trg_baggage_rules'} | (EXTRA_TRIGGERS if hardened else set())
    if required - triggers:
        issues.append('Missing triggers: ' + ', '.join(sorted(required - triggers)))
    if hardened and ('payment','booking_id') in columns and not payment_unique():
        issues.append('Missing unique payment.booking_id constraint; apply integrity fixes.')
    if hardened and (('baggage','bag_number') not in columns or not bag_slots_unique()):
        issues.append('Missing baggage bag_number/unique-slot integrity fix.')
    return issues


def data_issues():
    checks = [
        ('Multiple payments for a booking; review manually', 'SELECT booking_id FROM payment GROUP BY booking_id HAVING COUNT(*)>1'),
        ('More than two bags for a ticket; review manually', 'SELECT ticket_id FROM baggage GROUP BY ticket_id HAVING COUNT(*)>2'),
        ('Ticket seat belongs to another airplane', '''SELECT t.ticket_id FROM ticket t JOIN flight f ON f.flight_id=t.flight_id
            JOIN seat s ON s.seat_id=t.seat_id WHERE s.airplane_id<>f.airplane_id'''),
        ('Baggage exists before check-in', 'SELECT b.bag_id FROM baggage b JOIN ticket t ON t.ticket_id=b.ticket_id WHERE t.check_in_time IS NULL'),
        ('Booking contains multiple flights; API supports one flight per booking', 'SELECT booking_id FROM ticket GROUP BY booking_id HAVING COUNT(DISTINCT flight_id)>1'),
    ]
    return [message for message, sql in checks if query(sql)]


def apply_integrity_fixes():
    problems = schema_issues(hardened=False)
    if not problems:
        problems = data_issues()
    if problems:
        raise RuntimeError('Integrity update stopped: ' + '; '.join(problems))
    already_unique = payment_unique()
    has_bag_number = bool(query("SELECT 1 FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='baggage' AND COLUMN_NAME='bag_number'", one=True))
    has_bag_slots = bag_slots_unique()
    with get_db().cursor() as cursor:
        for statement in statements(ROOT / 'sql/integrity_fixes.sql'):
            if already_unique and statement.startswith('ALTER TABLE payment'):
                continue
            if has_bag_number and statement.startswith('ALTER TABLE baggage ADD COLUMN bag_number'):
                continue
            if has_bag_slots and (statement.startswith('UPDATE baggage bg JOIN') or
                                 statement.startswith('ALTER TABLE baggage MODIFY COLUMN') or
                                 statement.startswith('ALTER TABLE baggage ADD CONSTRAINT')):
                continue
            cursor.execute(statement)


def seed_demo_users():
    created = []
    with transaction():
        if not query('SELECT customer_id FROM customer WHERE email=%s', ('customer@demo.example',), one=True):
            execute('''INSERT INTO customer (first_name,last_name,email,date_of_birth,password_hash)
                VALUES (%s,%s,%s,%s,%s)''', ('Alex','Rivera','customer@demo.example','2000-01-01',hash_password(DEMO_PASSWORD)))
            created.append('customer@demo.example')
        for first, last, role, address in [
            ('Casey','Agent','Check-in Agent','checkin@demo.example'),
            ('Dana','Dispatcher','Dispatcher','dispatcher@demo.example'),
            ('Avery','Admin','Administrator','admin@demo.example'),
        ]:
            if not query('SELECT employee_id FROM employee WHERE email=%s', (address,), one=True):
                execute('''INSERT INTO employee (first_name,last_name,role,email,hire_date,password_hash)
                    VALUES (%s,%s,%s,%s,%s,%s)''', (first,last,role,address,'2024-01-01',hash_password(DEMO_PASSWORD)))
                created.append(address)
    return created


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['init','seed','demo-users','sample-booking','check-schema','apply-integrity-fixes','set-password'])
    parser.add_argument('account_type', nargs='?', choices=['customer','employee'])
    parser.add_argument('email', nargs='?')
    parser.add_argument('--base-only', action='store_true', help='Check original Carly schema without requiring the integrity patch.')
    args = parser.parse_args()
    app = create_app()
    with app.app_context():
        if args.command == 'init':
            if query('SHOW TABLES'):
                raise SystemExit('Refusing initialization: this database is not empty. For Carly\'s existing database use check-schema --base-only.')
            run_sql(get_db(), ROOT / 'sql/schema.sql')
            apply_integrity_fixes()
            print('Created Carly\'s 10 tables and view; applied documented integrity fixes.')
        elif args.command == 'check-schema':
            issues = schema_issues(hardened=not args.base_only)
            if not issues:
                issues += data_issues()
            if issues:
                raise SystemExit('\n'.join(issues))
            print('Schema and data preflight passed. This is not a substitute for integration tests.')
        elif args.command == 'apply-integrity-fixes':
            apply_integrity_fixes()
            print('Applied integrity constraints/triggers. Existing records preserved; bag_number assigned where needed.')
        elif args.command == 'seed':
            if query('SELECT COUNT(*) AS n FROM airport', one=True)['n']:
                raise SystemExit('Sample data was not inserted: airports already exist.')
            with transaction():
                run_sql(get_db(), ROOT / 'sql/seed.sql')
            print('Sample airports, airplanes, seats, and flights created.')
            print('Flight date:', query('SELECT MIN(departure_time) AS d FROM flight', one=True)['d'].date())
        elif args.command == 'demo-users':
            created = seed_demo_users()
            print('Created accounts:', ', '.join(created) if created else 'none; existing accounts were kept')
            if created:
                print('Password for newly created demo accounts:', DEMO_PASSWORD)
        elif args.command == 'set-password':
            if not args.account_type or not args.email:
                raise SystemExit('Usage: python manage.py set-password customer|employee email')
            address = args.email.strip().lower()
            if not query(f'SELECT 1 FROM {args.account_type} WHERE email=%s', (address,), one=True):
                raise SystemExit('No matching account. No rows changed.')
            value = password(getpass('New password (10-128 characters): '))
            if value != getpass('Repeat password: '):
                raise SystemExit('Passwords did not match. No rows changed.')
            with transaction():
                execute(f'UPDATE {args.account_type} SET password_hash=%s WHERE email=%s', (hash_password(value), address))
            print('Password hash updated for that account.')
        else:
            from airline.services import create_booking, pay_booking
            customer = query('SELECT customer_id FROM customer WHERE email=%s', ('customer@demo.example',), one=True)
            if not customer:
                raise SystemExit('Run demo-users first.')
            with app.test_request_context():
                session.update(account_type='customer', user_id=customer['customer_id'])
                result = create_booking({'flight_id':3,'passengers':[{'first_name':'Jordan','last_name':'Lee',
                    'date_of_birth':'2000-01-01','seat_number':'1A'}]})
                pay_booking(result['confirmation_code'], 'Credit Card')
                print('Paid booking:', result['confirmation_code'])
                print('Ticket ID:', result['tickets'][0]['ticket_id'])


if __name__ == '__main__':
    main()
