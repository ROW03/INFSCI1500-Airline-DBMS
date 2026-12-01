-- All monetary amounts are dollars, matching Carly's DECIMAL columns.
-- In Workbench replace the parameter with a minimum ticket count such as 1.
SELECT f.origin_code,f.destination_code,COUNT(*) AS tickets_sold,
       SUM(t.price_paid) AS fare_revenue,AVG(t.price_paid) AS average_ticket_price
FROM ticket t JOIN flight f ON f.flight_id=t.flight_id
WHERE EXISTS (SELECT 1 FROM payment p WHERE p.booking_id=t.booking_id)
GROUP BY f.origin_code,f.destination_code
HAVING COUNT(*) >= %s
ORDER BY tickets_sold DESC,f.origin_code,f.destination_code
