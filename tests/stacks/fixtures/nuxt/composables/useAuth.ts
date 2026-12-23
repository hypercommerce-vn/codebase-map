export function useAuth() {
  async function login(email: string, password: string) {
    await $fetch('/api/login', { method: 'POST', body: { email, password } })
  }
  return { login }
}
