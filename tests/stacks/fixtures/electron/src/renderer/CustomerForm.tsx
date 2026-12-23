import { useState } from 'react'

export default function CustomerForm({ onSaved }: { onSaved: () => void }) {
  const [name, setName] = useState('')

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    await window.api.createCustomer(name, `${name}@x.com`)
    onSaved()
  }

  return (
    <form onSubmit={handleSubmit}>
      <input value={name} onChange={(e) => setName(e.target.value)} />
    </form>
  )
}
