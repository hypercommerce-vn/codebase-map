import { useState } from 'react'
import { Button, TextInput, View } from 'react-native'
import { router } from 'expo-router'
import { addCustomer } from '@/lib/customers'

export default function NewCustomerScreen() {
  const [name, setName] = useState('')

  const save = async () => {
    await addCustomer(name, `${name}@x.com`)
    router.back()
  }

  return (
    <View>
      <TextInput value={name} onChangeText={setName} />
      <Button title="Save" onPress={save} />
    </View>
  )
}
