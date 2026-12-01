"""
Grouping / aggregation reports shown on the "SQL Reports" tab.

flight_summary is the per-flight report on the main Reports card. Tickets and
bags are added up in separate subqueries first, because joining ticket AND
baggage in one step repeats a ticket once per bag (a ticket with 2 bags would be
counted twice and its fare added twice).

c1 - c12 are Carly's analysis queries, copied from database/03_queries.sql (Part C).
"""

REPORTS = {
    "flight_summary": {
        "title": "Tickets sold, revenue and baggage weight per flight",
        "sql": """
SELECT f.flight_number, f.origin_code, f.destination_code,
       COALESCE(t.tickets_sold, 0)     AS tickets_sold,
       COALESCE(t.total_revenue, 0)    AS total_revenue,
       COALESCE(b.total_baggage_lb, 0) AS total_baggage_lb
FROM flight f
LEFT JOIN (SELECT flight_id, COUNT(*) AS tickets_sold, SUM(price_paid) AS total_revenue
           FROM ticket
           GROUP BY flight_id) t ON t.flight_id = f.flight_id
LEFT JOIN (SELECT tk.flight_id, SUM(bg.weight_lb) AS total_baggage_lb
           FROM baggage bg
           JOIN ticket tk ON tk.ticket_id = bg.ticket_id
           GROUP BY tk.flight_id) b ON b.flight_id = f.flight_id
ORDER BY f.departure_time;
""",
    },
    "c1": {
        "title": "C1. Tickets sold and revenue per flight",
        "sql": """
SELECT f.flight_number, DATE(f.departure_time) AS flight_date,
       COUNT(t.ticket_id) AS tickets_sold,
       SUM(t.price_paid)  AS revenue,
       ROUND(AVG(t.price_paid), 2) AS avg_fare
FROM flight f
JOIN ticket t ON t.flight_id = f.flight_id
GROUP BY f.flight_id, f.flight_number, DATE(f.departure_time)
ORDER BY revenue DESC;
""",
    },
    "c2": {
        "title": "C2. Busiest routes (at least 3 tickets sold)",
        "sql": """
SELECT f.origin_code, f.destination_code,
       COUNT(t.ticket_id) AS tickets_sold,
       SUM(t.price_paid)  AS revenue
FROM flight f
JOIN ticket t ON t.flight_id = f.flight_id
GROUP BY f.origin_code, f.destination_code
HAVING COUNT(t.ticket_id) >= 3
ORDER BY tickets_sold DESC;
""",
    },
    "c3": {
        "title": "C3. Load factor (percent of seats sold) per flight",
        "sql": """
SELECT f.flight_number, DATE(f.departure_time) AS flight_date,
       fa.seats_sold, fa.total_seats,
       ROUND(100.0 * fa.seats_sold / fa.total_seats, 1) AS load_factor_pct
FROM flight_availability fa
JOIN flight f ON f.flight_id = fa.flight_id
ORDER BY load_factor_pct DESC;
""",
    },
    "c4": {
        "title": "C4. Total baggage weight per flight",
        "sql": """
SELECT f.flight_number, DATE(f.departure_time) AS flight_date,
       COUNT(b.bag_id)  AS bags,
       SUM(b.weight_lb) AS total_bag_weight_lb,
       ROUND(AVG(b.weight_lb), 1) AS avg_bag_weight_lb
FROM flight f
JOIN ticket t  ON t.flight_id = f.flight_id
JOIN baggage b ON b.ticket_id = t.ticket_id
GROUP BY f.flight_id, f.flight_number, DATE(f.departure_time)
ORDER BY total_bag_weight_lb DESC;
""",
    },
    "c5": {
        "title": "C5. Overweight bags (> 50 lb) per flight",
        "sql": """
SELECT f.flight_number,
       COUNT(b.bag_id) AS total_bags,
       SUM(CASE WHEN b.weight_lb > 50 THEN 1 ELSE 0 END) AS overweight_bags
FROM flight f
JOIN ticket t  ON t.flight_id = f.flight_id
JOIN baggage b ON b.ticket_id = t.ticket_id
GROUP BY f.flight_id, f.flight_number
HAVING SUM(CASE WHEN b.weight_lb > 50 THEN 1 ELSE 0 END) > 0
ORDER BY overweight_bags DESC;
""",
    },
    "c6": {
        "title": "C6. Top customers (spent over $500)",
        "sql": """
SELECT c.customer_id, c.first_name, c.last_name,
       COUNT(DISTINCT b.booking_id) AS bookings,
       SUM(p.amount)                AS total_spent
FROM customer c
JOIN booking b ON b.customer_id = c.customer_id
JOIN payment p ON p.booking_id  = b.booking_id
GROUP BY c.customer_id, c.first_name, c.last_name
HAVING SUM(p.amount) > 500
ORDER BY total_spent DESC;
""",
    },
    "c7": {
        "title": "C7. Tickets bought by customer age group",
        "sql": """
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
""",
    },
    "c8": {
        "title": "C8. Revenue and tickets by seat class",
        "sql": """
SELECT s.seat_class, COUNT(*) AS tickets, SUM(t.price_paid) AS revenue,
       ROUND(AVG(t.price_paid), 2) AS avg_price
FROM ticket t
JOIN seat s ON s.seat_id = t.seat_id
GROUP BY s.seat_class;
""",
    },
    "c9": {
        "title": "C9. Revenue by departure city",
        "sql": """
SELECT a.city AS departure_city, COUNT(t.ticket_id) AS tickets, SUM(t.price_paid) AS revenue
FROM ticket t
JOIN flight f  ON f.flight_id = t.flight_id
JOIN airport a ON a.airport_code = f.origin_code
GROUP BY a.city
ORDER BY revenue DESC;
""",
    },
    "c10": {
        "title": "C10. Number of flights by status",
        "sql": """
SELECT status, COUNT(*) AS flights
FROM flight
GROUP BY status
ORDER BY flights DESC;
""",
    },
    "c11": {
        "title": "C11. Check-in agent productivity",
        "sql": """
SELECT e.employee_id, e.first_name, e.last_name,
       COUNT(t.ticket_id) AS passengers_checked_in
FROM employee e
JOIN ticket t ON t.checked_in_by = e.employee_id
GROUP BY e.employee_id, e.first_name, e.last_name
ORDER BY passengers_checked_in DESC;
""",
    },
    "c12": {
        "title": "C12. Average number of tickets per booking",
        "sql": """
SELECT ROUND(AVG(tickets_in_booking), 2) AS avg_tickets_per_booking
FROM (SELECT booking_id, COUNT(*) AS tickets_in_booking
      FROM ticket
      GROUP BY booking_id) AS per_booking;
""",
    },
}
