import { Button, View } from 'react-native'
import { supabase } from '@/lib/supabase'

export default function LoginScreen() {
  async function signIn() {
    await supabase.auth.signInWithPassword({ email: 'a@b.com', password: 'x' })
  }

  return (
    <View>
      <Button title="Sign in" onPress={signIn} />
    </View>
  )
}
