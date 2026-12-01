"""
Database connection helpers for the Airline DBMS backend.

Connection settings are read from backend/.env (copy .env.example to .env
and put your own MySQL password in it).
"""
import os
from datetime import date, datetime
from decimal import Decimal

import mysql.connector
from dotenv import load_dotenv
from flask import g

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

DB_CONFIG = {
    "host": os.getenv("DB_HOST", "127.0.0.1"),
    "port": int(os.getenv("DB_PORT", "3306")),
    "user": os.getenv("DB_USER", "root"),
    "password": os.getenv("DB_PASSWORD", ""),
    "database": os.getenv("DB_NAME", "airline_db"),
}


def get_db():
    """Open one MySQL connection per web request and reuse it until the request ends.
    autocommit is off, so nothing is saved until we call commit()."""
    if "db" not in g:
        g.db = mysql.connector.connect(**DB_CONFIG)
    return g.db


def close_db(error=None):
    """Runs automatically at the end of every request.
    Closing without commit() means MySQL throws away any unfinished transaction."""
    db = g.pop("db", None)
    if db is not None:
        db.close()


def rollback_db():
    """Undo everything done in the current transaction (used when a rule is broken)."""
    db = g.get("db")
    if db is not None:
        db.rollback()


def get_cursor():
    # dictionary=True -> each row comes back as {column_name: value}
    # buffered=True   -> rows are read right away, so the next query can run on the same connection
    return get_db().cursor(dictionary=True, buffered=True)


def clean_value(value):
    """Turn MySQL types into values the browser can read as JSON."""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M")
    if isinstance(value, date):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (bytes, bytearray)):
        return value.decode()
    return value


def clean_row(row):
    return {column: clean_value(value) for column, value in row.items()}


def query_all(sql, params=None):
    """Run a SELECT and return every row as a JSON-ready dictionary.
    Values are always passed separately (%s placeholders), never pasted into the SQL,
    which protects against SQL injection."""
    cur = get_cursor()
    cur.execute(sql, params or None)
    rows = cur.fetchall()
    cur.close()
    return [clean_row(row) for row in rows]


def query_one(sql, params=None):
    rows = query_all(sql, params)
    return rows[0] if rows else None
