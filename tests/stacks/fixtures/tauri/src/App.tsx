import { useEffect, useState } from 'react'
import { invoke } from '@tauri-apps/api/core'
import CustomerForm from './CustomerForm'

export default function App() {
  const [customers, setCustomers] = useState<any[]>([])

  const loadCustomers = async () => {
    setCustomers(await invoke('get_customers'))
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
