-- Paid ticket sales and bag totals are aggregated separately to avoid multiplying
-- fares when one ticket has two bags. No stored fee column is needed.
-- The backend binds the configurable dollar fee. In Workbench replace it with 50.00.
SELECT f.flight_id,f.flight_number,f.status,
       COALESCE(s.tickets_sold,0) AS tickets_sold,
       COALESCE(s.fare_revenue,0) AS fare_revenue,
       COALESCE(b.bag_count,0) AS bag_count,
       COALESCE(b.total_weight_lb,0) AS total_weight_lb,
       COALESCE(b.overweight_bags,0) AS overweight_bags,
       COALESCE(b.overweight_bags,0) * %s AS overweight_fees_assessed
FROM flight f
LEFT JOIN (
    SELECT t.flight_id,COUNT(*) AS tickets_sold,SUM(t.price_paid) AS fare_revenue
    FROM ticket t
    WHERE EXISTS (SELECT 1 FROM payment p WHERE p.booking_id=t.booking_id)
    GROUP BY t.flight_id
) s ON s.flight_id=f.flight_id
LEFT JOIN (
    SELECT t.flight_id,COUNT(*) AS bag_count,SUM(bg.weight_lb) AS total_weight_lb,
           SUM(CASE WHEN bg.weight_lb > 50.00 THEN 1 ELSE 0 END) AS overweight_bags
    FROM baggage bg JOIN ticket t ON t.ticket_id=bg.ticket_id
    GROUP BY t.flight_id
) b ON b.flight_id=f.flight_id
ORDER BY f.flight_id
