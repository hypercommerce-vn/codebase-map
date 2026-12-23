'use client'

import { useState } from 'react'

export function CustomerForm() {
  const [name, setName] = useState('')

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    await fetch('/api/customers', {
      method: 'POST',
      body: JSON.stringify({ name, email: `${name}@x.com` }),
    })
  }

  return (
    <form onSubmit={handleSubmit}>
      <input value={name} onChange={(e) => setName(e.target.value)} />
    </form>
  )
}
