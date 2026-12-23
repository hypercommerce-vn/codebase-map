import { useState } from 'react'
import { useCustomers, useCreateCustomer } from '@/hooks/useCustomers'

const Customers = () => {
  const { data } = useCustomers()
  const create = useCreateCustomer()
  const [name, setName] = useState('')

  const onSubmit = () => {
    create.mutate({ name, email: name + '@x.com' })
  }

  return (
    <div>
      {data?.map((c) => <p key={c.id}>{c.name}</p>)}
      <input value={name} onChange={(e) => setName(e.target.value)} />
      <button onClick={onSubmit}>Add</button>
    </div>
  )
}

export default Customers
