import { createFileRoute } from '@tanstack/react-router'
import { findCustomers } from '~/server/customers'

export const Route = createFileRoute('/api/customers')({
  server: {
    handlers: {
      GET: async () => Response.json(await findCustomers()),
    },
  },
})
