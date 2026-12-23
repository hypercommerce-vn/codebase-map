import { useEffect, useState } from 'react'
import { getCustomers, createCustomer } from './api'

export default function CustomersPage() {
  const [items, setItems] = useState([])

  useEffect(() => {
    getCustomers().then(setItems)
  }, [])

  const handleAdd = async () => {
    await createCustomer('a', 'a@x.com')
  }

  return <button onClick={handleAdd}>Add {items.length}</button>
}
