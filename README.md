# Airline Database Management System (INFSCI 1500)

- `database/` – SQL scripts: `00_create_database.sql` (creates database), `airline_db.sql` (schema: tables, indexes, view, triggers), `airline_sample_data.sql` (sample data), `airline_queries.sql` (example queries)
- `backend/` – Flask API: `app.py` (routes and business rules), `db.py` (MySQL connection), `reports.py` (GROUP BY reports), `test_api.py` (automated tests)
- `frontend/` – `index.html`, the web interface (served by the backend)

## Setup

Run these commands from inside the project root folder (not at the `mysql>` prompt).
*(Note: On Mac, if you see `mysql: command not found`, use `/usr/local/mysql/bin/mysql` instead of `mysql`. On Windows, use `"C:\Program Files\MySQL\MySQL Server 8.0\bin\mysql.exe"`.)*

### 1. Load the database (each command asks for the MySQL root password)
```bash
mysql -h 127.0.0.1 -u root -p < database/00_create_database.sql
mysql -h 127.0.0.1 -u root -p airline_db < database/airline_db.sql
mysql -h 127.0.0.1 -u root -p airline_db < database/airline_sample_data.sql
```

### 2. Install the Python packages
**Mac / Linux:**
```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```
**Windows (PowerShell):**
```powershell
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 3. Create `backend/.env` with your MySQL credentials
Create a file named `.env` inside the `backend/` folder with the following lines (replace `YOUR_MYSQL_PASSWORD` with your MySQL root password):
```env
DB_HOST=127.0.0.1
DB_PORT=3306
DB_USER=root
DB_PASSWORD=YOUR_MYSQL_PASSWORD
DB_NAME=airline_db
```

### 4. Start the server, then open `http://127.0.0.1:8000` in a browser
```bash
python3 app.py   # or `python app.py` on Windows
```

## Tests
With the database freshly loaded (step 1) and the virtual environment active, run from `backend/`:
```bash
python3 test_api.py   # or `python test_api.py` on Windows
```
The tests add bookings and bags, so repeat step 1 afterward to reset the data before running a demo.
