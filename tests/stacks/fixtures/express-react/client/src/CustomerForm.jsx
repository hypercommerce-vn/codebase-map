export default function CustomerForm({ onSaved }) {
  async function submit(e) {
    e.preventDefault()
    await fetch('/api/customers', { method: 'POST', body: new FormData(e.target) })
    onSaved()
  }
  return <form onSubmit={submit}><input name="name" /></form>
}
