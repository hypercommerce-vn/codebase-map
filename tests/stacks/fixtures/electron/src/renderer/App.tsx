import { useEffect, useState } from 'react'
import CustomerForm from './CustomerForm'

export default function App() {
  const [customers, setCustomers] = useState<any[]>([])

  const loadCustomers = async () => {
    setCustomers(await window.api.listCustomers())
  }

  useEffect(() => {
    loadCustomers()
  }, [])

  return (
    <div>
      {customers.map((c) => <p key={c.id}>{c.name}</p>)}
      <CustomerForm onSaved={loadCustomers} />
    </div>
  )
}
