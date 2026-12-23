import { useEffect, useState } from 'react'
import CustomerForm from './CustomerForm'

export default function App() {
  const [customers, setCustomers] = useState([])

  const load = async () => {
    const res = await fetch('/api/customers')
    setCustomers(await res.json())
  }

  useEffect(() => {
    load()
  }, [])

  return (
    <div>
      {customers.map((c) => <p key={c.id}>{c.name}</p>)}
      <CustomerForm onSaved={load} />
    </div>
  )
}
