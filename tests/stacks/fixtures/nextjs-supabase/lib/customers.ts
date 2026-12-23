import { createClient } from '@/lib/supabase/server'

export async function getCustomers() {
  const supabase = await createClient()
  const { data, error } = await supabase.from('customers').select('*')
  if (error) throw error
  return data
}

export async function insertCustomer(name: string, email: string) {
  const supabase = await createClient()
  const { data, error } = await supabase.from('customers').insert({ name, email }).select().single()
  if (error) throw error
  return data
}
