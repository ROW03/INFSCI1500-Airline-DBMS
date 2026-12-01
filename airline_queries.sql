-- A1. Search: Atlanta -> Los Angeles on 2026-12-05, only flights with open seats
SELECT f.flight_number, f.departure_time, f.arrival_time, f.base_price, fa.seats_available
FROM flight f
JOIN flight_availability fa ON fa.flight_id = f.flight_id
WHERE f.origin_code = 'ATL'
  AND f.destination_code = 'LAX'
  AND DATE(f.departure_time) = '2026-12-05'
  AND f.status <> 'Cancelled'
  AND fa.seats_available > 0
ORDER BY f.departure_time;

-- A2. Browse: everything leaving Atlanta from today onward, with city names
SELECT f.flight_number, o.city AS from_city, d.city AS to_city,
       f.departure_time, f.base_price, f.status
FROM flight f
JOIN airport o ON o.airport_code = f.origin_code
JOIN airport d ON d.airport_code = f.destination_code
WHERE f.origin_code = 'ATL'
  AND f.departure_time >= '2026-11-29'
  AND f.status <> 'Cancelled'
ORDER BY f.departure_time;

-- A3. Browse by budget: flights to any city under $175, cheapest first
SELECT f.flight_number, o.city AS from_city, d.city AS to_city,
       DATE(f.departure_time) AS flight_date, f.base_price
FROM flight f
JOIN airport o ON o.airport_code = f.origin_code
JOIN airport d ON d.airport_code = f.destination_code
WHERE f.base_price < 175 AND f.status <> 'Cancelled' AND f.departure_time >= '2026-11-29'
ORDER BY f.base_price;

-- A4. Flight status board (gate + on time / delayed / cancelled)
SELECT f.flight_number, f.origin_code, f.destination_code,
       f.departure_time, f.departure_gate, f.arrival_gate, f.status
FROM flight f
WHERE f.flight_number = 'AL103';

-- A5. Seat picker: free seats on flight 1
SELECT s.seat_number, s.seat_class
FROM flight f
JOIN seat s        ON s.airplane_id = f.airplane_id
LEFT JOIN ticket t ON t.flight_id = f.flight_id AND t.seat_id = s.seat_id
WHERE f.flight_id = 1 AND t.ticket_id IS NULL
ORDER BY s.seat_id;

-- A6. Check-in agent lookup: passenger last name + confirmation code
--     (replace the code with any value from the booking table)
SELECT t.ticket_id, t.passenger_first_name, t.passenger_last_name,
       f.flight_number, f.departure_time, s.seat_number,
       CASE WHEN t.check_in_time IS NULL THEN 'Not checked in' ELSE 'Checked in' END AS check_in_status
FROM booking b
JOIN ticket t ON t.booking_id = b.booking_id
JOIN flight f ON f.flight_id = t.flight_id
JOIN seat s   ON s.seat_id = t.seat_id
WHERE b.confirmation_code = (SELECT confirmation_code FROM booking WHERE booking_id = 1)
  AND t.passenger_last_name = (SELECT last_name FROM customer
                               WHERE customer_id = (SELECT customer_id FROM booking WHERE booking_id = 1));

-- ######################  PART B: UPDATE TRANSACTIONS  ######################

-- B1. New customer registers
INSERT INTO customer (first_name, last_name, email, phone, date_of_birth, password_hash)
VALUES ('Sam', 'Rivera', 'sam.rivera@example.com', '404-555-0199', '1990-05-21', 'demo-hash');

-- B2. Book + pay for a ticket (one transaction: all three inserts succeed or none do)
--     Flight 14 (ATL->LAX), seat 3B, fare = base price
START TRANSACTION;
INSERT INTO booking (confirmation_code, customer_id)
VALUES ('ZK4P9T', (SELECT customer_id FROM customer WHERE email = 'sam.rivera@example.com'));

INSERT INTO ticket (booking_id, flight_id, seat_id, passenger_first_name,
                    passenger_last_name, passenger_dob, price_paid)
VALUES ((SELECT booking_id FROM booking WHERE confirmation_code = 'ZK4P9T'),
        14,
        (SELECT seat_id FROM seat WHERE airplane_id = 1 AND seat_number = '3B'),
        'Sam', 'Rivera', '1990-05-21',
        (SELECT base_price FROM flight WHERE flight_id = 14));

INSERT INTO payment (booking_id, amount, method)
VALUES ((SELECT booking_id FROM booking WHERE confirmation_code = 'ZK4P9T'),
        (SELECT SUM(price_paid) FROM ticket
          WHERE booking_id = (SELECT booking_id FROM booking WHERE confirmation_code = 'ZK4P9T')),
        'Credit Card');
COMMIT;

-- B3. Agent checks the passenger in (agent 4 = James Walker)
UPDATE ticket
SET check_in_time = CURRENT_TIMESTAMP, checked_in_by = 4
WHERE booking_id = (SELECT booking_id FROM booking WHERE confirmation_code = 'ZK4P9T')
  AND passenger_last_name = 'Rivera'
  AND check_in_time IS NULL;

-- B4. Agent records two checked bags (tag number is what gets printed).
--     The 52.5 lb bag is over the 50 lb limit and shows up in report C5.
INSERT INTO baggage (ticket_id, tag_number, weight_lb, handled_by)
VALUES ((SELECT ticket_id FROM ticket
          WHERE booking_id = (SELECT booking_id FROM booking WHERE confirmation_code = 'ZK4P9T')),
        'BG90000001', 52.5, 4),
       ((SELECT ticket_id FROM ticket
          WHERE booking_id = (SELECT booking_id FROM booking WHERE confirmation_code = 'ZK4P9T')),
        'BG90000002', 31.0, 4);

-- B5. Dispatcher delays flight 1 by 90 minutes (dispatcher 2 = David Chen)
UPDATE flight
SET departure_time = '2026-12-05 14:30:00',
    arrival_time   = '2026-12-05 19:15:00',
    status         = 'Delayed',
    updated_by     = 2
WHERE flight_id = 1;

-- B6. Dispatcher changes the departure gate (dispatcher 3 = Priya Patel)
UPDATE flight SET departure_gate = 'B7', updated_by = 3 WHERE flight_id = 1;

-- B7. Administrator adds a new airport and a new employee account
INSERT INTO airport (airport_code, name, city, country)
VALUES ('BOS', 'Boston Logan International', 'Boston', 'USA');

INSERT INTO employee (first_name, last_name, role, email, hire_date, password_hash)
VALUES ('Rosa', 'Alvarez', 'Check-in Agent', 'rosa.alvarez@airline.example', '2026-11-01', 'demo-hash');

-- B8. ERROR CHECKING DEMOS -- every statement below is EXPECTED TO FAIL.
--     (comment out/skip these when running the whole file)

-- (a) Selling the same seat twice -> violates UNIQUE (flight_id, seat_id)
INSERT INTO ticket (booking_id, flight_id, seat_id, passenger_first_name, passenger_last_name, passenger_dob, price_paid)
VALUES (1, 14, (SELECT seat_id FROM seat WHERE airplane_id = 1 AND seat_number = '3B'), 'Test', 'Person', '2000-01-01', 299.00);

-- (b) Flight that departs and arrives at the same airport -> CHECK ck_flight_route
INSERT INTO flight (flight_number, origin_code, destination_code, airplane_id, departure_time, arrival_time, base_price)
VALUES ('AL999', 'ATL', 'ATL', 1, '2026-12-20 10:00:00', '2026-12-20 12:00:00', 100.00);

-- (c) Arrival before departure -> CHECK ck_flight_times
INSERT INTO flight (flight_number, origin_code, destination_code, airplane_id, departure_time, arrival_time, base_price)
VALUES ('AL998', 'ATL', 'LAX', 1, '2026-12-20 10:00:00', '2026-12-20 08:00:00', 100.00);

-- (d) Booking for a customer that does not exist -> FOREIGN KEY fk_booking_customer
INSERT INTO booking (confirmation_code, customer_id) VALUES ('BAD123', 9999);

-- (e) Bag weight above the 100 lb hard limit -> CHECK ck_baggage_weight
INSERT INTO baggage (ticket_id, tag_number, weight_lb, handled_by) VALUES (1, 'BG90000010', 120, 4);

-- (f) Third bag on one ticket (Sam Rivera already has 2 from B4)
--     -> blocked by trigger trg_baggage_rules (MySQL)
INSERT INTO baggage (ticket_id, tag_number, weight_lb, handled_by)
VALUES ((SELECT ticket_id FROM ticket
          WHERE booking_id = (SELECT booking_id FROM booking WHERE confirmation_code = 'ZK4P9T')),
        'BG90000011', 20, 4);

-- (g) Bag for a passenger who has not checked in -> blocked by trigger trg_baggage_rules
INSERT INTO baggage (ticket_id, tag_number, weight_lb, handled_by)
VALUES ((SELECT MIN(ticket_id) FROM ticket WHERE check_in_time IS NULL), 'BG90000012', 20, 4);

-- ######################  PART C: ANALYSIS (GROUP BY / HAVING)  ######################

-- C1. Tickets sold and revenue per flight
SELECT f.flight_number, DATE(f.departure_time) AS flight_date,
       COUNT(t.ticket_id) AS tickets_sold,
       SUM(t.price_paid)  AS revenue,
       ROUND(AVG(t.price_paid), 2) AS avg_fare
FROM flight f
JOIN ticket t ON t.flight_id = f.flight_id
GROUP BY f.flight_id, f.flight_number, DATE(f.departure_time)
ORDER BY revenue DESC;

-- C2. Busiest routes (only routes with at least 3 tickets sold)
SELECT f.origin_code, f.destination_code,
       COUNT(t.ticket_id) AS tickets_sold,
       SUM(t.price_paid)  AS revenue
FROM flight f
JOIN ticket t ON t.flight_id = f.flight_id
GROUP BY f.origin_code, f.destination_code
HAVING COUNT(t.ticket_id) >= 3
ORDER BY tickets_sold DESC;

-- C3. Load factor: percent of seats sold per flight (uses the view)
SELECT f.flight_number, DATE(f.departure_time) AS flight_date,
       fa.seats_sold, fa.total_seats,
       ROUND(100.0 * fa.seats_sold / fa.total_seats, 1) AS load_factor_pct
FROM flight_availability fa
JOIN flight f ON f.flight_id = fa.flight_id
ORDER BY load_factor_pct DESC;

-- C4. Total baggage weight per flight (dispatcher "weight on the plane" report)
SELECT f.flight_number, DATE(f.departure_time) AS flight_date,
       COUNT(b.bag_id)  AS bags,
       SUM(b.weight_lb) AS total_bag_weight_lb,
       ROUND(AVG(b.weight_lb), 1) AS avg_bag_weight_lb
FROM flight f
JOIN ticket t  ON t.flight_id = f.flight_id
JOIN baggage b ON b.ticket_id = t.ticket_id
GROUP BY f.flight_id, f.flight_number, DATE(f.departure_time)
ORDER BY total_bag_weight_lb DESC;

-- C5. Overweight bags (> 50 lb) per flight, only flights that have any
SELECT f.flight_number,
       COUNT(b.bag_id) AS total_bags,
       SUM(CASE WHEN b.weight_lb > 50 THEN 1 ELSE 0 END) AS overweight_bags
FROM flight f
JOIN ticket t  ON t.flight_id = f.flight_id
JOIN baggage b ON b.ticket_id = t.ticket_id
GROUP BY f.flight_id, f.flight_number
HAVING SUM(CASE WHEN b.weight_lb > 50 THEN 1 ELSE 0 END) > 0
ORDER BY overweight_bags DESC;

-- C6. Top customers by total amount paid (customers who spent over $500)
SELECT c.customer_id, c.first_name, c.last_name,
       COUNT(DISTINCT b.booking_id) AS bookings,
       SUM(p.amount)                AS total_spent
FROM customer c
JOIN booking b ON b.customer_id = c.customer_id
JOIN payment p ON p.booking_id  = b.booking_id
GROUP BY c.customer_id, c.first_name, c.last_name
HAVING SUM(p.amount) > 500
ORDER BY total_spent DESC;

-- C7. Which age group buys the most tickets?
SELECT CASE WHEN c.date_of_birth >= '2000-01-01' THEN 'Born 2000 or later'
            WHEN c.date_of_birth >= '1980-01-01' THEN 'Born 1980-1999'
            ELSE 'Born before 1980' END AS age_group,
       COUNT(t.ticket_id) AS tickets_bought,
       SUM(t.price_paid)  AS revenue
FROM customer c
JOIN booking b ON b.customer_id = c.customer_id
JOIN ticket t  ON t.booking_id = b.booking_id
GROUP BY CASE WHEN c.date_of_birth >= '2000-01-01' THEN 'Born 2000 or later'
              WHEN c.date_of_birth >= '1980-01-01' THEN 'Born 1980-1999'
              ELSE 'Born before 1980' END
ORDER BY tickets_bought DESC;

-- C8. Revenue and ticket count by seat class
SELECT s.seat_class, COUNT(*) AS tickets, SUM(t.price_paid) AS revenue,
       ROUND(AVG(t.price_paid), 2) AS avg_price
FROM ticket t
JOIN seat s ON s.seat_id = t.seat_id
GROUP BY s.seat_class;

-- C9. Revenue by departure city
SELECT a.city AS departure_city, COUNT(t.ticket_id) AS tickets, SUM(t.price_paid) AS revenue
FROM ticket t
JOIN flight f  ON f.flight_id = t.flight_id
JOIN airport a ON a.airport_code = f.origin_code
GROUP BY a.city
ORDER BY revenue DESC;

-- C10. Number of flights by status (on time / delayed / cancelled ...)
SELECT status, COUNT(*) AS flights
FROM flight
GROUP BY status
ORDER BY flights DESC;

-- C11. Check-in agent productivity
SELECT e.employee_id, e.first_name, e.last_name,
       COUNT(t.ticket_id) AS passengers_checked_in
FROM employee e
JOIN ticket t ON t.checked_in_by = e.employee_id
GROUP BY e.employee_id, e.first_name, e.last_name
ORDER BY passengers_checked_in DESC;

-- C12. Average number of tickets per booking
SELECT ROUND(AVG(tickets_in_booking), 2) AS avg_tickets_per_booking
FROM (SELECT booking_id, COUNT(*) AS tickets_in_booking
      FROM ticket
      GROUP BY booking_id) AS per_booking;
