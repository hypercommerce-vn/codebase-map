export async function getCustomers() {
  const res = await fetch('/api/customers')
  return res.json()
}

export async function createCustomer(name: string, email: string) {
  const res = await fetch('/api/customers', { method: 'POST', body: JSON.stringify({ name, email }) })
  return res.json()
}

export async function login(email: string, password: string) {
  const res = await fetch('/api/auth/login', { method: 'POST', body: JSON.stringify({ email, password }) })
  return res.json()
}
