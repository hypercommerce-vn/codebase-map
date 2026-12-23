import { login } from './actions'

export default function LoginPage() {
  return (
    <form action={login}>
      <input name="email" type="email" />
      <input name="password" type="password" />
      <button type="submit">Sign in</button>
    </form>
  )
}
