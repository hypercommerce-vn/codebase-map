import { json } from '@sveltejs/kit'
import type { RequestHandler } from './$types'
import { listCustomers, createCustomer } from '$lib/server/customers'

export const GET: RequestHandler = async () => {
  return json(await listCustomers())
}

export const POST: RequestHandler = async ({ request }) => {
  const { name } = await request.json()
  return json(await createCustomer(name), { status: 201 })
}
