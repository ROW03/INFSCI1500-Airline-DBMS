from datetime import date, timedelta
from pathlib import Path
import secrets
from flask import Blueprint, current_app, jsonify, request, session
from . import auth, services as s
from .auth import customer_required, employee_required
from .db import query
from .validation import APIError, body, text

api = Blueprint('api', __name__)
ROOT = Path(__file__).resolve().parent.parent
FLIGHTS_SQL = '''SELECT f.*,o.city AS origin_city,d.city AS destination_city,
    COALESCE(v.total_seats,0) AS total_seats,COALESCE(v.seats_sold,0) AS seats_reserved,
    COALESCE(v.seats_available,0) AS seats_available
    FROM flight f JOIN airport o ON o.airport_code=f.origin_code
    JOIN airport d ON d.airport_code=f.destination_code
    LEFT JOIN flight_availability v ON v.flight_id=f.flight_id'''


def availability(f):
    f['is_full'] = f['seats_available'] <= 0
    f['bookable'] = f['status'] in ('On Time', 'Delayed') and f['departure_time'] > s.now() and not f['is_full'] and f['base_price'] > 0
    return f


@api.get('/health')
def health():
    query('SELECT 1', one=True)
    return jsonify(status='ok', database='MySQL', schema='Carly')


@api.get('/session')
def session_info():
    return jsonify(user=auth.current_user(), csrf_token=auth.csrf_token())


@api.post('/auth/register')
def register():
    fields = {'first_name', 'last_name', 'email', 'phone', 'date_of_birth', 'password'}
    return jsonify(auth.register_customer(body(fields, fields - {'phone'}))), 201


@api.post('/auth/login')
def login():
    fields = {'account_type', 'email', 'password'}
    return jsonify(auth.login(body(fields, fields)))


@api.post('/auth/logout')
def logout():
    body(set())
    session.clear()
    return jsonify(user=None, csrf_token=auth.csrf_token())


@api.get('/airports')
def airports():
    return jsonify(airports=query('SELECT * FROM airport ORDER BY city,airport_code'))


@api.get('/flights')
def flights():
    if set(request.args) - {'origin', 'destination', 'date'}:
        raise APIError('UNKNOWN_FILTER', 'Allowed filters are origin, destination, and date.')
    clauses, params = [], []
    for name, alias in [('origin', 'o'), ('destination', 'd')]:
        if name in request.args:
            value = text(request.args[name], name, 60)
            clauses.append(f'({alias}.airport_code=%s OR {alias}.city=%s)')
            params.extend([value, value])
    if 'date' in request.args:
        value = request.args['date']
        try:
            day = date.fromisoformat(value)
            if day.isoformat() != value:
                raise ValueError()
            tomorrow = day + timedelta(days=1)
        except (ValueError, OverflowError):
            raise APIError('INVALID_DATE', 'date must be a valid YYYY-MM-DD date in UTC.')
        clauses.append('f.departure_time>=%s AND f.departure_time<%s')
        params.extend([day, tomorrow])
    sql = FLIGHTS_SQL + (' WHERE ' + ' AND '.join(clauses) if clauses else '') + ' ORDER BY f.departure_time,f.flight_id'
    return jsonify(flights=[availability(f) for f in query(sql, params)])


@api.get('/flights/<int:flight_id>')
def flight_details(flight_id):
    f = query(FLIGHTS_SQL + ' WHERE f.flight_id=%s', (flight_id,), one=True)
    if f is None:
        raise APIError('FLIGHT_NOT_FOUND', 'Flight not found.', 404)
    return jsonify(flight=availability(f))


@api.get('/flights/<int:flight_id>/seats')
def seats(flight_id):
    f = s.flight(flight_id)
    inventory = query('''SELECT s.seat_number,s.seat_class,NOT EXISTS
        (SELECT 1 FROM ticket t WHERE t.flight_id=%s AND t.seat_id=s.seat_id) AS available
        FROM seat s WHERE s.airplane_id=%s
        ORDER BY CAST(s.seat_number AS UNSIGNED),s.seat_number''', (flight_id, f['airplane_id']))
    for row in inventory:
        row['available'] = bool(row['available'])
    return jsonify(flight_id=flight_id, seats=inventory)


@api.post('/bookings')
@customer_required
def create_booking():
    fields = {'flight_id', 'passengers'}
    return jsonify(booking=s.create_booking(body(fields, fields))), 201


@api.get('/bookings/<code>')
@customer_required
def get_booking(code):
    b = s.booking(code)
    auth.authorize_booking(b)
    return jsonify(booking=s.booking_details(b))


@api.post('/bookings/<code>/payments')
@customer_required
def pay(code):
    data = body({'method'}, {'method'})
    result, created = s.pay_booking(code, data['method'])
    return jsonify(booking=result, replayed=not created), 201 if created else 200


@api.delete('/bookings/<code>')
@customer_required
def cancel(code):
    return jsonify(s.cancel_unpaid(code))


@api.post('/employee/bookings/lookup')
@employee_required('Check-in Agent', 'Dispatcher')
def employee_lookup():
    fields = {'confirmation_code', 'last_name'}
    data = body(fields, fields)
    b = s.booking(text(data['confirmation_code'], 'confirmation_code', 6))
    details = s.booking_details(b)
    name = text(data['last_name'], 'last_name').casefold()
    if not any(t['passenger_last_name'].casefold() == name for t in details['tickets']):
        raise APIError('BOOKING_NOT_FOUND', 'No reservation matches that code and surname.', 404)
    return jsonify(booking=details)


@api.post('/tickets/<int:ticket_id>/check-in')
@employee_required('Check-in Agent')
def check_in(ticket_id):
    body(set())
    return jsonify(ticket=s.check_in(ticket_id))


@api.get('/baggage/tag')
@employee_required('Check-in Agent')
def baggage_tag():
    # This proposes a tag; it is claimed only by a successful baggage INSERT.
    return jsonify(tag_number=secrets.token_hex(5).upper())


@api.post('/tickets/<int:ticket_id>/baggage')
@employee_required('Check-in Agent')
def baggage(ticket_id):
    fields = {'weight_lb', 'tag_number'}
    data = body(fields, fields)
    result, created = s.add_baggage(ticket_id, data['weight_lb'], data['tag_number'])
    return jsonify(baggage=result, replayed=not created), 201 if created else 200


@api.patch('/flights/<int:flight_id>')
@employee_required('Dispatcher')
def update_flight(flight_id):
    data = body({'departure_time', 'arrival_time', 'status', 'departure_gate', 'arrival_gate'})
    return jsonify(flight=s.update_flight(flight_id, data))


@api.get('/reports/flights')
@employee_required('Dispatcher')
def report_flights():
    sql = (ROOT / 'sql/report_flight_totals.sql').read_text()
    return jsonify(flights=query(sql, (current_app.config['OVERWEIGHT_FEE'],)))


@api.get('/reports/routes')
@employee_required('Dispatcher')
def report_routes():
    value = request.args.get('min_tickets', '1')
    if set(request.args) - {'min_tickets'} or not value.isascii() or not value.isdigit() or len(value) > 6:
        raise APIError('INVALID_FILTER', 'Use min_tickets, an integer from 0 to 999999.')
    sql = (ROOT / 'sql/report_route_sales.sql').read_text()
    return jsonify(routes=query(sql, (int(value),)))
