import Database from 'better-sqlite3'

const db = new Database('crm.db')

export function getAllCustomers() {
  return db.prepare('SELECT * FROM customers').all()
}

export function insertCustomer(name: string, email: string) {
  db.prepare('INSERT INTO customers (name, email) VALUES (?, ?)').run(name, email)
}
