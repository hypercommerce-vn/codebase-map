import { createFileRoute, useRouter } from '@tanstack/react-router'
import { getCustomers, createCustomer } from '~/server/customers'

export const Route = createFileRoute('/customers')({
  loader: () => getCustomers(),
  component: CustomersPage,
})

function CustomersPage() {
  const data = Route.useLoaderData()
  const router = useRouter()

  const handleAdd = async () => {
    await createCustomer({ data: { name: 'a' } })
    router.invalidate()
  }

  return <button onClick={handleAdd}>{data.length}</button>
}
