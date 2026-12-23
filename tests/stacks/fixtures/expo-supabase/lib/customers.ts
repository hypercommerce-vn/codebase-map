import { supabase } from './supabase'

export async function listCustomers() {
  const { data } = await supabase.from('customers').select('*')
  return data ?? []
}

export async function addCustomer(name: string, email: string) {
  await supabase.from('customers').insert({ name, email })
}
