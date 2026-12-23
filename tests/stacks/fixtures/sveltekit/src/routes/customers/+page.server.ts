import type { PageServerLoad, Actions } from './$types'
import { listCustomers, createCustomer } from '$lib/server/customers'

export const load: PageServerLoad = async () => {
  return { customers: await listCustomers() }
}

export const actions: Actions = {
  create: async ({ request }) => {
    const form = await request.formData()
    await createCustomer(String(form.get('name')))
  },
}
