export async function findCustomers() {
  return useDrizzle().select().from(tables.customers)
}

export async function insertCustomer(name: string) {
  return useDrizzle().insert(tables.customers).values({ name })
}
