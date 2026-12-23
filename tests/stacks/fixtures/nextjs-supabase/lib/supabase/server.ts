import { createServerClient } from '@supabase/ssr'
import { cookies } from 'next/headers'

export async function createClient() {
  const cookieStore = await cookies()
  return createServerClient(process.env.URL!, process.env.KEY!, {
    cookies: { getAll: () => cookieStore.getAll() },
  })
}
