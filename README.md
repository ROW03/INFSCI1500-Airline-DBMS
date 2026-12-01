# Airline Database Management System (INFSCI 1500)

- `database/` – SQL scripts: `00` creates the database, `01` schema (tables, indexes, view, triggers), `02` sample data, `03` example queries
- `backend/` – Flask API: `app.py` (routes and business rules), `db.py` (MySQL connection), `reports.py` (GROUP BY reports), `test_api.py` (tests)
- `frontend/` – `index.html`, the web interface (served by the backend)

## Setup

Run these in the Mac **Terminal** from inside the `airline-dbms` folder (not at the `mysql>` prompt).
If you see `mysql: command not found`, use `/usr/local/mysql/bin/mysql` instead of `mysql`.

1. Load the database (each command asks for the MySQL root password):

   ```
   mysql -h 127.0.0.1 -u root -p < database/00_create_database.sql
   mysql -h 127.0.0.1 -u root -p airline_db < database/01_schema.sql
   mysql -h 127.0.0.1 -u root -p airline_db < database/02_sample_data.sql
   ```

2. Install the Python packages:

   ```
   cd backend
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```

3. Copy the config file and put your MySQL password in it:

   ```
   cp .env.example .env
   open -e .env
   ```

4. Start the server, then open **http://127.0.0.1:8000** in a browser:

   ```
   python3 app.py
   ```

## Tests

With the database freshly loaded (step 1) and the virtual environment active, run from `backend/`:

```
python3 test_api.py
```

The tests add bookings and bags, so repeat step 1 afterward to reset the data before the demo.
