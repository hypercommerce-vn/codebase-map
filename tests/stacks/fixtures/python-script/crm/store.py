import sqlite3

from crm.models import Customer


def connect():
    return sqlite3.connect("crm.db")


def row_to_customer(row):
    return Customer(name=row[0], email=row[1])


def fetch_customers():
    with connect() as conn:
        rows = conn.execute("SELECT name, email FROM customers").fetchall()
    return list(map(row_to_customer, rows))


def insert_customer(name, email):
    with connect() as conn:
        conn.execute("INSERT INTO customers VALUES (?, ?)", (name, email))
    return Customer(name=name, email=email)
