-- Apply after Carly's original schema.sql. Existing records are preserved.
-- Run manage.py apply-integrity-fixes for preflight checks and safe repeat use.
-- Booking -> successful simulated Payment becomes 0..1; retries return that row.
ALTER TABLE payment ADD CONSTRAINT uq_payment_booking UNIQUE (booking_id);

-- The only added column: two uniquely numbered bag slots per ticket. Existing
-- bags receive 1 or 2 in bag_id order; preflight rejects tickets with >2 bags.
ALTER TABLE baggage ADD COLUMN bag_number TINYINT NULL;
UPDATE baggage bg JOIN (
    SELECT bag_id,ROW_NUMBER() OVER (PARTITION BY ticket_id ORDER BY bag_id) AS assigned_number
    FROM baggage
) ranked ON ranked.bag_id=bg.bag_id SET bg.bag_number=ranked.assigned_number;
ALTER TABLE baggage MODIFY COLUMN bag_number TINYINT NOT NULL DEFAULT 0;
ALTER TABLE baggage ADD CONSTRAINT ck_baggage_number CHECK (bag_number IN (1,2)),
    ADD CONSTRAINT uq_ticket_bag_number UNIQUE (ticket_id,bag_number);

DELIMITER $$

-- Preserve Carly's rule while serializing bag inserts for the same ticket.
DROP TRIGGER IF EXISTS trg_baggage_rules$$
CREATE TRIGGER trg_baggage_rules
BEFORE INSERT ON baggage
FOR EACH ROW
BEGIN
    DECLARE checked_time DATETIME;
    DECLARE bag_count INT;
    SELECT check_in_time INTO checked_time FROM ticket
        WHERE ticket_id=NEW.ticket_id FOR UPDATE;
    IF checked_time IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='Passenger must be checked in before bags are accepted';
    END IF;
    SELECT COUNT(*) INTO bag_count FROM baggage WHERE ticket_id=NEW.ticket_id;
    IF bag_count >= 2 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='Maximum of 2 checked bags per ticket';
    END IF;
    SET NEW.bag_number=IF(EXISTS (SELECT 1 FROM baggage
        WHERE ticket_id=NEW.ticket_id AND bag_number=1),2,1);
END$$

-- Tickets are not reassigned in this project. Cancel an unpaid booking and rebook.
DROP TRIGGER IF EXISTS trg_avishi_ticket_assignment_fixed$$
CREATE TRIGGER trg_avishi_ticket_assignment_fixed
BEFORE UPDATE ON ticket
FOR EACH ROW
BEGIN
    IF NEW.flight_id <> OLD.flight_id OR NEW.seat_id <> OLD.seat_id
       OR NEW.booking_id <> OLD.booking_id THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='Ticket flight, seat, and booking assignments cannot be changed';
    END IF;
    IF NEW.check_in_time IS NULL AND OLD.check_in_time IS NOT NULL
       AND EXISTS (SELECT 1 FROM baggage WHERE ticket_id=OLD.ticket_id) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='Cannot remove check-in while checked bags exist';
    END IF;
END$$

DROP TRIGGER IF EXISTS trg_avishi_baggage_ticket_fixed$$
CREATE TRIGGER trg_avishi_baggage_ticket_fixed
BEFORE UPDATE ON baggage
FOR EACH ROW
BEGIN
    IF NEW.ticket_id <> OLD.ticket_id OR NEW.bag_number <> OLD.bag_number THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='A checked bag cannot be moved to another ticket or bag slot';
    END IF;
END$$

-- Prevent later airplane changes from invalidating existing ticket assignments.
DROP TRIGGER IF EXISTS trg_avishi_flight_plane_fixed$$
CREATE TRIGGER trg_avishi_flight_plane_fixed
BEFORE UPDATE ON flight
FOR EACH ROW
BEGIN
    IF NEW.airplane_id <> OLD.airplane_id
       AND EXISTS (SELECT 1 FROM ticket WHERE flight_id=OLD.flight_id) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='Cannot change the airplane while this flight has tickets';
    END IF;
END$$

DROP TRIGGER IF EXISTS trg_avishi_seat_plane_fixed$$
CREATE TRIGGER trg_avishi_seat_plane_fixed
BEFORE UPDATE ON seat
FOR EACH ROW
BEGIN
    IF NEW.airplane_id <> OLD.airplane_id
       AND EXISTS (SELECT 1 FROM ticket WHERE seat_id=OLD.seat_id) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='Cannot move a seat to another airplane while tickets use it';
    END IF;
END$$

DELIMITER ;
