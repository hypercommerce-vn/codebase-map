import { createFileRoute } from '@tanstack/react-router'
import { loginFn } from '~/server/auth'

export const Route = createFileRoute('/login')({
  component: LoginPage,
})

function LoginPage() {
  return <button onClick={() => loginFn({ data: { email: 'a@b.com' } })}>Login</button>
}
