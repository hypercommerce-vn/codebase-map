import { drizzle } from 'drizzle-orm/node-postgres'
import { pgTable, text } from 'drizzle-orm/pg-core'

export const customers = pgTable('customers', { name: text('name') })
export const db = drizzle(process.env.DATABASE_URL!)
