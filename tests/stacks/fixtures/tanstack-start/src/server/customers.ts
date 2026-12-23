import { createServerFn } from '@tanstack/react-start'
import { db, customers } from './db'

export async function findCustomers() {
  return db.select().from(customers)
}

export const getCustomers = createServerFn({ method: 'GET' }).handler(async () => {
  return findCustomers()
})

export const createCustomer = createServerFn({ method: 'POST' })
  .validator((data: { name: string }) => data)
  .handler(async ({ data }) => {
    await db.insert(customers).values(data)
  })
