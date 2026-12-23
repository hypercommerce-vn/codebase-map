import { useState } from 'react'
import { invoke } from '@tauri-apps/api/core'

export default function CustomerForm({ onSaved }: { onSaved: () => void }) {
  const [name, setName] = useState('')

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    await invoke('add_customer', { name, email: `${name}@x.com` })
    onSaved()
  }

  return (
    <form onSubmit={handleSubmit}>
      <input value={name} onChange={(e) => setName(e.target.value)} />
    </form>
  )
}
