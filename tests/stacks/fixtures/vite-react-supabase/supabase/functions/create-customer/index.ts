import { createClient } from 'https://esm.sh/@supabase/supabase-js@2'

const corsHeaders = { 'Access-Control-Allow-Origin': '*' }

function validate(body: { name?: string; email?: string }) {
  return Boolean(body.name && body.email)
}

Deno.serve(async (req) => {
  if (req.method === 'OPTIONS') return new Response(null, { headers: corsHeaders })
  const supabase = createClient(Deno.env.get('SUPABASE_URL')!, Deno.env.get('KEY')!)
  const body = await req.json()
  if (!validate(body)) return new Response('bad', { status: 400 })
  await supabase.from('customers').insert(body)
  return new Response('ok', { headers: corsHeaders })
})
