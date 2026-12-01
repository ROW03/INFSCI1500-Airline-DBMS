"""
Backend tests for the Airline DBMS (Person 2: Avishi)

Run from the backend folder on a FRESHLY LOADED database (Carly's sample data):
    python3 test_api.py

Flask's test client sends real requests to every API route, and every request
runs against the real MySQL database. The tests add bookings, bags, etc., so
reload the database afterward (see README) before doing the demo.
"""
from app import app

client = app.test_client()
results = []


def check(test_id, description, response, expected_status, condition=None):
    """Compare the response to what we expect and print PASS / FAIL."""
    body = response.get_json(silent=True)
    passed = response.status_code == expected_status
    if passed and condition is not None:
        try:
            passed = bool(condition(body))
        except Exception:
            passed = False
    results.append(passed)
    print(f"{'PASS' if passed else 'FAIL'}  {test_id:<4} {description}")
    if not passed:
        print(f"            expected HTTP {expected_status}, got {response.status_code}: {body}")
    elif isinstance(body, dict) and "error" in body:
        print(f"            message shown: {body['error']}")
    return body


def book(flight_id, seat_id, first, last, dob, email, method="Credit Card", code=""):
    return client.post("/api/bookings", json={
        "flight_id": flight_id, "seat_id": seat_id, "first_name": first, "last_name": last,
        "dob": dob, "email": email, "payment_method": method, "confirmation_code": code})


def table_rows(name):
    counts = client.get("/api/tables").get_json()
    return next(t["rows"] for t in counts if t["table"] == name)


# ------------------------------------------------------------------
print("\n=== 1. Customer browsing and search ===")
check("T01", "List airports for the dropdowns (8 sample airports)",
      client.get("/api/airports"), 200, lambda b: len(b) == 8)
check("T02", "Browse all flights with no filters (16 flights)",
      client.get("/api/flights"), 200, lambda b: len(b) == 16)
check("T03", "Search ATL -> LAX on 2026-12-05 returns only AL101 with 21 seats left",
      client.get("/api/flights?origin=ATL&destination=LAX&date=2026-12-05"), 200,
      lambda b: len(b) == 1 and b[0]["flight_number"] == "AL101" and b[0]["seats_available"] == 21)
check("T04", "Browse by date only: 4 flights leave on 2026-12-05",
      client.get("/api/flights?date=2026-12-05"), 200, lambda b: len(b) == 4)
check("T05", "Seat list for AL101 shows 24 seats, 3 already taken",
      client.get("/api/flights/1/seats"), 200,
      lambda b: len(b) == 24 and sum(s["taken"] for s in b) == 3)
check("E01", "Search with the same departure and arrival airport",
      client.get("/api/flights?origin=ATL&destination=ATL"), 400)
check("E02", "Search with a badly formatted date",
      client.get("/api/flights?date=12/05/2026"), 400)
check("E03", "Seat list for a flight that does not exist",
      client.get("/api/flights/999/seats"), 404)

# ------------------------------------------------------------------
print("\n=== 2. Booking and payment (update transactions) ===")
b1 = check("T06", "Book Economy seat 3A on AL101 for a new customer (charged base price $289)",
           book(1, 9, "Jordan", "Brooks", "1990-05-21", "jordan.brooks@example.com"), 201,
           lambda b: b["price_paid"] == 289.0 and len(b["confirmation_code"]) == 6)
code = b1["confirmation_code"] if b1 else "XXXXXX"
b2 = check("T07", "Add a family member in First class seat 1A using the same confirmation code ($462.40)",
           book(1, 1, "Maya", "Brooks", "2012-03-03", "jordan.brooks@example.com", "Debit Card", code), 201,
           lambda b: b["confirmation_code"] == code and b["price_paid"] == 462.4)
check("T08", "Look up the booking: 2 tickets and 2 payments totaling $751.40",
      client.get(f"/api/bookings/{code}"), 200,
      lambda b: len(b["tickets"]) == 2 and len(b["payments"]) == 2 and b["total_paid"] == 751.4)
check("T09", "Seats left on AL101 drops from 21 to 19",
      client.get("/api/flights?origin=ATL&destination=LAX&date=2026-12-05"), 200,
      lambda b: b[0]["seats_available"] == 19)
check("E04", "Book a seat that is already sold (double seat assignment)",
      book(1, 17, "Test", "Person", "2000-01-01", "test.person@example.com"), 409)
check("E05", "Book a seat that belongs to a different airplane",
      book(1, 25, "Test", "Person", "2000-01-01", "test.person@example.com"), 400)
check("E06", "Book a seat on a cancelled flight (AL203)",
      book(10, 25, "Test", "Person", "2000-01-01", "test.person@example.com"), 400)
check("E07", "Book a flight that does not exist",
      book(999, 1, "Test", "Person", "2000-01-01", "test.person@example.com"), 404)
check("E08", "Book the same passenger twice on the same flight",
      book(1, 10, "Jordan", "Brooks", "1990-05-21", "jordan.brooks@example.com"), 409)
customers_before = table_rows("customer")
check("E09", "Use someone else's confirmation code with a new email",
      book(1, 11, "New", "Person", "1999-09-09", "new.person@example.com", code="6VPU42"), 403)
check("E10", "Rollback: the new customer row from E09 was NOT saved",
      client.get("/api/tables"), 200, lambda b: table_rows("customer") == customers_before)
check("E11", "Use a confirmation code that does not exist",
      book(1, 11, "Leo", "Brooks", "2015-01-01", "jordan.brooks@example.com", code="ZZZZZ9"), 404)
check("E12", "Leave the email field empty",
      book(1, 11, "Test", "Person", "2000-01-01", ""), 400)
check("E13", "Enter an invalid email address",
      book(1, 11, "Test", "Person", "2000-01-01", "not-an-email"), 400)
check("E14", "Enter a date of birth in the future",
      book(1, 11, "Test", "Person", "2030-01-01", "test.person@example.com"), 400)
check("E15", "Pay with a method that is not allowed (Cash)",
      book(1, 11, "Test", "Person", "2000-01-01", "test.person@example.com", "Cash"), 400)
check("E16", "Look up a confirmation code that does not exist",
      client.get("/api/bookings/QQQQQ1"), 404)

# Fill every seat on AL202 (flight 4, 24 seats, none sold yet) to test overbooking
fill_ok = all(book(4, seat, "Fill", f"Passenger{seat}", "2000-01-01", "group.fill@example.com").status_code == 201
              for seat in range(25, 49))
results.append(fill_ok)
print(f"{'PASS' if fill_ok else 'FAIL'}  T10  Sell all 24 seats on AL202")
check("T11", "AL202 now shows 0 seats left",
      client.get("/api/flights?origin=JFK&destination=ORD&date=2026-12-05"), 200,
      lambda b: b[0]["seats_available"] == 0)
check("E17", "Try to book one more ticket on the full flight (overbooking)",
      book(4, 25, "Extra", "Person", "2000-01-01", "extra.person@example.com"), 409)

# ------------------------------------------------------------------
print("\n=== 3. Passenger check-in ===")
tickets = client.get(f"/api/bookings/{code}").get_json()["tickets"]
jordan_ticket = tickets[0]["ticket_id"]
maya_ticket = tickets[1]["ticket_id"]
check("T12", "Agent finds the reservation by confirmation code",
      client.get(f"/api/checkin/search?q={code}"), 200, lambda b: len(b) == 2)
check("T13", "Agent finds the reservation by last name (not case sensitive)",
      client.get("/api/checkin/search?q=brooks"), 200, lambda b: len(b) == 2)
check("T14", "Agent James Walker checks in Jordan Brooks",
      client.post(f"/api/tickets/{jordan_ticket}/checkin", json={"employee_id": 4}), 200)
check("E18", "Check in the same passenger a second time",
      client.post(f"/api/tickets/{jordan_ticket}/checkin", json={"employee_id": 4}), 409)
check("E19", "A dispatcher (not a check-in agent) tries to check someone in",
      client.post(f"/api/tickets/{maya_ticket}/checkin", json={"employee_id": 2}), 403)
check("E20", "Check in a passenger whose flight is cancelled (ticket 1 on AL203)",
      client.post("/api/tickets/1/checkin", json={"employee_id": 4}), 400)
check("E21", "Check in a ticket that does not exist",
      client.post("/api/tickets/9999/checkin", json={"employee_id": 4}), 404)

# ------------------------------------------------------------------
print("\n=== 4. Checked baggage ===")
check("E22", "Add a bag for a passenger who is not checked in yet (Maya)",
      client.post("/api/baggage", json={"ticket_id": maya_ticket, "weight_lb": 30, "employee_id": 4}), 400)
check("T15", "Add a 40.5 lb bag for Jordan (standard weight, tag printed)",
      client.post("/api/baggage", json={"ticket_id": jordan_ticket, "weight_lb": 40.5, "employee_id": 4}), 201,
      lambda b: b["tag_number"].startswith("BG") and len(b["tag_number"]) == 10 and not b["overweight"])
bag2 = check("T16", "Add a 55 lb second bag (accepted but flagged overweight)",
             client.post("/api/baggage", json={"ticket_id": jordan_ticket, "weight_lb": 55, "employee_id": 4}),
             201, lambda b: b["overweight"] and b["bags_on_ticket"] == 2)
check("E23", "Add a third bag to the same ticket",
      client.post("/api/baggage", json={"ticket_id": jordan_ticket, "weight_lb": 20, "employee_id": 4}), 409)
check("E24", "Bag weight over the 100 lb limit (120 lb)",
      client.post("/api/baggage", json={"ticket_id": 18, "weight_lb": 120, "employee_id": 4}), 400)
check("E25", "Bag weight of 0 lb",
      client.post("/api/baggage", json={"ticket_id": 18, "weight_lb": 0, "employee_id": 4}), 400)
check("E26", "Bag weight that is not a number",
      client.post("/api/baggage", json={"ticket_id": 18, "weight_lb": "heavy", "employee_id": 4}), 400)
check("E27", "Bag for a ticket that does not exist",
      client.post("/api/baggage", json={"ticket_id": 9999, "weight_lb": 20, "employee_id": 4}), 404)
check("E28", "A dispatcher tries to log a bag",
      client.post("/api/baggage", json={"ticket_id": 18, "weight_lb": 20, "employee_id": 2}), 403)
check("T17", "Edge case: a bag of exactly 100 lb is accepted (limit is 100 or less)",
      client.post("/api/baggage", json={"ticket_id": 18, "weight_lb": 100, "employee_id": 5}), 201,
      lambda b: b["overweight"])
check("T18", "Edge case: a bag of exactly 50 lb is NOT overweight (overweight means over 50)",
      client.post("/api/baggage", json={"ticket_id": 19, "weight_lb": 50, "employee_id": 5}), 201,
      lambda b: not b["overweight"])
check("T19", "Recent bag tags list is newest first and flags the 55 lb bag as overweight",
      client.get("/api/baggage"), 200,
      lambda b: b[0]["bag_id"] > b[1]["bag_id"]
      and any(x["tag_number"] == bag2["tag_number"] and x["overweight"] for x in b))

# ------------------------------------------------------------------
print("\n=== 5. Flight operations (dispatcher) and admin ===")
check("T20", "Dispatcher moves AL201 one hour later and changes the gate (status becomes Delayed)",
      client.put("/api/flights/3", json={"employee_id": 2, "departure_gate": "C5", "arrival_gate": "D2",
                                         "departure_time": "2026-12-05 16:00", "status": "On Time"}), 200,
      lambda b: b["status"] == "Delayed" and b["arrival_time"] == "2026-12-05 18:30")
check("E29", "Delay AL101 so it overlaps the same airplane's next flight (AL102)",
      client.put("/api/flights/1", json={"employee_id": 2, "departure_gate": "A12", "arrival_gate": "B4",
                                         "departure_time": "2026-12-05 16:00", "status": "Delayed"}), 409)
check("E30", "Change a flight that has already arrived (AL001)",
      client.put("/api/flights/15", json={"employee_id": 2, "departure_time": "2026-11-28 16:00",
                                          "status": "Delayed"}), 400)
check("E31", "A check-in agent tries to update a flight",
      client.put("/api/flights/3", json={"employee_id": 4, "departure_time": "2026-12-05 16:00",
                                         "status": "Delayed"}), 403)
check("E32", "Departure time in the wrong format",
      client.put("/api/flights/3", json={"employee_id": 2, "departure_time": "tomorrow 5pm",
                                         "status": "Delayed"}), 400)
check("E33", "Status that is not allowed (Late)",
      client.put("/api/flights/3", json={"employee_id": 2, "departure_time": "2026-12-05 16:00",
                                         "status": "Late"}), 400)
check("E34", "Gate name longer than 5 characters",
      client.put("/api/flights/3", json={"employee_id": 2, "departure_gate": "GATE12",
                                         "departure_time": "2026-12-05 16:00", "status": "Delayed"}), 400)
check("T21", "Dispatcher marks AL102 as Departed",
      client.put("/api/flights/2", json={"employee_id": 2, "departure_gate": "B6", "arrival_gate": "A9",
                                         "departure_time": "2026-12-05 19:00", "status": "Departed"}), 200,
      lambda b: b["status"] == "Departed")
check("E35", "Check in a passenger after the flight has departed (ticket 21 on AL102)",
      client.post("/api/tickets/21/checkin", json={"employee_id": 4}), 400)
check("T22", "Admin adds a new airport (BOS)",
      client.post("/api/airports", json={"airport_code": "bos", "name": "Boston Logan International",
                                         "city": "Boston", "country": "USA"}), 201)
check("E36", "Admin adds an airport code that already exists (ATL)",
      client.post("/api/airports", json={"airport_code": "ATL", "name": "Duplicate",
                                         "city": "Atlanta", "country": "USA"}), 409)
check("E37", "Airport code that is not 3 letters (B0S)",
      client.post("/api/airports", json={"airport_code": "B0S", "name": "Bad Code",
                                         "city": "Boston", "country": "USA"}), 400)

# ------------------------------------------------------------------
print("\n=== 6. Aggregation reports ===")


def al601_correct(body):
    row = next(r for r in body["rows"] if r["flight_number"] == "AL601")
    return (row["tickets_sold"] == 6 and abs(row["total_revenue"] - 1044) < 0.01
            and abs(row["total_baggage_lb"] - 385.9) < 0.01)


check("T23", "Flight summary for AL601: 6 tickets, $1044, 385.9 lb incl. T17/T18 bags (no double counting)",
      client.get("/api/reports/flight_summary"), 200, al601_correct)
report_keys = [r["key"] for r in client.get("/api/reports").get_json()]
all_ran = all(client.get(f"/api/reports/{k}").status_code == 200 for k in report_keys)
results.append(all_ran)
print(f"{'PASS' if all_ran else 'FAIL'}  T24  All {len(report_keys)} GROUP BY reports run without errors")
check("T25", "Row counts are returned for all 10 tables",
      client.get("/api/tables"), 200, lambda b: len(b) == 10)
check("E38", "Ask for a report that does not exist",
      client.get("/api/reports/c99"), 404)

# ------------------------------------------------------------------
print("\n=== 7. Database safety net (bad inserts sent straight to MySQL, skipping the backend checks) ===")
import mysql.connector
from app import handle_mysql_error
from db import get_cursor


def db_blocks(test_id, description, sql, expected_status):
    """The insert should be blocked by a constraint or trigger and turned into a clean error message.
    Nothing is committed, so even if an insert got through it would be rolled back."""
    with app.test_request_context():
        try:
            get_cursor().execute(sql)
            passed, message = False, "insert was NOT blocked"
        except mysql.connector.Error as err:
            response, status = handle_mysql_error(err)
            message = response.get_json()["error"]
            passed = status == expected_status
    results.append(passed)
    print(f"{'PASS' if passed else 'FAIL'}  {test_id:<4} {description}")
    print(f"            message shown: {message}")


db_blocks("E39", "Trigger trg_baggage_rules: bag for a passenger who is not checked in",
          "INSERT INTO baggage (ticket_id, tag_number, weight_lb, handled_by) VALUES (7, 'BGTEST0001', 20, 4)", 400)
db_blocks("E40", "UNIQUE (flight_id, seat_id): same seat sold twice on AL101",
          "INSERT INTO ticket (booking_id, flight_id, seat_id, passenger_first_name, passenger_last_name, "
          "passenger_dob, price_paid) VALUES (1, 1, 17, 'Test', 'Person', '2000-01-01', 289)", 409)
db_blocks("E41", "CHECK ck_baggage_weight: 120 lb bag",
          "INSERT INTO baggage (ticket_id, tag_number, weight_lb, handled_by) VALUES (6, 'BGTEST0002', 120, 4)", 400)
db_blocks("E42", "FOREIGN KEY fk_booking_customer: booking for a customer that does not exist",
          "INSERT INTO booking (confirmation_code, customer_id) VALUES ('BAD123', 9999)", 400)

# ------------------------------------------------------------------
print(f"\n{sum(results)} / {len(results)} tests passed")
print("Reminder: these tests changed the data. Reload the database before the demo (see README).")
