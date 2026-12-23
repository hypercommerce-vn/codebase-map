import { createClient } from '@supabase/supabase-js'
import AsyncStorage from '@react-native-async-storage/async-storage'

export const supabase = createClient(process.env.EXPO_PUBLIC_URL!, process.env.EXPO_PUBLIC_KEY!, {
  auth: { storage: AsyncStorage },
})
