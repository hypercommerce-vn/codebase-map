import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { supabase } from '@/integrations/supabase/client'

export const fetchCustomers = async () => {
  const { data, error } = await supabase.from('customers').select('*')
  if (error) throw error
  return data
}

export function useCustomers() {
  return useQuery({ queryKey: ['customers'], queryFn: fetchCustomers })
}

export function useCreateCustomer() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (input: { name: string; email: string }) => {
      const { error } = await supabase.functions.invoke('create-customer', { body: input })
      if (error) throw error
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['customers'] }),
  })
}
