"""Airline transactions using Carly's singular table names and dollar amounts."""
from decimal import Decimal
import secrets
import string
from flask import current_app
from .auth import authorize_booking, current_user
from .db import execute, query, transaction
from .validation import APIError, birth_date, positive_int, tag, text, utc_datetime, weight


def now():
    return current_app.config['NOW']()


def flight(flight_id, lock=False):
    result = query('SELECT * FROM flight WHERE flight_id=%s' + (' FOR UPDATE' if lock else ''), (flight_id,), one=True)
    if result is None:
        raise APIError('FLIGHT_NOT_FOUND', 'Flight not found.', 404)
    return result


def require_open(f):
    if f['status'] not in ('On Time', 'Delayed') or f['departure_time'] <= now():
        raise APIError('FLIGHT_CLOSED', 'This flight is no longer open for this operation.', 409)


def booking(code, lock=False):
    result = query('SELECT * FROM booking WHERE confirmation_code=%s' + (' FOR UPDATE' if lock else ''), (code,), one=True)
    if result is None:
        raise APIError('BOOKING_NOT_FOUND', 'Booking not found.', 404)
    return result


def payment_for(booking_id):
    rows = query('SELECT * FROM payment WHERE booking_id=%s ORDER BY payment_id', (booking_id,))
    if len(rows) > 1:
        raise APIError('MULTIPLE_PAYMENTS', 'This booking has multiple payment records; review them before continuing.', 409)
    return rows[0] if rows else None


def bag_details(bag):
    bag = dict(bag)
    bag['overweight'] = bag['weight_lb'] > Decimal('50.00')
    bag['overweight_fee'] = current_app.config['OVERWEIGHT_FEE'] if bag['overweight'] else Decimal('0.00')
    return bag


def booking_details(b):
    result = dict(b)
    result['contact_email'] = query('SELECT email FROM customer WHERE customer_id=%s', (b['customer_id'],), one=True)['email']
    tickets = query('''SELECT t.*,s.seat_number,f.flight_number,f.departure_time,f.arrival_time,
        f.origin_code,f.destination_code FROM ticket t JOIN seat s ON s.seat_id=t.seat_id
        JOIN flight f ON f.flight_id=t.flight_id WHERE t.booking_id=%s ORDER BY t.ticket_id''', (b['booking_id'],))
    for t in tickets:
        t['baggage'] = [bag_details(bag) for bag in query('SELECT * FROM baggage WHERE ticket_id=%s ORDER BY bag_id', (t['ticket_id'],))]
    result['tickets'] = tickets
    result['total_price'] = sum((t['price_paid'] for t in tickets), Decimal('0.00'))
    result['payment'] = payment_for(b['booking_id'])
    # Derived from payment existence; Carly's booking table has no status column.
    result['payment_status'] = 'PAID' if result['payment'] else 'UNPAID'
    return result


def create_booking(data):
    flight_id = positive_int(data['flight_id'], 'flight_id')
    people = data['passengers']
    if not isinstance(people, list) or not 1 <= len(people) <= 20:
        raise APIError('INVALID_PASSENGERS', 'Supply between 1 and 20 passengers.')
    passengers, labels = [], []
    required = {'first_name', 'last_name', 'date_of_birth', 'seat_number'}
    for p in people:
        if not isinstance(p, dict) or set(p) != required:
            raise APIError('INVALID_PASSENGER', 'Each passenger needs first_name, last_name, date_of_birth, and seat_number only.')
        person = (text(p['first_name'], 'first_name'), text(p['last_name'], 'last_name'),
                  birth_date(p['date_of_birth']), text(p['seat_number'], 'seat_number', 4).upper())
        passengers.append(person)
        labels.append(person[3])
    if len(set(labels)) != len(labels):
        raise APIError('DUPLICATE_SEAT', 'Choose a different seat for each passenger.', 409)
    user = current_user()
    if not user or user['account_type'] != 'customer':
        raise APIError('LOGIN_REQUIRED', 'Sign in as a customer.', 401)
    with transaction():
        f = flight(flight_id, lock=True)
        require_open(f)
        if f['base_price'] <= 0:
            raise APIError('UNSUPPORTED_FARE', 'This project requires a positive fare to record a payment.', 409)
        inventory = query('SELECT seat_id,seat_number FROM seat WHERE airplane_id=%s', (f['airplane_id'],))
        seats = {s['seat_number'].upper(): s['seat_id'] for s in inventory}
        if any(label not in seats for label in labels):
            raise APIError('INVALID_SEAT', 'A selected seat does not belong to this flight\'s airplane.', 409)
        occupied = {t['seat_id'] for t in query('SELECT seat_id FROM ticket WHERE flight_id=%s', (flight_id,))}
        if len(inventory) - len(occupied) < len(passengers):
            raise APIError('FLIGHT_FULL', 'There are not enough seats left for this booking.', 409)
        if any(seats[label] in occupied for label in labels):
            raise APIError('SEAT_UNAVAILABLE', 'A selected seat is already reserved. Refresh availability.', 409)
        code = ''.join(secrets.choice(string.ascii_uppercase + string.digits) for _ in range(6))
        booking_id = execute('INSERT INTO booking (confirmation_code,customer_id,booking_time) VALUES (%s,%s,%s)',
                             (code, user['id'], now()))
        for first, last, dob, label in passengers:
            execute('''INSERT INTO ticket (booking_id,flight_id,seat_id,passenger_first_name,
                passenger_last_name,passenger_dob,price_paid) VALUES (%s,%s,%s,%s,%s,%s,%s)''',
                (booking_id, flight_id, seats[label], first, last, dob, f['base_price']))
    return booking_details(booking(code))


def booking_flight_id(b):
    rows = query('SELECT DISTINCT flight_id FROM ticket WHERE booking_id=%s', (b['booking_id'],))
    if len(rows) != 1:
        raise APIError('BOOKING_STRUCTURE', 'This API requires exactly one flight per booking.', 409)
    return rows[0]['flight_id']


def pay_booking(code, method):
    if method not in ('Credit Card', 'Debit Card'):
        raise APIError('INVALID_METHOD', 'Choose Credit Card or Debit Card; payment is simulated.')
    original = booking(code)
    authorize_booking(original)
    with transaction():
        f = flight(booking_flight_id(original), lock=True)
        b = booking(code, lock=True)
        existing = payment_for(b['booking_id'])
        if existing:
            created = False
        else:
            require_open(f)
            amount = query('SELECT SUM(price_paid) AS amount FROM ticket WHERE booking_id=%s', (b['booking_id'],), one=True)['amount']
            if amount is None or amount <= 0:
                raise APIError('INVALID_TOTAL', 'A positive ticket total is required for payment.', 409)
            execute('INSERT INTO payment (booking_id,amount,method,payment_time) VALUES (%s,%s,%s,%s)',
                    (b['booking_id'], amount, method, now()))
            created = True
    return booking_details(booking(code)), created


def cancel_unpaid(code):
    original = booking(code)
    authorize_booking(original)
    with transaction():
        flight(booking_flight_id(original), lock=True)
        b = booking(code, lock=True)
        if payment_for(b['booking_id']):
            raise APIError('PAID_BOOKING', 'Paid bookings cannot be cancelled; refunds are outside this project.', 409)
        tickets = query('SELECT ticket_id,check_in_time FROM ticket WHERE booking_id=%s', (b['booking_id'],))
        if any(t['check_in_time'] is not None for t in tickets):
            raise APIError('CHECKED_IN_BOOKING', 'A checked-in booking cannot be removed.', 409)
        execute('DELETE FROM ticket WHERE booking_id=%s', (b['booking_id'],))
        execute('DELETE FROM booking WHERE booking_id=%s', (b['booking_id'],))
    return {'confirmation_code': code, 'cancelled': True,
            'message': 'Unpaid reservation removed and its seats released.'}


def ticket(ticket_id, lock=False):
    t = query('SELECT * FROM ticket WHERE ticket_id=%s' + (' FOR UPDATE' if lock else ''), (ticket_id,), one=True)
    if t is None:
        raise APIError('TICKET_NOT_FOUND', 'Ticket not found.', 404)
    return t


def lock_paid_ticket(ticket_id):
    initial = ticket(ticket_id)
    f = flight(initial['flight_id'], lock=True)
    t = ticket(ticket_id, lock=True)
    if not payment_for(t['booking_id']):
        raise APIError('PAYMENT_REQUIRED', 'The booking must be paid before check-in or baggage.', 409)
    return t, f


def check_in(ticket_id):
    with transaction():
        t, f = lock_paid_ticket(ticket_id)
        if t['check_in_time'] is None:
            require_open(f)
            execute('UPDATE ticket SET check_in_time=%s,checked_in_by=%s WHERE ticket_id=%s',
                    (now(), current_user()['id'], ticket_id))
    return ticket(ticket_id)


def add_baggage(ticket_id, raw_weight, raw_tag):
    pounds, tag_number = weight(raw_weight), tag(raw_tag)
    with transaction():
        t, f = lock_paid_ticket(ticket_id)
        previous = query('SELECT * FROM baggage WHERE tag_number=%s', (tag_number,), one=True)
        if previous:
            if previous['ticket_id'] != ticket_id or previous['weight_lb'] != pounds:
                raise APIError('TAG_CONFLICT', 'This tag was already used for a different bag submission.', 409)
            return bag_details(previous), False
        require_open(f)
        if t['check_in_time'] is None:
            raise APIError('CHECK_IN_REQUIRED', 'Check the passenger in before adding baggage.', 409)
        count = query('SELECT COUNT(*) AS n FROM baggage WHERE ticket_id=%s', (ticket_id,), one=True)['n']
        if count >= 2:
            raise APIError('BAG_LIMIT', 'Maximum of 2 checked bags per ticket.', 409)
        bag_id = execute('INSERT INTO baggage (ticket_id,tag_number,weight_lb,handled_by) VALUES (%s,%s,%s,%s)',
                         (ticket_id, tag_number, pounds, current_user()['id']))
        result = query('SELECT * FROM baggage WHERE bag_id=%s', (bag_id,), one=True)
    return bag_details(result), True


def update_flight(flight_id, data):
    if not data:
        raise APIError('EMPTY_UPDATE', 'Supply at least one field to update.')
    values = {}
    for key in ('departure_time', 'arrival_time'):
        if key in data:
            values[key] = utc_datetime(data[key], key)
    for key in ('departure_gate', 'arrival_gate'):
        if key in data:
            values[key] = None if data[key] is None else text(data[key], key, 5)
    statuses = {'On Time', 'Delayed', 'Cancelled', 'Departed', 'Arrived'}
    if 'status' in data:
        if not isinstance(data['status'], str) or data['status'] not in statuses:
            raise APIError('INVALID_STATUS', 'Use On Time, Delayed, Cancelled, Departed, or Arrived.')
        values['status'] = data['status']
    transitions = {
        'On Time': {'On Time', 'Delayed', 'Cancelled', 'Departed'},
        'Delayed': {'Delayed', 'On Time', 'Cancelled', 'Departed'},
        'Departed': {'Departed', 'Arrived'}, 'Cancelled': {'Cancelled'}, 'Arrived': {'Arrived'},
    }
    with transaction():
        old = flight(flight_id, lock=True)
        updated = {**old, **values}
        if updated['status'] not in transitions[old['status']]:
            raise APIError('INVALID_TRANSITION', 'That flight-status transition is not allowed.', 409)
        if updated['arrival_time'] <= updated['departure_time']:
            raise APIError('INVALID_SCHEDULE', 'Arrival must be after departure.')
        if updated['status'] in ('On Time', 'Delayed') and updated['departure_time'] <= now():
            raise APIError('INVALID_SCHEDULE', 'An open flight must have a future departure.')
        values['updated_by'] = current_user()['id']
        assignments = ','.join(name + '=%s' for name in values)  # Keys from fixed allowlists above.
        execute('UPDATE flight SET ' + assignments + ' WHERE flight_id=%s', (*values.values(), flight_id))
    return flight(flight_id)
