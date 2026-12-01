"""
Airline DBMS - Flask backend (Person 2: Avishi)

Start the server from the backend folder:
    python3 app.py
then open http://127.0.0.1:8000 in a browser. Flask also serves Roger's
frontend (frontend/index.html), so the whole system runs from one address.
"""
import math
import os
import re
import secrets
import string
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal

import mysql.connector
from flask import Flask, jsonify, request, send_from_directory
from werkzeug.security import generate_password_hash

from db import close_db, get_cursor, get_db, query_all, query_one, rollback_db
from reports import REPORTS

FRONTEND_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "frontend")

app = Flask(__name__, static_folder=None)
app.json.sort_keys = False   # keep columns in SELECT order
app.teardown_appcontext(close_db)

# ---------------------------------------------------------------------------
# Business rules
# ---------------------------------------------------------------------------
FIRST_CLASS_MULTIPLIER = Decimal("1.6")   # First class fare = 1.6 x base price (same as the sample data)
CLOSED_STATUSES = ("Cancelled", "Departed", "Arrived")
FLIGHT_STATUSES = ("On Time", "Delayed", "Cancelled", "Departed", "Arrived")
PAYMENT_METHODS = ("Credit Card", "Debit Card")
MAX_BAGS_PER_TICKET = 2
MAX_BAG_WEIGHT_LB = 100
OVERWEIGHT_LB = 50
TABLES = ["airport", "airplane", "seat", "employee", "flight",
          "customer", "booking", "payment", "ticket", "baggage"]


# ---------------------------------------------------------------------------
# Error handling
# ---------------------------------------------------------------------------
class ApiError(Exception):
    """Raised by a route when a request breaks a rule. Becomes a JSON error message."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.message = message
        self.status = status


@app.errorhandler(ApiError)
def handle_api_error(err):
    rollback_db()
    return jsonify({"error": err.message}), err.status


# MySQL error numbers -> (HTTP status, message). These are the "safety net":
# the backend checks the rules first, but if something still gets through,
# the database constraints and triggers stop it and we report it cleanly.
MYSQL_ERRORS = {
    1062: (409, "Duplicate value (UNIQUE / PRIMARY KEY constraint)"),
    1452: (400, "Referenced record does not exist (FOREIGN KEY constraint)"),
    3819: (400, "Value not allowed (CHECK constraint)"),
    1045: (500, "MySQL login failed - check DB_USER and DB_PASSWORD in backend/.env"),
    1049: (500, "Database airline_db not found - run the SQL setup scripts first"),
    2003: (500, "Cannot connect to MySQL - is the MySQL server running?"),
}


@app.errorhandler(mysql.connector.Error)
def handle_mysql_error(err):
    rollback_db()
    if err.errno == 1644:      # SIGNAL SQLSTATE '45000' raised by one of Carly's triggers
        return jsonify({"error": err.msg}), 400
    status, message = MYSQL_ERRORS.get(err.errno, (500, "Database error"))
    return jsonify({"error": f"{message}: {err.msg}"}), status


@app.errorhandler(404)
def handle_not_found(err):
    return jsonify({"error": "Route not found"}), 404


@app.errorhandler(405)
def handle_wrong_method(err):
    return jsonify({"error": "HTTP method not allowed on this route"}), 405


# ---------------------------------------------------------------------------
# Input checking helpers
# ---------------------------------------------------------------------------
def get_body():
    body = request.get_json(silent=True)
    return body if isinstance(body, dict) else {}


def is_blank(value):
    return value is None or str(value).strip() == ""


def require_fields(data, fields):
    missing = [f for f in fields if is_blank(data.get(f))]
    if missing:
        raise ApiError("Missing required field(s): " + ", ".join(missing))


def get_text(data, field, max_len):
    value = "" if data.get(field) is None else str(data.get(field)).strip()
    if len(value) > max_len:
        raise ApiError(f"{field} can be at most {max_len} characters")
    return value


def to_int(value, field):
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ApiError(f"{field} must be a whole number")


def parse_date(text, field):
    try:
        return datetime.strptime(str(text).strip(), "%Y-%m-%d").date()
    except ValueError:
        raise ApiError(f"{field} must be a date in YYYY-MM-DD format")


def parse_datetime(text, field):
    text = str(text).strip().replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            pass
    raise ApiError(f"{field} must look like YYYY-MM-DD HH:MM (UTC)")


def sql_time(dt):
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def utc_now():
    # All times are stored in UTC (report assumption 2)
    return sql_time(datetime.now(timezone.utc))


def require_employee(employee_id, role, action):
    """Make sure the employee exists and has the right job for this action."""
    emp_id = to_int(employee_id, "employee_id")
    emp = query_one("SELECT employee_id, first_name, last_name, role FROM employee WHERE employee_id = %s",
                    (emp_id,))
    if emp is None:
        raise ApiError(f"Employee #{emp_id} does not exist", 404)
    if emp["role"] != role:
        raise ApiError(f"{emp['first_name']} {emp['last_name']} is a {emp['role']}. "
                       f"Only a {role} can {action}.", 403)
    return emp


def ticket_price(base_price, seat_class):
    price = Decimal(str(base_price))
    if seat_class == "First":
        price = price * FIRST_CLASS_MULTIPLIER
    return price.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def new_confirmation_code(cur):
    """Random 6-character code like 6VPU42 that is not already used."""
    chars = string.ascii_uppercase + string.digits
    while True:
        code = "".join(secrets.choice(chars) for _ in range(6))
        cur.execute("SELECT booking_id FROM booking WHERE confirmation_code = %s", (code,))
        if cur.fetchone() is None:
            return code


# ---------------------------------------------------------------------------
# Frontend
# ---------------------------------------------------------------------------
@app.route("/")
def index():
    return send_from_directory(FRONTEND_DIR, "index.html")


# ---------------------------------------------------------------------------
# Lookup data for dropdowns
# ---------------------------------------------------------------------------
@app.route("/api/airports", methods=["GET"])
def list_airports():
    return jsonify(query_all("SELECT airport_code, name, city, country FROM airport ORDER BY airport_code"))


@app.route("/api/employees", methods=["GET"])
def list_employees():
    # password_hash is never sent to the browser
    return jsonify(query_all("""
        SELECT employee_id, first_name, last_name, role, email, hire_date
        FROM employee ORDER BY employee_id"""))


# ---------------------------------------------------------------------------
# CUSTOMER: search / browse flights and view seats
# ---------------------------------------------------------------------------
@app.route("/api/flights", methods=["GET"])
def search_flights():
    origin = request.args.get("origin", "").strip().upper()
    destination = request.args.get("destination", "").strip().upper()
    day = request.args.get("date", "").strip()

    if origin and origin == destination:
        raise ApiError("Departure and arrival airports must be different")

    sql = """
        SELECT f.flight_id, f.flight_number, f.origin_code, f.destination_code, f.airplane_id,
               f.departure_time, f.arrival_time, f.status, f.departure_gate, f.arrival_gate,
               f.base_price, f.updated_by,
               COALESCE(fa.total_seats, 0)     AS total_seats,
               COALESCE(fa.seats_available, 0) AS seats_available
        FROM flight f
        LEFT JOIN flight_availability fa ON fa.flight_id = f.flight_id
        WHERE 1 = 1"""
    params = []
    if origin:
        sql += " AND f.origin_code = %s"
        params.append(origin)
    if destination:
        sql += " AND f.destination_code = %s"
        params.append(destination)
    if day:
        start = parse_date(day, "date")
        # A range on departure_time (instead of DATE(departure_time) = ...) lets MySQL use idx_flight_search
        sql += " AND f.departure_time >= %s AND f.departure_time < %s"
        params += [f"{start} 00:00:00", f"{start + timedelta(days=1)} 00:00:00"]
    sql += " ORDER BY f.departure_time"
    return jsonify(query_all(sql, tuple(params)))


@app.route("/api/flights/<int:flight_id>/seats", methods=["GET"])
def flight_seats(flight_id):
    flight = query_one("SELECT flight_id, base_price FROM flight WHERE flight_id = %s", (flight_id,))
    if flight is None:
        raise ApiError(f"Flight #{flight_id} does not exist", 404)
    seats = query_all("""
        SELECT s.seat_id, s.seat_number, s.seat_class,
               CASE WHEN t.ticket_id IS NULL THEN 0 ELSE 1 END AS taken
        FROM flight f
        JOIN seat s        ON s.airplane_id = f.airplane_id
        LEFT JOIN ticket t ON t.flight_id = f.flight_id AND t.seat_id = s.seat_id
        WHERE f.flight_id = %s
        ORDER BY s.seat_id""", (flight_id,))
    for seat in seats:
        seat["taken"] = bool(seat["taken"])
        seat["price"] = float(ticket_price(flight["base_price"], seat["seat_class"]))
    return jsonify(seats)


# ---------------------------------------------------------------------------
# CUSTOMER: book a ticket and pay (one transaction)
# ---------------------------------------------------------------------------
@app.route("/api/bookings", methods=["POST"])
def create_booking():
    data = get_body()
    require_fields(data, ["flight_id", "seat_id", "first_name", "last_name", "dob", "email", "payment_method"])
    flight_id = to_int(data["flight_id"], "flight_id")
    seat_id = to_int(data["seat_id"], "seat_id")
    first_name = get_text(data, "first_name", 50)
    last_name = get_text(data, "last_name", 50)
    email = get_text(data, "email", 100).lower()
    method = get_text(data, "payment_method", 12)
    code = get_text(data, "confirmation_code", 6).upper()
    dob = parse_date(data["dob"], "dob")

    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise ApiError("Please enter a valid email address")
    if dob > date.today():
        raise ApiError("Date of birth cannot be in the future")
    if method not in PAYMENT_METHODS:
        raise ApiError("Payment method must be Credit Card or Debit Card")

    db = get_db()
    cur = get_cursor()

    # 1) Lock this flight's row. If two people book the same flight at the same moment,
    #    the second request waits here until the first one commits, so they can't both get the last seat.
    cur.execute("""SELECT flight_id, flight_number, airplane_id, status, base_price
                   FROM flight WHERE flight_id = %s FOR UPDATE""", (flight_id,))
    flight = cur.fetchone()
    if flight is None:
        raise ApiError(f"Flight #{flight_id} does not exist", 404)
    fnum = flight["flight_number"]
    if flight["status"] in CLOSED_STATUSES:
        raise ApiError(f"Flight {fnum} is {flight['status']} and can no longer be booked")

    # 2) No overbooking
    cur.execute("SELECT seats_available FROM flight_availability WHERE flight_id = %s", (flight_id,))
    availability = cur.fetchone()
    if availability is None or availability["seats_available"] <= 0:
        raise ApiError(f"Flight {fnum} is full. Overbooking is not allowed.", 409)

    # 3) The seat must be on the airplane flying this flight (same rule as trg_ticket_seat_matches_plane)
    cur.execute("SELECT seat_id, airplane_id, seat_number, seat_class FROM seat WHERE seat_id = %s", (seat_id,))
    seat = cur.fetchone()
    if seat is None or seat["airplane_id"] != flight["airplane_id"]:
        raise ApiError("Seat does not belong to the airplane assigned to this flight")

    # 4) No double seat assignment (same rule as UNIQUE (flight_id, seat_id))
    cur.execute("SELECT ticket_id FROM ticket WHERE flight_id = %s AND seat_id = %s", (flight_id, seat_id))
    if cur.fetchone():
        raise ApiError(f"Seat {seat['seat_number']} is already taken on flight {fnum}", 409)

    # 5) One ticket per person on a flight
    cur.execute("""SELECT ticket_id FROM ticket
                   WHERE flight_id = %s AND passenger_first_name = %s
                     AND passenger_last_name = %s AND passenger_dob = %s""",
                (flight_id, first_name, last_name, dob.isoformat()))
    if cur.fetchone():
        raise ApiError(f"{first_name} {last_name} already has a ticket on flight {fnum}", 409)

    # 6) Find the customer by email, or create a new customer account
    cur.execute("SELECT customer_id FROM customer WHERE email = %s", (email,))
    customer = cur.fetchone()
    if customer:
        customer_id = customer["customer_id"]
    else:
        # Guest checkout: the booking form has no password box, so a random password is hashed and stored
        temp_hash = generate_password_hash(secrets.token_hex(8), method="pbkdf2:sha256")
        cur.execute("""INSERT INTO customer (first_name, last_name, email, phone, date_of_birth, password_hash)
                       VALUES (%s, %s, %s, NULL, %s, %s)""",
                    (first_name, last_name, email, dob.isoformat(), temp_hash))
        customer_id = cur.lastrowid

    # 7) Add to an existing booking (group / family travel) or start a new booking
    if code:
        cur.execute("SELECT booking_id, customer_id FROM booking WHERE confirmation_code = %s", (code,))
        booking = cur.fetchone()
        if booking is None:
            raise ApiError(f"No booking found with confirmation code {code}", 404)
        if booking["customer_id"] != customer_id:
            raise ApiError(f"Confirmation code {code} was booked with a different email address", 403)
        booking_id = booking["booking_id"]
    else:
        code = new_confirmation_code(cur)
        cur.execute("INSERT INTO booking (confirmation_code, customer_id, booking_time) VALUES (%s, %s, %s)",
                    (code, customer_id, utc_now()))
        booking_id = cur.lastrowid

    # 8) Ticket + instant payment (report assumption 6)
    price = ticket_price(flight["base_price"], seat["seat_class"])
    cur.execute("""INSERT INTO ticket (booking_id, flight_id, seat_id, passenger_first_name,
                                       passenger_last_name, passenger_dob, price_paid)
                   VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                (booking_id, flight_id, seat_id, first_name, last_name, dob.isoformat(), price))
    ticket_id = cur.lastrowid
    cur.execute("INSERT INTO payment (booking_id, amount, method, payment_time) VALUES (%s, %s, %s, %s)",
                (booking_id, price, method, utc_now()))

    db.commit()   # customer, booking, ticket and payment are saved together, or not at all
    return jsonify({
        "message": f"Payment approved via {method}! Ticket #{ticket_id} issued for seat "
                   f"{seat['seat_number']} ({seat['seat_class']}) under confirmation code {code}. "
                   f"Charged ${price:.2f}.",
        "confirmation_code": code,
        "booking_id": booking_id,
        "ticket_id": ticket_id,
        "seat_number": seat["seat_number"],
        "seat_class": seat["seat_class"],
        "price_paid": float(price),
    }), 201


@app.route("/api/bookings/<code>", methods=["GET"])
def get_booking(code):
    code = code.strip().upper()
    if not re.fullmatch(r"[A-Z0-9]{6}", code):
        raise ApiError("Confirmation code must be 6 letters or numbers")
    booking = query_one("""
        SELECT b.booking_id, b.confirmation_code, b.booking_time,
               c.first_name, c.last_name, c.email
        FROM booking b
        JOIN customer c ON c.customer_id = b.customer_id
        WHERE b.confirmation_code = %s""", (code,))
    if booking is None:
        raise ApiError(f'No booking found for confirmation code "{code}"', 404)

    booking["tickets"] = query_all("""
        SELECT t.ticket_id, t.passenger_first_name, t.passenger_last_name, t.price_paid,
               t.check_in_time, t.checked_in_by,
               f.flight_number, f.origin_code, f.destination_code, f.departure_time,
               f.status, f.departure_gate, s.seat_number, s.seat_class
        FROM ticket t
        JOIN flight f ON f.flight_id = t.flight_id
        JOIN seat s   ON s.seat_id = t.seat_id
        WHERE t.booking_id = %s
        ORDER BY t.ticket_id""", (booking["booking_id"],))
    booking["payments"] = query_all("""
        SELECT payment_id, amount, method, payment_time
        FROM payment WHERE booking_id = %s ORDER BY payment_id""", (booking["booking_id"],))
    booking["total_paid"] = round(sum(p["amount"] for p in booking["payments"]), 2)
    return jsonify(booking)


# ---------------------------------------------------------------------------
# CHECK-IN AGENT: find reservation and check passengers in
# ---------------------------------------------------------------------------
@app.route("/api/checkin/search", methods=["GET"])
def checkin_search():
    q = request.args.get("q", "").strip()
    if not q:
        raise ApiError("Enter a confirmation code or a passenger last name")
    return jsonify(query_all("""
        SELECT t.ticket_id, b.confirmation_code, t.passenger_first_name, t.passenger_last_name,
               t.check_in_time, t.checked_in_by, f.flight_number, f.departure_time, f.status,
               s.seat_number, s.seat_class,
               (SELECT COUNT(*) FROM baggage bg WHERE bg.ticket_id = t.ticket_id) AS bags
        FROM ticket t
        JOIN booking b ON b.booking_id = t.booking_id
        JOIN flight f  ON f.flight_id = t.flight_id
        JOIN seat s    ON s.seat_id = t.seat_id
        WHERE b.confirmation_code = %s OR t.passenger_last_name = %s
        ORDER BY f.departure_time, t.ticket_id""", (q.upper(), q)))


@app.route("/api/tickets/<int:ticket_id>/checkin", methods=["POST"])
def check_in(ticket_id):
    data = get_body()
    require_fields(data, ["employee_id"])
    agent = require_employee(data["employee_id"], "Check-in Agent", "check in passengers")

    db = get_db()
    cur = get_cursor()
    cur.execute("""SELECT t.ticket_id, t.passenger_first_name, t.passenger_last_name, t.check_in_time,
                          f.flight_number, f.status
                   FROM ticket t
                   JOIN flight f ON f.flight_id = t.flight_id
                   WHERE t.ticket_id = %s FOR UPDATE""", (ticket_id,))
    ticket = cur.fetchone()
    if ticket is None:
        raise ApiError(f"Ticket #{ticket_id} does not exist", 404)
    name = f"{ticket['passenger_first_name']} {ticket['passenger_last_name']}"
    if ticket["check_in_time"] is not None:
        raise ApiError(f"{name} is already checked in (at {ticket['check_in_time']:%Y-%m-%d %H:%M} UTC)", 409)
    if ticket["status"] == "Cancelled":
        raise ApiError(f"Flight {ticket['flight_number']} is cancelled, so {name} cannot be checked in")
    if ticket["status"] in ("Departed", "Arrived"):
        raise ApiError(f"Flight {ticket['flight_number']} has already {ticket['status'].lower()}")

    now = utc_now()
    # "AND check_in_time IS NULL" makes sure a passenger is never checked in twice
    cur.execute("""UPDATE ticket SET check_in_time = %s, checked_in_by = %s
                   WHERE ticket_id = %s AND check_in_time IS NULL""",
                (now, agent["employee_id"], ticket_id))
    db.commit()
    return jsonify({
        "message": f"{name} (Ticket #{ticket_id}) checked in by {agent['first_name']} "
                   f"{agent['last_name']} (Agent #{agent['employee_id']})",
        "ticket_id": ticket_id,
        "check_in_time": now[:16],
    })


# ---------------------------------------------------------------------------
# CHECK-IN AGENT: checked baggage
# ---------------------------------------------------------------------------
@app.route("/api/baggage", methods=["GET"])
def recent_baggage():
    bags = query_all("""
        SELECT b.bag_id, b.tag_number, b.ticket_id, b.weight_lb, b.handled_by,
               CASE WHEN b.weight_lb > %s THEN 1 ELSE 0 END AS overweight
        FROM baggage b
        ORDER BY b.bag_id DESC
        LIMIT 15""", (OVERWEIGHT_LB,))
    for bag in bags:
        bag["overweight"] = bool(bag["overweight"])
    return jsonify(bags)


@app.route("/api/baggage", methods=["POST"])
def add_bag():
    data = get_body()
    require_fields(data, ["ticket_id", "weight_lb", "employee_id"])
    agent = require_employee(data["employee_id"], "Check-in Agent", "check bags")
    ticket_id = to_int(data["ticket_id"], "ticket_id")
    try:
        weight = round(float(data["weight_lb"]), 2)
    except (TypeError, ValueError):
        raise ApiError("Bag weight must be a number")
    if not math.isfinite(weight) or weight <= 0 or weight > MAX_BAG_WEIGHT_LB:
        raise ApiError(f"Bag weight must be more than 0 and at most {MAX_BAG_WEIGHT_LB} lbs")

    db = get_db()
    cur = get_cursor()
    # Lock the ticket row so two agents can't both add a bag and go over the 2-bag limit
    cur.execute("""SELECT t.ticket_id, t.check_in_time, f.flight_number, f.status
                   FROM ticket t
                   JOIN flight f ON f.flight_id = t.flight_id
                   WHERE t.ticket_id = %s FOR UPDATE""", (ticket_id,))
    ticket = cur.fetchone()
    if ticket is None:
        raise ApiError(f"Ticket #{ticket_id} does not exist", 404)
    if ticket["check_in_time"] is None:
        raise ApiError("Passenger must be checked in before bags are accepted")
    if ticket["status"] in CLOSED_STATUSES:
        raise ApiError(f"Flight {ticket['flight_number']} is {ticket['status']}, so bags can no longer be added")

    cur.execute("SELECT COUNT(*) AS bags FROM baggage WHERE ticket_id = %s", (ticket_id,))
    bag_count = cur.fetchone()["bags"]
    if bag_count >= MAX_BAGS_PER_TICKET:
        raise ApiError(f"Maximum of {MAX_BAGS_PER_TICKET} checked bags per ticket "
                       f"(Ticket #{ticket_id} already has {bag_count})", 409)

    # tag_number is NOT NULL and UNIQUE, so save a temporary tag first, then replace it
    # with "BG" + the new bag_id padded to 8 digits (same format as the sample data, e.g. BG00000011)
    cur.execute("INSERT INTO baggage (ticket_id, tag_number, weight_lb, handled_by) VALUES (%s, %s, %s, %s)",
                (ticket_id, "TMP" + secrets.token_hex(3).upper(), weight, agent["employee_id"]))
    bag_id = cur.lastrowid
    tag_number = f"BG{bag_id:08d}"
    cur.execute("UPDATE baggage SET tag_number = %s WHERE bag_id = %s", (tag_number, bag_id))
    db.commit()

    overweight = weight > OVERWEIGHT_LB
    return jsonify({
        "message": f"Bag tag {tag_number} printed ({weight:.1f} lbs). "
                   + ("OVERWEIGHT (over 50 lbs) - overweight fee applies." if overweight else "Standard weight."),
        "bag_id": bag_id,
        "tag_number": tag_number,
        "weight_lb": weight,
        "overweight": overweight,
        "bags_on_ticket": bag_count + 1,
    }), 201


# ---------------------------------------------------------------------------
# DISPATCHER: update gates, departure time and status
# ---------------------------------------------------------------------------
@app.route("/api/flights/<int:flight_id>", methods=["PUT"])
def update_flight(flight_id):
    data = get_body()
    require_fields(data, ["employee_id", "departure_time", "status"])
    dispatcher = require_employee(data["employee_id"], "Dispatcher", "update flights")
    status = get_text(data, "status", 12)
    if status not in FLIGHT_STATUSES:
        raise ApiError("Status must be one of: " + ", ".join(FLIGHT_STATUSES))
    departure_gate = get_text(data, "departure_gate", 5).upper() or None
    arrival_gate = get_text(data, "arrival_gate", 5).upper() or None
    new_departure = parse_datetime(data["departure_time"], "departure_time")

    db = get_db()
    cur = get_cursor()
    cur.execute("""SELECT flight_id, flight_number, airplane_id, departure_time, arrival_time, status
                   FROM flight WHERE flight_id = %s FOR UPDATE""", (flight_id,))
    flight = cur.fetchone()
    if flight is None:
        raise ApiError(f"Flight #{flight_id} does not exist", 404)
    fnum = flight["flight_number"]
    if flight["status"] == "Arrived":
        raise ApiError(f"Flight {fnum} has already arrived and can no longer be changed")

    # Keep the same flight length: move the arrival by the same amount as the departure
    new_arrival = new_departure + (flight["arrival_time"] - flight["departure_time"])

    note = ""
    if new_departure > flight["departure_time"] and status == "On Time":
        status = "Delayed"
        note = " Status set to Delayed because the departure time moved later."

    # The same airplane can't be scheduled on two flights that overlap in time
    if status != "Cancelled":
        cur.execute("""SELECT flight_number, departure_time FROM flight
                       WHERE airplane_id = %s AND flight_id <> %s AND status <> 'Cancelled'
                         AND departure_time < %s AND arrival_time > %s""",
                    (flight["airplane_id"], flight_id, sql_time(new_arrival), sql_time(new_departure)))
        conflict = cur.fetchone()
        if conflict:
            raise ApiError(f"This airplane is already flying {conflict['flight_number']} at that time "
                           f"(departs {conflict['departure_time']:%Y-%m-%d %H:%M} UTC). "
                           f"Choose a different departure time.", 409)

    cur.execute("""UPDATE flight
                   SET departure_gate = %s, arrival_gate = %s, departure_time = %s,
                       arrival_time = %s, status = %s, updated_by = %s
                   WHERE flight_id = %s""",
                (departure_gate, arrival_gate, sql_time(new_departure), sql_time(new_arrival),
                 status, dispatcher["employee_id"], flight_id))
    db.commit()
    return jsonify({
        "message": f"Flight {fnum} updated by Dispatcher #{dispatcher['employee_id']}: "
                   f"Gates {departure_gate or '-'}/{arrival_gate or '-'}, departs "
                   f"{new_departure:%Y-%m-%d %H:%M} and arrives {new_arrival:%Y-%m-%d %H:%M} UTC, "
                   f"Status: {status}.{note}",
        "flight_id": flight_id,
        "status": status,
        "departure_time": new_departure.strftime("%Y-%m-%d %H:%M"),
        "arrival_time": new_arrival.strftime("%Y-%m-%d %H:%M"),
    })


# ---------------------------------------------------------------------------
# ADMIN: add a new airport
# ---------------------------------------------------------------------------
@app.route("/api/airports", methods=["POST"])
def add_airport():
    data = get_body()
    require_fields(data, ["airport_code", "name", "city", "country"])
    code = get_text(data, "airport_code", 3).upper()
    name = get_text(data, "name", 100)
    city = get_text(data, "city", 60)
    country = get_text(data, "country", 60)
    if not re.fullmatch(r"[A-Z]{3}", code):
        raise ApiError("Airport code must be exactly 3 letters (e.g. BOS)")
    if query_one("SELECT airport_code FROM airport WHERE airport_code = %s", (code,)):
        raise ApiError(f"Airport code {code} already exists in the airport table", 409)

    cur = get_cursor()
    cur.execute("INSERT INTO airport (airport_code, name, city, country) VALUES (%s, %s, %s, %s)",
                (code, name, city, country))
    get_db().commit()
    return jsonify({"message": f"Airport {code} ({city}, {country}) added to airport table.",
                    "airport_code": code}), 201


# ---------------------------------------------------------------------------
# REPORTS (GROUP BY / aggregation) and table row counts
# ---------------------------------------------------------------------------
@app.route("/api/reports", methods=["GET"])
def list_reports():
    return jsonify([{"key": key, "title": r["title"]} for key, r in REPORTS.items()])


@app.route("/api/reports/<key>", methods=["GET"])
def run_report(key):
    report = REPORTS.get(key)
    if report is None:
        raise ApiError(f"Report '{key}' does not exist", 404)
    return jsonify({"key": key, "title": report["title"], "sql": report["sql"].strip(),
                    "rows": query_all(report["sql"])})


@app.route("/api/tables", methods=["GET"])
def table_counts():
    # Table names come from the fixed TABLES list above, never from the user
    return jsonify([{"table": t, "rows": query_one(f"SELECT COUNT(*) AS n FROM {t}")["n"]} for t in TABLES])


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8000"))
    print(f"Airline DBMS running at http://127.0.0.1:{port}  (press Ctrl+C to stop)")
    app.run(host="127.0.0.1", port=port, debug=True)
