import { createServerFn } from '@tanstack/react-start'

export const loginFn = createServerFn({ method: 'POST' })
  .validator((d: { email: string }) => d)
  .handler(async ({ data }) => ({ token: data.email }))
