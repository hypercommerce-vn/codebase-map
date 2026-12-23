async function fetchCustomers() {
  const res = await fetch('/api/customers')
  return res.json()
}

async function createCustomer(name) {
  await fetch('/api/customers', { method: 'POST', body: JSON.stringify({ name }) })
}

async function login(email, password) {
  await fetch('/api/login', { method: 'POST', body: JSON.stringify({ email, password }) })
}
