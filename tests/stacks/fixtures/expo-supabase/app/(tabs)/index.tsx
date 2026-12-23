import { useEffect, useState } from 'react'
import { FlatList, Text, View } from 'react-native'
import { listCustomers } from '@/lib/customers'
import CustomerRow from '@/components/CustomerRow'

export default function HomeScreen() {
  const [items, setItems] = useState<any[]>([])

  useEffect(() => {
    listCustomers().then(setItems)
  }, [])

  return (
    <View>
      <FlatList data={items} renderItem={({ item }) => <CustomerRow customer={item} />} />
    </View>
  )
}
