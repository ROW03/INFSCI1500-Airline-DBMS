# Airline backend — Carly schema integration

This revision replaces Avishi's earlier reference-schema backend. It uses the ten singular table names and columns in Carly's supplied report, plus the documented integrity patch in `sql/integrity_fixes.sql`. It includes a Flask/MySQL backend, a demonstration page, SQL reports, automated tests, and report Sections 6 and 7.

Start with this README. Roger's final frontend has not been supplied or connected here, and no connection has been made to Carly's actual computer/database. Verification uses the SQL she supplied, on a separate MySQL server.

## What changed

- Carly's `airport`, `airplane`, `seat`, `employee`, `flight`, `customer`, `booking`, `payment`, `ticket`, and `baggage` tables replace the earlier plural tables.
- Money is now DECIMAL dollars, not integer cents. JSON returns decimal amounts as strings such as `"159.00"`.
- Customer and employee email/password login replaces API keys and private booking tokens.
- Passenger birth dates are required; confirmation codes are six characters and bag tags ten.
- Status values are `On Time`, `Delayed`, `Cancelled`, `Departed`, and `Arrived`.
- There are no 15-minute holds. Unpaid tickets occupy seats until paid or explicitly cancelled.
- The only added column is `baggage.bag_number`, limited to 1 or 2 and unique per ticket.
- A unique constraint on `payment.booking_id` permits zero or one successful payment per booking. Retries return the existing receipt.
- Four update guards and a revised baggage insert trigger protect existing assignments. Read `docs/SCHEMA_ALIGNMENT.md` for the full changes and report corrections.

## Required software

Use Python 3.10+ and MySQL Server 8.0.16+ with InnoDB. Tested with MySQL Community Server 8.4.6. MySQL Workbench is a client; MySQL Server must also be installed and running. This project does not use SQLite.

## 1. Open the correct folder and install Python packages

Extract the ZIP into a new folder. In Finder, find the `airline_backend` folder containing this README and `requirements.txt`. In Terminal type `cd` and a space, drag that folder into Terminal, then press Return. Do not run pip from your home folder unless you provide the full requirements-file path.

macOS/Linux:

```bash
ls requirements.txt
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
python -c "import secrets; print(secrets.token_hex(32))"
```

Windows PowerShell:

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python -c "import secrets; print(secrets.token_hex(32))"
```

Paste the generated value into `SECRET_KEY` in `.env`. Set DB_HOST, DB_PORT, DB_NAME, DB_USER, and DB_PASSWORD to your local MySQL connection. Keep `.env` private and out of the final ZIP. Installing requirements does not install MySQL or create its tables.

## 2A. New demonstration database

In MySQL Workbench, using your local database administrator account:

```sql
CREATE DATABASE airline_project_carly
  CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE airline_project_carly;
SET SESSION default_storage_engine = 'InnoDB';
```

Open and execute the complete `sql/schema.sql`, then the complete `sql/integrity_fixes.sql` in that selected, empty database. Workbench understands the `DELIMITER` blocks. The original schema is preserved separately from the additions.

Create or reuse an application user:

```sql
CREATE USER IF NOT EXISTS 'airline_app'@'localhost'
  IDENTIFIED BY 'replace_with_your_local_database_password';
GRANT SELECT, INSERT, UPDATE, DELETE, SHOW VIEW, TRIGGER
  ON airline_project_carly.* TO 'airline_app'@'localhost';
```

If this user already exists, the CREATE USER statement does not change its password; use its existing password in `.env`. SHOW VIEW and TRIGGER allow the schema checker to inspect the view and triggers. The server's application queries use the data permissions. Schema installation and changes should use the administrator connection.

With `.env` pointing to `airline_project_carly` and your application user:

```bash
python manage.py check-schema
python manage.py seed
python manage.py demo-users
python run.py
```

Alternatively, when `.env` temporarily uses an administrator connection, `python manage.py init` creates the original schema and applies the integrity fixes in an empty database. It refuses a nonempty database. Switch `.env` back to the application user afterward. Trigger creation can require elevated database privileges when MySQL binary logging is enabled; the recommended Workbench administrator setup avoids changing global MySQL security settings.

## 2B. Carly already has a database

Use a backup or separate development copy first, and stop application writes while applying schema changes. MySQL DDL is not one rollback-able application transaction.

1. Point `.env` at the copy of Carly's database using the administrator account for setup. Do not point it at the old plural-table reference database.
2. Run `python manage.py check-schema --base-only`. This checks the expected table/column names, key monetary types, code/tag lengths, InnoDB engines, original view/triggers, and selected data conflicts. It is a preflight, not an exhaustive proof that every constraint matches.
3. Run `python manage.py apply-integrity-fixes`. The command refuses duplicate payments, more than two bags, mismatched seat/airplane assignments, baggage before check-in, or multi-flight bookings. It does not delete conflicts. Review such records with Carly.
4. The migration adds the bag-number column and assigns existing bags 1 or 2 in bag-ID order. It preserves existing column values, adds the unique constraints, and updates the documented triggers. Repeat application is supported.
5. Run `python manage.py check-schema`, then switch `.env` to an application user with the runtime grants above for this database.
6. Skip `init` and `seed` on an existing database. `demo-users` adds only missing reserved demo-email accounts and never overwrites an existing account.

There is no automatic data conversion from the old plural-table backend. The new application must use Carly's schema plus the patch, not a mixture of the two designs.

### Existing password hashes

Login uses Werkzeug password hashes, such as scrypt or its supported PBKDF2 format. A column named `password_hash` does not establish which algorithm another program used. Existing hashes must be compatible, or a project administrator can set a new password for a chosen account:

```bash
python manage.py set-password customer customer@example.com
python manage.py set-password employee employee@example.com
```

The command prompts without echoing the password. It updates only the selected account. No plaintext password is stored.

## 3. Run the demonstration

Open http://127.0.0.1:5000/ after `python run.py`. If port 5000 is occupied on your Mac, set `PORT=5001` in `.env`, restart, and use http://127.0.0.1:5001/.

`demo-users` creates these fictional local demonstration accounts. Their password is `DemoAirline2026!` when first created:

| Account type | Email | Role |
|---|---|---|
| Customer | customer@demo.example | Customer |
| Employee | checkin@demo.example | Check-in Agent |
| Employee | dispatcher@demo.example | Dispatcher |
| Employee | admin@demo.example | Administrator |

The account selector fills these example credentials. Click Sign in to switch roles. Customer login is required to reserve/pay/cancel. Check-in agents can look up reservations, check in passengers, and add bags. Dispatchers can look up reservations, update flights, and run reports. Administrators can use all implemented staff routes; no administrator CRUD portal is included.

Search PIT to JFK, select an available seat, reserve with a passenger birth date, and pay. Switch to the check-in account for baggage, then to dispatcher for a flight update. `docs/DEMO_RUNBOOK.md` gives the exact five-minute sequence. `python manage.py sample-booking` optionally creates a paid Jordan Lee booking on flight 3, seat 1A, using the demo customer; that seat must be available.

## 4. Run tests

Install `python -m pip install -r requirements-dev.txt`. In Workbench create a separate disposable database, for example:

```sql
CREATE DATABASE airline_carly_backend_test
  CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
```

The tests create and change schema objects to verify migration behavior. Set `TEST_DB_USER` and `TEST_DB_PASSWORD` in your private `.env` to a local MySQL administrator/test account with the necessary DDL and trigger privileges. Optional `TEST_DB_HOST` and `TEST_DB_PORT` override the regular connection. Do not use the team's working database: every test clears all rows in its selected test database, and migration tests change test-only constraints/triggers.

macOS/Linux:

```bash
TEST_DB_NAME=airline_carly_backend_test python -m pytest -v
```

PowerShell:

```powershell
$env:TEST_DB_NAME="airline_carly_backend_test"
python -m pytest -v
```

The name must end in `_test` and differ from DB_NAME. Tests use actual MySQL, including separate simultaneous connections. They do not substitute SQLite.

For a running server backed by a separate demonstration database, `python tests/live_http_walkthrough.py` exercises login, booking, payment, employee operations, and reports over HTTP. It creates a paid booking and changes that flight's schedule; it does not clear records. Use the default demo accounts, a future flight with a free seat, and the default $50 overweight fee. It does not execute browser JavaScript.

## Scope and assumptions

- Direct flights, UTC timestamps, and one flight per booking through this API.
- Each ticket names a passenger, date of birth, flight, and seat; there is no real-world identity verification or global one-ticket-per-person constraint.
- Seats belong to airplanes; available capacity is derived from actual seat rows. Unpaid reservations also occupy seats. In Carly's original view the column named `seats_sold` counts all ticket rows; the API labels it `seats_reserved`. Sales reports count paid tickets only.
- Monetary values are dollars, returned as decimal strings. Ticket prices are snapshots of the fare at reservation time. Positive fares are required by this implementation because Carly's payment CHECK requires amount > 0.
- Payment methods say Credit Card/Debit Card but all approvals are simulated; no card details are collected.
- Bags must weigh 0.01–100.00 lb. Exactly 50.00 is not overweight. More than 50.00 incurs the configurable, computed $50 assessed fee. No separate fee payment or historical fee ledger exists; changing the configuration recalculates displayed fees.
- Unpaid cancellations delete their booking/ticket rows and free seats. There is no expiration scheduler or cancellation-history table. Paid refunds are not implemented. Cancelling a flight retains paid records and sales.
- The demo form books one passenger; the API accepts groups of 1–20. No seat map, physical bag printer, QR boarding pass, notifications, crew scheduling, aircraft rotation planning, or public deployment is included.
- Login uses a signed cookie and CSRF token, not bearer API keys. Use one origin for HTML and API. The local development server is intended for the class demonstration; production account recovery, rate limiting, revocable sessions, and HTTPS deployment are future work.

## Files and team handoff

- `airline/`: routes, business logic, connections, validation, and account authorization.
- `sql/`: Carly's original schema, explicit integrity changes, sample data, and reports.
- `static/`: runnable demonstration interface; Roger integrates the final portals using `docs/API_GUIDE.md`.
- `tests/`: MySQL test suite and a live HTTP walkthrough.
- `docs/`: updated report, testing record, schema/report corrections, and demo instructions.

Carly should add bag_number and its candidate key to the diagram/schema, change Booking–Payment to 0..1 successful payment, and complete her normalization justification. Roger should integrate the documented cookie/CSRF login and new payload names. Assemble one final team ZIP with the final frontend and SQL. Exclude `.env`, `.venv`, installed packages, caches, editor folders, and MySQL data files.
