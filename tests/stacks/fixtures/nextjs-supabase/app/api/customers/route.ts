import { NextResponse } from 'next/server'
import { getCustomers, insertCustomer } from '@/lib/customers'

export async function GET() {
  const customers = await getCustomers()
  return NextResponse.json(customers)
}

export async function POST(request: Request) {
  const body = await request.json()
  const customer = await insertCustomer(body.name, body.email)
  return NextResponse.json(customer, { status: 201 })
}
