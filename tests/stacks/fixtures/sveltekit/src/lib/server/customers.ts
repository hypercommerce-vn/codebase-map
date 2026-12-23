import { db } from './db'

export async function listCustomers() {
  return db.customer.findMany()
}

export async function createCustomer(name: string) {
  return db.customer.create({ data: { name } })
}
