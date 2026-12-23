import sqlite3


def get_conn():
    return sqlite3.connect("app.db")


def list_customers():
    with get_conn() as conn:
        return conn.execute("SELECT * FROM customers").fetchall()


def add_customer(name, email):
    with get_conn() as conn:
        conn.execute("INSERT INTO customers (name, email) VALUES (?, ?)", (name, email))


def check_login(email, password):
    return bool(email and password)
