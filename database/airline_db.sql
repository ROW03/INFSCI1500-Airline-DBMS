-- 1. AIRPORT ----------------------------------------------------------
CREATE TABLE airport (
    airport_code  CHAR(3)       NOT NULL PRIMARY KEY,          -- IATA code, e.g. ATL
    name          VARCHAR(100)  NOT NULL,
    city          VARCHAR(60)   NOT NULL,
    country       VARCHAR(60)   NOT NULL
);

-- 2. AIRPLANE ---------------------------------------------------------
CREATE TABLE airplane (
    airplane_id   INT AUTO_INCREMENT PRIMARY KEY,
    registration  VARCHAR(10)   NOT NULL UNIQUE,               -- tail number
    model         VARCHAR(50)   NOT NULL
);

-- 3. SEAT (one row per physical seat on an airplane) ------------------
CREATE TABLE seat (
    seat_id       INT AUTO_INCREMENT PRIMARY KEY,
    airplane_id   INT           NOT NULL,
    seat_number   VARCHAR(4)    NOT NULL,                      -- e.g. 12A
    seat_class    VARCHAR(10)   NOT NULL,
    CONSTRAINT uq_seat_plane_number UNIQUE (airplane_id, seat_number),
    CONSTRAINT ck_seat_class CHECK (seat_class IN ('First', 'Economy')),
    CONSTRAINT fk_seat_airplane FOREIGN KEY (airplane_id) REFERENCES airplane (airplane_id)
);

-- 4. EMPLOYEE ---------------------------------------------------------
CREATE TABLE employee (
    employee_id    INT AUTO_INCREMENT PRIMARY KEY,
    first_name     VARCHAR(50)  NOT NULL,
    last_name      VARCHAR(50)  NOT NULL,
    role           VARCHAR(20)  NOT NULL,
    email          VARCHAR(100) NOT NULL UNIQUE,
    hire_date      DATE         NOT NULL,
    password_hash  VARCHAR(255) NOT NULL,
    CONSTRAINT ck_employee_role CHECK (role IN ('Check-in Agent', 'Dispatcher', 'Administrator'))
);

-- 5. FLIGHT -----------------------------------------------------------
CREATE TABLE flight (
    flight_id         INT AUTO_INCREMENT PRIMARY KEY,
    flight_number     VARCHAR(8)    NOT NULL,                  -- e.g. AL101
    origin_code       CHAR(3)       NOT NULL,
    destination_code  CHAR(3)       NOT NULL,
    airplane_id       INT           NOT NULL,
    departure_time    DATETIME      NOT NULL,                  -- UTC
    arrival_time      DATETIME      NOT NULL,                  -- UTC
    status            VARCHAR(12)   NOT NULL DEFAULT 'On Time',
    departure_gate    VARCHAR(5),
    arrival_gate      VARCHAR(5),
    base_price        DECIMAL(8,2)  NOT NULL,
    updated_by        INT,                                     -- dispatcher who last changed it
    CONSTRAINT uq_flight_number_departure UNIQUE (flight_number, departure_time),
    CONSTRAINT ck_flight_route   CHECK (origin_code <> destination_code),
    CONSTRAINT ck_flight_times   CHECK (arrival_time > departure_time),
    CONSTRAINT ck_flight_status  CHECK (status IN ('On Time', 'Delayed', 'Cancelled', 'Departed', 'Arrived')),
    CONSTRAINT ck_flight_price   CHECK (base_price >= 0),
    CONSTRAINT fk_flight_origin  FOREIGN KEY (origin_code)      REFERENCES airport (airport_code),
    CONSTRAINT fk_flight_dest    FOREIGN KEY (destination_code) REFERENCES airport (airport_code),
    CONSTRAINT fk_flight_plane   FOREIGN KEY (airplane_id)      REFERENCES airplane (airplane_id),
    CONSTRAINT fk_flight_updater FOREIGN KEY (updated_by)       REFERENCES employee (employee_id)
);

-- 6. CUSTOMER ---------------------------------------------------------
CREATE TABLE customer (
    customer_id    INT AUTO_INCREMENT PRIMARY KEY,
    first_name     VARCHAR(50)  NOT NULL,
    last_name      VARCHAR(50)  NOT NULL,
    email          VARCHAR(100) NOT NULL UNIQUE,
    phone          VARCHAR(20),
    date_of_birth  DATE         NOT NULL,
    password_hash  VARCHAR(255) NOT NULL
);

-- 7. BOOKING (one reservation = one confirmation code) ----------------
CREATE TABLE booking (
    booking_id         INT AUTO_INCREMENT PRIMARY KEY,
    confirmation_code  CHAR(6)  NOT NULL UNIQUE,
    customer_id        INT      NOT NULL,                      -- the person who paid
    booking_time       DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_booking_customer FOREIGN KEY (customer_id) REFERENCES customer (customer_id)
);

-- 8. PAYMENT ----------------------------------------------------------
CREATE TABLE payment (
    payment_id    INT AUTO_INCREMENT PRIMARY KEY,
    booking_id    INT           NOT NULL,
    amount        DECIMAL(10,2) NOT NULL,
    method        VARCHAR(12)   NOT NULL,
    payment_time  DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT ck_payment_amount CHECK (amount > 0),
    CONSTRAINT ck_payment_method CHECK (method IN ('Credit Card', 'Debit Card')),
    CONSTRAINT fk_payment_booking FOREIGN KEY (booking_id) REFERENCES booking (booking_id)
);

-- 9. TICKET (one passenger, one seat, one flight) ---------------------
CREATE TABLE ticket (
    ticket_id             INT AUTO_INCREMENT PRIMARY KEY,
    booking_id            INT           NOT NULL,
    flight_id             INT           NOT NULL,
    seat_id               INT           NOT NULL,
    passenger_first_name  VARCHAR(50)   NOT NULL,
    passenger_last_name   VARCHAR(50)   NOT NULL,
    passenger_dob         DATE          NOT NULL,
    price_paid            DECIMAL(8,2)  NOT NULL,              -- fare at time of sale
    check_in_time         DATETIME,                            -- NULL = not checked in yet
    checked_in_by         INT,
    -- NO DOUBLE-SELLING: a seat can be sold only once per flight
    CONSTRAINT uq_ticket_flight_seat UNIQUE (flight_id, seat_id),
    CONSTRAINT ck_ticket_price   CHECK (price_paid >= 0),
    CONSTRAINT ck_ticket_checkin CHECK (
        (check_in_time IS NULL AND checked_in_by IS NULL) OR
        (check_in_time IS NOT NULL AND checked_in_by IS NOT NULL)),
    CONSTRAINT fk_ticket_booking FOREIGN KEY (booking_id)    REFERENCES booking (booking_id),
    CONSTRAINT fk_ticket_flight  FOREIGN KEY (flight_id)     REFERENCES flight (flight_id),
    CONSTRAINT fk_ticket_seat    FOREIGN KEY (seat_id)       REFERENCES seat (seat_id),
    CONSTRAINT fk_ticket_agent   FOREIGN KEY (checked_in_by) REFERENCES employee (employee_id)
);

-- 10. BAGGAGE ---------------------------------------------------------
CREATE TABLE baggage (
    bag_id       INT AUTO_INCREMENT PRIMARY KEY,
    ticket_id    INT           NOT NULL,
    tag_number   CHAR(10)      NOT NULL UNIQUE,                -- printed bag tag
    weight_lb    DECIMAL(5,2)  NOT NULL,
    handled_by   INT           NOT NULL,                       -- check-in agent
    CONSTRAINT ck_baggage_weight CHECK (weight_lb > 0 AND weight_lb <= 100),
    CONSTRAINT fk_baggage_ticket FOREIGN KEY (ticket_id)  REFERENCES ticket (ticket_id),
    CONSTRAINT fk_baggage_agent  FOREIGN KEY (handled_by) REFERENCES employee (employee_id)
);

-- ---------------------------------------------------------------------
-- INDEXES (primary keys and UNIQUE constraints already create indexes)
-- ---------------------------------------------------------------------
CREATE INDEX idx_flight_search     ON flight (origin_code, destination_code, departure_time);
CREATE INDEX idx_flight_departure  ON flight (departure_time);
CREATE INDEX idx_flight_plane      ON flight (airplane_id);
CREATE INDEX idx_booking_customer  ON booking (customer_id);
CREATE INDEX idx_payment_booking   ON payment (booking_id);
CREATE INDEX idx_ticket_booking    ON ticket (booking_id);
CREATE INDEX idx_ticket_passenger  ON ticket (passenger_last_name, passenger_first_name);
CREATE INDEX idx_baggage_ticket    ON baggage (ticket_id);
CREATE INDEX idx_customer_name     ON customer (last_name, first_name);

-- ---------------------------------------------------------------------
-- VIEW: seats total / sold / available per flight (never overbooked)
-- ---------------------------------------------------------------------
CREATE VIEW flight_availability AS
SELECT f.flight_id,
       COUNT(s.seat_id)                     AS total_seats,
       COUNT(t.ticket_id)                   AS seats_sold,
       COUNT(s.seat_id) - COUNT(t.ticket_id) AS seats_available
FROM flight f
JOIN seat s        ON s.airplane_id = f.airplane_id
LEFT JOIN ticket t ON t.flight_id = f.flight_id AND t.seat_id = s.seat_id
GROUP BY f.flight_id;

-- ---------------------------------------------------------------------
-- TRIGGERS (MySQL syntax; run in the mysql client or phpMyAdmin)
-- ---------------------------------------------------------------------
DELIMITER $$

-- A ticket's seat must belong to the airplane assigned to that flight.
CREATE TRIGGER trg_ticket_seat_matches_plane
BEFORE INSERT ON ticket
FOR EACH ROW
BEGIN
    IF (SELECT airplane_id FROM flight WHERE flight_id = NEW.flight_id)
       <> (SELECT airplane_id FROM seat WHERE seat_id = NEW.seat_id) THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Seat does not belong to the airplane assigned to this flight';
    END IF;
END$$

-- Bags: passenger must be checked in, and at most 2 bags per ticket.
CREATE TRIGGER trg_baggage_rules
BEFORE INSERT ON baggage
FOR EACH ROW
BEGIN
    IF (SELECT check_in_time FROM ticket WHERE ticket_id = NEW.ticket_id) IS NULL THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Passenger must be checked in before bags are accepted';
    END IF;
    IF (SELECT COUNT(*) FROM baggage WHERE ticket_id = NEW.ticket_id) >= 2 THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Maximum of 2 checked bags per ticket';
    END IF;
END$$

DELIMITER ;
