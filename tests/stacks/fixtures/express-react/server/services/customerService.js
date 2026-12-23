const pool = require('../db')

async function listCustomers() {
  const { rows } = await pool.query('SELECT * FROM customers')
  return rows
}

async function createCustomer(name, email) {
  const { rows } = await pool.query('INSERT INTO customers(name,email) VALUES($1,$2) RETURNING *', [name, email])
  return rows[0]
}

module.exports = { listCustomers, createCustomer }
