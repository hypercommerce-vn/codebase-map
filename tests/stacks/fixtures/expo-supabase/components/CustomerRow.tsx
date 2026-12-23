import { Text } from 'react-native'

export default function CustomerRow({ customer }: { customer: { name: string } }) {
  return <Text>{customer.name}</Text>
}
