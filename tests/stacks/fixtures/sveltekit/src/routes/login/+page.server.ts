import { redirect } from '@sveltejs/kit'

export const actions = {
  default: async ({ cookies }) => {
    cookies.set('session', 'x', { path: '/' })
    redirect(303, '/customers')
  },
}
