export interface Customer {
  id: number
  name: string
  email: string
}

declare global {
  interface Window {
    api: {
      listCustomers: () => Promise<Customer[]>
      createCustomer: (name: string, email: string) => Promise<void>
    }
  }
}
