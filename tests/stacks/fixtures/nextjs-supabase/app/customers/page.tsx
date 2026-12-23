import { getCustomers } from '@/lib/customers'
import { CustomerForm } from '@/components/customer-form'

export default async function CustomersPage() {
  const customers = await getCustomers()
  return (
    <main>
      <ul>{customers.map((c) => <li key={c.id}>{c.name}</li>)}</ul>
      <CustomerForm />
    </main>
  )
}
