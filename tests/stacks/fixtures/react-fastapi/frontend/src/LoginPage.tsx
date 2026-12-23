import { login } from './api'

export default function LoginPage() {
  const onSubmit = async () => {
    await login('a@b.com', 'x')
  }
  return <button onClick={onSubmit}>Login</button>
}
