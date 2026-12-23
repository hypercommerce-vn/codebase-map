# HC-AI | ticket: FDD-TOOL-CODEMAP
"""Sinh fixture viết tay + expected.json (ghi TRƯỚC khi chạy CBM)."""
import json, shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent / "fixtures"
FX = {}


def fx(name, files, functions, calls, endpoints, screens, links, tables, core):
    """functions: 'file:Name'; calls: 'file:A>file:B' (chỉ lời gọi nội bộ, gồm JSX)."""
    FX[name] = dict(files=files, exp=dict(
        functions=functions.split(), calls=calls.split(),
        endpoints=endpoints, screens=screens.split(), links=links,
        tables=tables, core=core))


SQL = """create table customers (
  id uuid primary key default gen_random_uuid(),
  name text not null,
  email text not null,
  owner_id uuid references auth.users(id)
);
alter table customers enable row level security;
create policy "owner_read" on customers for select using (auth.uid() = owner_id);
create policy "owner_insert" on customers for insert with check (auth.uid() = owner_id);
"""

# 1 -------------------------------------------------------------------------
fx("nextjs-supabase", {
"tsconfig.json": '{"compilerOptions": {"paths": {"@/*": ["./*"]}}}\n',
"lib/supabase/server.ts": """import { createServerClient } from '@supabase/ssr'
import { cookies } from 'next/headers'

export async function createClient() {
  const cookieStore = await cookies()
  return createServerClient(process.env.URL!, process.env.KEY!, {
    cookies: { getAll: () => cookieStore.getAll() },
  })
}
""",
"lib/customers.ts": """import { createClient } from '@/lib/supabase/server'

export async function getCustomers() {
  const supabase = await createClient()
  const { data, error } = await supabase.from('customers').select('*')
  if (error) throw error
  return data
}

export async function insertCustomer(name: string, email: string) {
  const supabase = await createClient()
  const { data, error } = await supabase.from('customers').insert({ name, email }).select().single()
  if (error) throw error
  return data
}
""",
"app/api/customers/route.ts": """import { NextResponse } from 'next/server'
import { getCustomers, insertCustomer } from '@/lib/customers'

export async function GET() {
  const customers = await getCustomers()
  return NextResponse.json(customers)
}

export async function POST(request: Request) {
  const body = await request.json()
  const customer = await insertCustomer(body.name, body.email)
  return NextResponse.json(customer, { status: 201 })
}
""",
"app/login/actions.ts": """'use server'

import { redirect } from 'next/navigation'
import { createClient } from '@/lib/supabase/server'

export async function login(formData: FormData) {
  const supabase = await createClient()
  const { error } = await supabase.auth.signInWithPassword({
    email: formData.get('email') as string,
    password: formData.get('password') as string,
  })
  if (error) redirect('/login?error=1')
  redirect('/customers')
}
""",
"app/login/page.tsx": """import { login } from './actions'

export default function LoginPage() {
  return (
    <form action={login}>
      <input name="email" type="email" />
      <input name="password" type="password" />
      <button type="submit">Sign in</button>
    </form>
  )
}
""",
"app/customers/page.tsx": """import { getCustomers } from '@/lib/customers'
import { CustomerForm } from '@/components/customer-form'

export default async function CustomersPage() {
  const customers = await getCustomers()
  return (
    <main>
      <ul>{customers.map((c) => <li key={c.id}>{c.name}</li>)}</ul>
      <CustomerForm />
    </main>
  )
}
""",
"components/customer-form.tsx": """'use client'

import { useState } from 'react'

export function CustomerForm() {
  const [name, setName] = useState('')

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    await fetch('/api/customers', {
      method: 'POST',
      body: JSON.stringify({ name, email: `${name}@x.com` }),
    })
  }

  return (
    <form onSubmit={handleSubmit}>
      <input value={name} onChange={(e) => setName(e.target.value)} />
    </form>
  )
}
""",
"supabase/migrations/0001_customers.sql": SQL,
},
"""lib/supabase/server.ts:createClient lib/customers.ts:getCustomers lib/customers.ts:insertCustomer
app/api/customers/route.ts:GET app/api/customers/route.ts:POST app/login/actions.ts:login
app/login/page.tsx:LoginPage app/customers/page.tsx:CustomersPage
components/customer-form.tsx:CustomerForm components/customer-form.tsx:handleSubmit""",
"""lib/customers.ts:getCustomers>lib/supabase/server.ts:createClient
lib/customers.ts:insertCustomer>lib/supabase/server.ts:createClient
app/api/customers/route.ts:GET>lib/customers.ts:getCustomers
app/api/customers/route.ts:POST>lib/customers.ts:insertCustomer
app/login/actions.ts:login>lib/supabase/server.ts:createClient
app/login/page.tsx:LoginPage>app/login/actions.ts:login
app/customers/page.tsx:CustomersPage>lib/customers.ts:getCustomers
app/customers/page.tsx:CustomersPage>components/customer-form.tsx:CustomerForm
components/customer-form.tsx:CustomerForm>components/customer-form.tsx:handleSubmit""",
[["GET", "/api/customers"], ["POST", "/api/customers"]],
"app/login/page.tsx:LoginPage app/customers/page.tsx:CustomersPage",
[["components/customer-form.tsx:handleSubmit", "app/api/customers/route.ts:POST"]],
[["lib/customers.ts:getCustomers", "customers"], ["lib/customers.ts:insertCustomer", "customers"]],
"lib/customers.ts:getCustomers")

# 2 -------------------------------------------------------------------------
fx("vite-react-supabase", {
"tsconfig.json": '{"compilerOptions": {"baseUrl": ".", "paths": {"@/*": ["./src/*"]}}}\n',
"src/integrations/supabase/client.ts": """import { createClient } from '@supabase/supabase-js'

export const supabase = createClient(import.meta.env.VITE_URL, import.meta.env.VITE_KEY)
""",
"src/hooks/useCustomers.ts": """import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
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
""",
"src/pages/Customers.tsx": """import { useState } from 'react'
import { useCustomers, useCreateCustomer } from '@/hooks/useCustomers'

const Customers = () => {
  const { data } = useCustomers()
  const create = useCreateCustomer()
  const [name, setName] = useState('')

  const onSubmit = () => {
    create.mutate({ name, email: name + '@x.com' })
  }

  return (
    <div>
      {data?.map((c) => <p key={c.id}>{c.name}</p>)}
      <input value={name} onChange={(e) => setName(e.target.value)} />
      <button onClick={onSubmit}>Add</button>
    </div>
  )
}

export default Customers
""",
"src/pages/Login.tsx": """import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { supabase } from '@/integrations/supabase/client'

const Login = () => {
  const navigate = useNavigate()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')

  const handleLogin = async () => {
    const { error } = await supabase.auth.signInWithPassword({ email, password })
    if (!error) navigate('/customers')
  }

  return <button onClick={handleLogin}>Login</button>
}

export default Login
""",
"src/App.tsx": """import { BrowserRouter, Routes, Route } from 'react-router-dom'
import Customers from './pages/Customers'
import Login from './pages/Login'

const App = () => (
  <BrowserRouter>
    <Routes>
      <Route path="/customers" element={<Customers />} />
      <Route path="/login" element={<Login />} />
    </Routes>
  </BrowserRouter>
)

export default App
""",
"supabase/functions/create-customer/index.ts": """import { createClient } from 'https://esm.sh/@supabase/supabase-js@2'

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
""",
"supabase/migrations/0001_customers.sql": SQL,
},
"""src/hooks/useCustomers.ts:fetchCustomers src/hooks/useCustomers.ts:useCustomers
src/hooks/useCustomers.ts:useCreateCustomer src/pages/Customers.tsx:Customers src/pages/Customers.tsx:onSubmit
src/pages/Login.tsx:Login src/pages/Login.tsx:handleLogin src/App.tsx:App
supabase/functions/create-customer/index.ts:validate""",
"""src/hooks/useCustomers.ts:useCustomers>src/hooks/useCustomers.ts:fetchCustomers
src/pages/Customers.tsx:Customers>src/hooks/useCustomers.ts:useCustomers
src/pages/Customers.tsx:Customers>src/hooks/useCustomers.ts:useCreateCustomer
src/pages/Customers.tsx:Customers>src/pages/Customers.tsx:onSubmit
src/pages/Login.tsx:Login>src/pages/Login.tsx:handleLogin
src/App.tsx:App>src/pages/Customers.tsx:Customers
src/App.tsx:App>src/pages/Login.tsx:Login""",
[["POST", "/functions/v1/create-customer"]],
"src/pages/Customers.tsx:Customers src/pages/Login.tsx:Login",
[["src/hooks/useCustomers.ts:useCreateCustomer", "supabase/functions/create-customer/index.ts"]],
[["src/hooks/useCustomers.ts:fetchCustomers", "customers"], ["supabase/functions/create-customer/index.ts", "customers"]],
"src/hooks/useCustomers.ts:fetchCustomers")

# 3 -------------------------------------------------------------------------
fx("expo-supabase", {
"tsconfig.json": '{"compilerOptions": {"paths": {"@/*": ["./*"]}}}\n',
"lib/supabase.ts": """import { createClient } from '@supabase/supabase-js'
import AsyncStorage from '@react-native-async-storage/async-storage'

export const supabase = createClient(process.env.EXPO_PUBLIC_URL!, process.env.EXPO_PUBLIC_KEY!, {
  auth: { storage: AsyncStorage },
})
""",
"lib/customers.ts": """import { supabase } from './supabase'

export async function listCustomers() {
  const { data } = await supabase.from('customers').select('*')
  return data ?? []
}

export async function addCustomer(name: string, email: string) {
  await supabase.from('customers').insert({ name, email })
}
""",
"app/_layout.tsx": """import { Stack } from 'expo-router'

export default function RootLayout() {
  return <Stack screenOptions={{ headerShown: false }} />
}
""",
"app/(tabs)/index.tsx": """import { useEffect, useState } from 'react'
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
""",
"app/(tabs)/new.tsx": """import { useState } from 'react'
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
""",
"app/login.tsx": """import { Button, View } from 'react-native'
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
""",
"components/CustomerRow.tsx": """import { Text } from 'react-native'

export default function CustomerRow({ customer }: { customer: { name: string } }) {
  return <Text>{customer.name}</Text>
}
""",
},
"""lib/customers.ts:listCustomers lib/customers.ts:addCustomer app/_layout.tsx:RootLayout
app/(tabs)/index.tsx:HomeScreen app/(tabs)/new.tsx:NewCustomerScreen app/(tabs)/new.tsx:save
app/login.tsx:LoginScreen app/login.tsx:signIn components/CustomerRow.tsx:CustomerRow""",
"""app/(tabs)/index.tsx:HomeScreen>lib/customers.ts:listCustomers
app/(tabs)/index.tsx:HomeScreen>components/CustomerRow.tsx:CustomerRow
app/(tabs)/new.tsx:NewCustomerScreen>app/(tabs)/new.tsx:save
app/(tabs)/new.tsx:save>lib/customers.ts:addCustomer
app/login.tsx:LoginScreen>app/login.tsx:signIn""",
[], "app/(tabs)/index.tsx:HomeScreen app/(tabs)/new.tsx:NewCustomerScreen app/login.tsx:LoginScreen", [],
[["lib/customers.ts:listCustomers", "customers"], ["lib/customers.ts:addCustomer", "customers"]],
"lib/customers.ts:listCustomers")

# 4 -------------------------------------------------------------------------
fx("react-fastapi", {
"frontend/src/api.ts": """export async function getCustomers() {
  const res = await fetch('/api/customers')
  return res.json()
}

export async function createCustomer(name: string, email: string) {
  const res = await fetch('/api/customers', { method: 'POST', body: JSON.stringify({ name, email }) })
  return res.json()
}

export async function login(email: string, password: string) {
  const res = await fetch('/api/auth/login', { method: 'POST', body: JSON.stringify({ email, password }) })
  return res.json()
}
""",
"frontend/src/CustomersPage.tsx": """import { useEffect, useState } from 'react'
import { getCustomers, createCustomer } from './api'

export default function CustomersPage() {
  const [items, setItems] = useState([])

  useEffect(() => {
    getCustomers().then(setItems)
  }, [])

  const handleAdd = async () => {
    await createCustomer('a', 'a@x.com')
  }

  return <button onClick={handleAdd}>Add {items.length}</button>
}
""",
"frontend/src/LoginPage.tsx": """import { login } from './api'

export default function LoginPage() {
  const onSubmit = async () => {
    await login('a@b.com', 'x')
  }
  return <button onClick={onSubmit}>Login</button>
}
""",
"backend/app/__init__.py": "",
"backend/app/main.py": """from fastapi import FastAPI

from app.routers import auth, customers

app = FastAPI()
app.include_router(customers.router, prefix="/api/customers")
app.include_router(auth.router, prefix="/api/auth")
""",
"backend/app/database.py": """from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

engine = create_engine("sqlite:///./app.db")
SessionLocal = sessionmaker(bind=engine)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
""",
"backend/app/models.py": """from sqlalchemy import Column, Integer, String

from app.database import Base


class Customer(Base):
    __tablename__ = "customers"

    id = Column(Integer, primary_key=True)
    name = Column(String)
    email = Column(String)
""",
"backend/app/services.py": """from sqlalchemy.orm import Session

from app.models import Customer


def list_customers(db: Session):
    return db.query(Customer).all()


def create_customer(db: Session, name: str, email: str):
    customer = Customer(name=name, email=email)
    db.add(customer)
    db.commit()
    return customer
""",
"backend/app/routers/__init__.py": "",
"backend/app/routers/customers.py": """from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app import services
from app.database import get_db

router = APIRouter()


@router.get("/")
def read_customers(db: Session = Depends(get_db)):
    return services.list_customers(db)


@router.post("/", status_code=201)
def add_customer(payload: dict, db: Session = Depends(get_db)):
    return services.create_customer(db, payload["name"], payload["email"])
""",
"backend/app/routers/auth.py": """from fastapi import APIRouter, HTTPException

router = APIRouter()


def verify_password(email: str, password: str) -> bool:
    return bool(email and password)


@router.post("/login")
def login(payload: dict):
    if not verify_password(payload["email"], payload["password"]):
        raise HTTPException(401)
    return {"token": "x"}
""",
},
"""frontend/src/api.ts:getCustomers frontend/src/api.ts:createCustomer frontend/src/api.ts:login
frontend/src/CustomersPage.tsx:CustomersPage frontend/src/CustomersPage.tsx:handleAdd
frontend/src/LoginPage.tsx:LoginPage frontend/src/LoginPage.tsx:onSubmit
backend/app/database.py:get_db backend/app/models.py:Customer
backend/app/services.py:list_customers backend/app/services.py:create_customer
backend/app/routers/customers.py:read_customers backend/app/routers/customers.py:add_customer
backend/app/routers/auth.py:verify_password backend/app/routers/auth.py:login""",
"""frontend/src/CustomersPage.tsx:CustomersPage>frontend/src/api.ts:getCustomers
frontend/src/CustomersPage.tsx:CustomersPage>frontend/src/CustomersPage.tsx:handleAdd
frontend/src/CustomersPage.tsx:handleAdd>frontend/src/api.ts:createCustomer
frontend/src/LoginPage.tsx:LoginPage>frontend/src/LoginPage.tsx:onSubmit
frontend/src/LoginPage.tsx:onSubmit>frontend/src/api.ts:login
backend/app/services.py:list_customers>backend/app/models.py:Customer
backend/app/services.py:create_customer>backend/app/models.py:Customer
backend/app/routers/customers.py:read_customers>backend/app/services.py:list_customers
backend/app/routers/customers.py:read_customers>backend/app/database.py:get_db
backend/app/routers/customers.py:add_customer>backend/app/services.py:create_customer
backend/app/routers/customers.py:add_customer>backend/app/database.py:get_db
backend/app/routers/auth.py:login>backend/app/routers/auth.py:verify_password""",
[["GET", "/api/customers"], ["POST", "/api/customers"], ["POST", "/api/auth/login"]],
"frontend/src/CustomersPage.tsx:CustomersPage frontend/src/LoginPage.tsx:LoginPage",
[["frontend/src/api.ts:getCustomers", "backend/app/routers/customers.py:read_customers"],
 ["frontend/src/api.ts:createCustomer", "backend/app/routers/customers.py:add_customer"],
 ["frontend/src/api.ts:login", "backend/app/routers/auth.py:login"]],
[["backend/app/services.py:list_customers", "customers"], ["backend/app/services.py:create_customer", "customers"]],
"backend/app/services.py:list_customers")

# 5 -------------------------------------------------------------------------
fx("express-react", {
"server/db.js": """const { Pool } = require('pg')
const pool = new Pool()
module.exports = pool
""",
"server/services/customerService.js": """const pool = require('../db')

async function listCustomers() {
  const { rows } = await pool.query('SELECT * FROM customers')
  return rows
}

async function createCustomer(name, email) {
  const { rows } = await pool.query('INSERT INTO customers(name,email) VALUES($1,$2) RETURNING *', [name, email])
  return rows[0]
}

module.exports = { listCustomers, createCustomer }
""",
"server/controllers/customerController.js": """const { listCustomers, createCustomer } = require('../services/customerService')

const getCustomers = async (req, res) => {
  res.json(await listCustomers())
}

const postCustomer = async (req, res) => {
  res.status(201).json(await createCustomer(req.body.name, req.body.email))
}

module.exports = { getCustomers, postCustomer }
""",
"server/routes/customers.js": """const express = require('express')
const { getCustomers, postCustomer } = require('../controllers/customerController')

const router = express.Router()

router.get('/customers', getCustomers)
router.post('/customers', postCustomer)

module.exports = router
""",
"server/index.js": """const express = require('express')
const customers = require('./routes/customers')

const app = express()
app.use(express.json())
app.use('/api', customers)

app.post('/api/login', async (req, res) => {
  res.json({ token: 'x' })
})

app.listen(3000)
""",
"client/src/App.jsx": """import { useEffect, useState } from 'react'
import CustomerForm from './CustomerForm'

export default function App() {
  const [customers, setCustomers] = useState([])

  const load = async () => {
    const res = await fetch('/api/customers')
    setCustomers(await res.json())
  }

  useEffect(() => {
    load()
  }, [])

  return (
    <div>
      {customers.map((c) => <p key={c.id}>{c.name}</p>)}
      <CustomerForm onSaved={load} />
    </div>
  )
}
""",
"client/src/CustomerForm.jsx": """export default function CustomerForm({ onSaved }) {
  async function submit(e) {
    e.preventDefault()
    await fetch('/api/customers', { method: 'POST', body: new FormData(e.target) })
    onSaved()
  }
  return <form onSubmit={submit}><input name="name" /></form>
}
""",
},
"""server/services/customerService.js:listCustomers server/services/customerService.js:createCustomer
server/controllers/customerController.js:getCustomers server/controllers/customerController.js:postCustomer
client/src/App.jsx:App client/src/App.jsx:load client/src/CustomerForm.jsx:CustomerForm
client/src/CustomerForm.jsx:submit""",
"""server/controllers/customerController.js:getCustomers>server/services/customerService.js:listCustomers
server/controllers/customerController.js:postCustomer>server/services/customerService.js:createCustomer
client/src/App.jsx:App>client/src/App.jsx:load
client/src/App.jsx:App>client/src/CustomerForm.jsx:CustomerForm
client/src/CustomerForm.jsx:CustomerForm>client/src/CustomerForm.jsx:submit""",
[["GET", "/api/customers"], ["POST", "/api/customers"], ["POST", "/api/login"]],
"client/src/App.jsx:App",
[["client/src/App.jsx:load", "server/controllers/customerController.js:getCustomers"],
 ["client/src/CustomerForm.jsx:submit", "server/controllers/customerController.js:postCustomer"]],
[["server/services/customerService.js:listCustomers", "customers"], ["server/services/customerService.js:createCustomer", "customers"]],
"server/services/customerService.js:listCustomers")

# 6 -------------------------------------------------------------------------
fx("streamlit", {
"app.py": """import streamlit as st

from helpers import add_customer, check_login, list_customers

st.title("Customers")

if "user" not in st.session_state:
    email = st.text_input("Email")
    password = st.text_input("Password", type="password")
    if st.button("Login") and check_login(email, password):
        st.session_state.user = email
    st.stop()

st.dataframe(list_customers())

with st.form("new"):
    name = st.text_input("Name")
    mail = st.text_input("Customer email")
    if st.form_submit_button("Add"):
        add_customer(name, mail)
        st.rerun()
""",
"helpers.py": """import sqlite3


def get_conn():
    return sqlite3.connect("app.db")


def list_customers():
    with get_conn() as conn:
        return conn.execute("SELECT * FROM customers").fetchall()


def add_customer(name, email):
    with get_conn() as conn:
        conn.execute("INSERT INTO customers (name, email) VALUES (?, ?)", (name, email))


def check_login(email, password):
    return bool(email and password)
""",
"requirements.txt": "streamlit\n",
},
"helpers.py:get_conn helpers.py:list_customers helpers.py:add_customer helpers.py:check_login",
# app.py chạy top-level: caller là chính tệp app.py
"""helpers.py:list_customers>helpers.py:get_conn helpers.py:add_customer>helpers.py:get_conn
app.py:<module>>helpers.py:list_customers app.py:<module>>helpers.py:add_customer app.py:<module>>helpers.py:check_login""",
[], "app.py:<module>", [],
[["helpers.py:list_customers", "customers"], ["helpers.py:add_customer", "customers"]],
"helpers.py:list_customers")

# 7 -------------------------------------------------------------------------
fx("nuxt", {
"pages/customers.vue": """<script setup lang="ts">
import type { Customer } from '~/types'
const { data: customers, refresh } = await useFetch<Customer[]>('/api/customers')
const name = ref('')

async function createCustomer() {
  await $fetch('/api/customers', { method: 'POST', body: { name: name.value } })
  await refresh()
}
</script>

<template>
  <CustomerList :items="customers" />
  <input v-model="name" />
  <button @click="createCustomer">Add</button>
</template>
""",
"pages/login.vue": """<script setup lang="ts">
const { login } = useAuth()
const onSubmit = () => login('a@b.com', 'x')
</script>

<template>
  <form @submit.prevent="onSubmit"><button>Login</button></form>
</template>
""",
"components/CustomerList.vue": """<script setup lang="ts">
defineProps<{ items: any[] | null }>()
</script>

<template>
  <ul><li v-for="c in items" :key="c.id">{{ c.name }}</li></ul>
</template>
""",
"composables/useAuth.ts": """export function useAuth() {
  async function login(email: string, password: string) {
    await $fetch('/api/login', { method: 'POST', body: { email, password } })
  }
  return { login }
}
""",
"server/utils/customers.ts": """export async function findCustomers() {
  return useDrizzle().select().from(tables.customers)
}

export async function insertCustomer(name: string) {
  return useDrizzle().insert(tables.customers).values({ name })
}
""",
"server/api/customers.get.ts": """export default defineEventHandler(async () => {
  return findCustomers()
})
""",
"server/api/customers.post.ts": """export default defineEventHandler(async (event) => {
  const body = await readBody(event)
  return insertCustomer(body.name)
})
""",
"server/api/login.post.ts": """export default defineEventHandler(async (event) => {
  return { token: 'x' }
})
""",
},
"""pages/customers.vue:createCustomer pages/customers.vue:customers pages/login.vue:onSubmit pages/login.vue:login
components/CustomerList.vue:CustomerList composables/useAuth.ts:useAuth composables/useAuth.ts:login
server/utils/customers.ts:findCustomers server/utils/customers.ts:insertCustomer""",
"""pages/customers.vue:customers>components/CustomerList.vue:CustomerList
pages/login.vue:onSubmit>composables/useAuth.ts:login
pages/login.vue:login>composables/useAuth.ts:useAuth
server/api/customers.get.ts:<module>>server/utils/customers.ts:findCustomers
server/api/customers.post.ts:<module>>server/utils/customers.ts:insertCustomer""",
[["GET", "/api/customers"], ["POST", "/api/customers"], ["POST", "/api/login"]],
"pages/customers.vue:customers pages/login.vue:login",
[["pages/customers.vue:createCustomer", "server/api/customers.post.ts"]],
[["server/utils/customers.ts:findCustomers", "customers"]],
"server/utils/customers.ts:findCustomers")

# 8 -------------------------------------------------------------------------
fx("sveltekit", {
"src/lib/server/customers.ts": """import { db } from './db'

export async function listCustomers() {
  return db.customer.findMany()
}

export async function createCustomer(name: string) {
  return db.customer.create({ data: { name } })
}
""",
"src/lib/server/db.ts": """import { PrismaClient } from '@prisma/client'

export const db = new PrismaClient()
""",
"src/routes/customers/+page.server.ts": """import type { PageServerLoad, Actions } from './$types'
import { listCustomers, createCustomer } from '$lib/server/customers'

export const load: PageServerLoad = async () => {
  return { customers: await listCustomers() }
}

export const actions: Actions = {
  create: async ({ request }) => {
    const form = await request.formData()
    await createCustomer(String(form.get('name')))
  },
}
""",
"src/routes/customers/+page.svelte": """<script lang="ts">
  export let data
  async function refresh() {
    await fetch('/api/customers')
  }
</script>

<ul>{#each data.customers as c}<li>{c.name}</li>{/each}</ul>
<form method="POST" action="?/create"><input name="name" /></form>
<button on:click={refresh}>Refresh</button>
""",
"src/routes/api/customers/+server.ts": """import { json } from '@sveltejs/kit'
import type { RequestHandler } from './$types'
import { listCustomers, createCustomer } from '$lib/server/customers'

export const GET: RequestHandler = async () => {
  return json(await listCustomers())
}

export const POST: RequestHandler = async ({ request }) => {
  const { name } = await request.json()
  return json(await createCustomer(name), { status: 201 })
}
""",
"src/routes/login/+page.server.ts": """import { redirect } from '@sveltejs/kit'

export const actions = {
  default: async ({ cookies }) => {
    cookies.set('session', 'x', { path: '/' })
    redirect(303, '/customers')
  },
}
""",
"src/routes/login/+page.svelte": """<form method="POST"><input name="email" /><button>Login</button></form>
""",
},
"""src/lib/server/customers.ts:listCustomers src/lib/server/customers.ts:createCustomer
src/routes/customers/+page.server.ts:load src/routes/customers/+page.server.ts:create
src/routes/customers/+page.svelte:refresh src/routes/api/customers/+server.ts:GET
src/routes/api/customers/+server.ts:POST src/routes/login/+page.server.ts:default""",
"""src/routes/customers/+page.server.ts:load>src/lib/server/customers.ts:listCustomers
src/routes/customers/+page.server.ts:create>src/lib/server/customers.ts:createCustomer
src/routes/api/customers/+server.ts:GET>src/lib/server/customers.ts:listCustomers
src/routes/api/customers/+server.ts:POST>src/lib/server/customers.ts:createCustomer""",
[["GET", "/api/customers"], ["POST", "/api/customers"]],
"src/routes/customers/+page.svelte:+page src/routes/login/+page.svelte:+page",
[["src/routes/customers/+page.svelte:refresh", "src/routes/api/customers/+server.ts:GET"]],
[["src/lib/server/customers.ts:listCustomers", "customer"]],
"src/lib/server/customers.ts:listCustomers")

# 9 -------------------------------------------------------------------------
fx("flutter-firebase", {
"pubspec.yaml": "name: crm\n",
"lib/main.dart": """import 'package:flutter/material.dart';
import 'screens/login_screen.dart';

void main() => runApp(const CrmApp());

class CrmApp extends StatelessWidget {
  const CrmApp({super.key});
  @override
  Widget build(BuildContext context) => const MaterialApp(home: LoginScreen());
}
""",
"lib/services/customer_service.dart": """import 'package:cloud_firestore/cloud_firestore.dart';

class CustomerService {
  Stream<QuerySnapshot> listCustomers() {
    return FirebaseFirestore.instance.collection('customers').snapshots();
  }

  Future<void> createCustomer(String name) async {
    await FirebaseFirestore.instance.collection('customers').add({'name': name});
  }
}
""",
"lib/screens/customers_screen.dart": """import 'package:flutter/material.dart';
import '../services/customer_service.dart';

class CustomersScreen extends StatelessWidget {
  const CustomersScreen({super.key});
  @override
  Widget build(BuildContext context) {
    final service = CustomerService();
    return StreamBuilder(
      stream: service.listCustomers(),
      builder: (context, snap) => FloatingActionButton(onPressed: () => service.createCustomer('a')),
    );
  }
}
""",
"lib/screens/login_screen.dart": """import 'package:firebase_auth/firebase_auth.dart';
import 'package:flutter/material.dart';
import 'customers_screen.dart';

class LoginScreen extends StatelessWidget {
  const LoginScreen({super.key});

  Future<void> signIn(BuildContext context) async {
    await FirebaseAuth.instance.signInWithEmailAndPassword(email: 'a@b.com', password: 'x');
    Navigator.push(context, MaterialPageRoute(builder: (_) => const CustomersScreen()));
  }

  @override
  Widget build(BuildContext context) => ElevatedButton(onPressed: () => signIn(context), child: const Text('Login'));
}
""",
},
"""lib/main.dart:main lib/main.dart:CrmApp lib/services/customer_service.dart:CustomerService
lib/services/customer_service.dart:listCustomers lib/services/customer_service.dart:createCustomer
lib/screens/customers_screen.dart:CustomersScreen lib/screens/login_screen.dart:LoginScreen
lib/screens/login_screen.dart:signIn""",
"""lib/screens/customers_screen.dart:CustomersScreen>lib/services/customer_service.dart:listCustomers
lib/screens/customers_screen.dart:CustomersScreen>lib/services/customer_service.dart:createCustomer
lib/screens/login_screen.dart:LoginScreen>lib/screens/login_screen.dart:signIn
lib/screens/login_screen.dart:signIn>lib/screens/customers_screen.dart:CustomersScreen
lib/main.dart:main>lib/main.dart:CrmApp""",
[], "lib/screens/customers_screen.dart:CustomersScreen lib/screens/login_screen.dart:LoginScreen", [],
[["lib/services/customer_service.dart:listCustomers", "customers"]],
"lib/services/customer_service.dart:listCustomers")

# 10 ------------------------------------------------------------------------
fx("swiftui", {
"CRM/CRMApp.swift": """import SwiftUI

@main
struct CRMApp: App {
    var body: some Scene { WindowGroup { LoginView() } }
}
""",
"CRM/Customer.swift": """struct Customer: Identifiable, Codable {
    let id: Int
    let name: String
}
""",
"CRM/CustomerService.swift": """import Foundation

struct CustomerService {
    func listCustomers() async throws -> [Customer] {
        let url = URL(string: "https://api.example.com/api/customers")!
        let (data, _) = try await URLSession.shared.data(from: url)
        return try JSONDecoder().decode([Customer].self, from: data)
    }
}
""",
"CRM/CustomersView.swift": """import SwiftUI

struct CustomersView: View {
    @State private var customers: [Customer] = []
    let service = CustomerService()

    var body: some View {
        List(customers) { Text($0.name) }
            .task { await load() }
    }

    func load() async {
        customers = (try? await service.listCustomers()) ?? []
    }
}
""",
"CRM/LoginView.swift": """import SwiftUI

struct LoginView: View {
    @State private var loggedIn = false
    var body: some View {
        if loggedIn { CustomersView() } else { Button("Login") { signIn() } }
    }
    func signIn() { loggedIn = true }
}
""",
},
"""CRM/CRMApp.swift:CRMApp CRM/Customer.swift:Customer CRM/CustomerService.swift:CustomerService
CRM/CustomerService.swift:listCustomers CRM/CustomersView.swift:CustomersView CRM/CustomersView.swift:load
CRM/LoginView.swift:LoginView CRM/LoginView.swift:signIn""",
"""CRM/CustomersView.swift:load>CRM/CustomerService.swift:listCustomers
CRM/LoginView.swift:LoginView>CRM/CustomersView.swift:CustomersView
CRM/LoginView.swift:LoginView>CRM/LoginView.swift:signIn
CRM/CRMApp.swift:CRMApp>CRM/LoginView.swift:LoginView""",
[], "CRM/CustomersView.swift:CustomersView CRM/LoginView.swift:LoginView", [], [],
"CRM/CustomerService.swift:listCustomers")

# 11 ------------------------------------------------------------------------
fx("laravel", {
"routes/web.php": """<?php
use App\\Http\\Controllers\\CustomerController;
use App\\Http\\Controllers\\AuthController;
use Illuminate\\Support\\Facades\\Route;

Route::get('/customers', [CustomerController::class, 'index']);
Route::post('/customers', [CustomerController::class, 'store']);
Route::post('/login', [AuthController::class, 'login']);
""",
"app/Http/Controllers/CustomerController.php": """<?php
namespace App\\Http\\Controllers;

use App\\Models\\Customer;
use Illuminate\\Http\\Request;

class CustomerController extends Controller
{
    public function index()
    {
        return view('customers.index', ['customers' => Customer::all()]);
    }

    public function store(Request $request)
    {
        Customer::create($request->validate(['name' => 'required']));
        return redirect('/customers');
    }
}
""",
"app/Http/Controllers/AuthController.php": """<?php
namespace App\\Http\\Controllers;

use Illuminate\\Http\\Request;
use Illuminate\\Support\\Facades\\Auth;

class AuthController extends Controller
{
    public function login(Request $request)
    {
        Auth::attempt($request->only('email', 'password'));
        return redirect('/customers');
    }
}
""",
"app/Models/Customer.php": """<?php
namespace App\\Models;

use Illuminate\\Database\\Eloquent\\Model;

class Customer extends Model
{
    protected $fillable = ['name', 'email'];
}
""",
"resources/views/customers/index.blade.php": """<ul>@foreach($customers as $c)<li>{{ $c->name }}</li>@endforeach</ul>
<form method="POST" action="/customers">@csrf<input name="name"></form>
""",
},
"""app/Http/Controllers/CustomerController.php:CustomerController app/Http/Controllers/CustomerController.php:index
app/Http/Controllers/CustomerController.php:store app/Http/Controllers/AuthController.php:AuthController
app/Http/Controllers/AuthController.php:login app/Models/Customer.php:Customer""",
"""app/Http/Controllers/CustomerController.php:index>app/Models/Customer.php:Customer
app/Http/Controllers/CustomerController.php:store>app/Models/Customer.php:Customer""",
[["GET", "/customers"], ["POST", "/customers"], ["POST", "/login"]],
"resources/views/customers/index.blade.php:index", [],
[["app/Http/Controllers/CustomerController.php:index", "customers"]],
"app/Models/Customer.php:Customer")

# 12 ------------------------------------------------------------------------
fx("html-js", {
"index.html": """<!doctype html>
<ul id="list"></ul>
<form id="form"><input id="name"><button>Add</button></form>
<script src="js/api.js"></script>
<script src="js/main.js"></script>
<script>
  async function refresh() {
    const customers = await fetchCustomers()
    renderCustomers(customers)
  }
  document.getElementById('form').addEventListener('submit', async (e) => {
    e.preventDefault()
    await createCustomer(document.getElementById('name').value)
    refresh()
  })
  refresh()
</script>
""",
"login.html": """<!doctype html>
<button onclick="doLogin()">Login</button>
<script src="js/api.js"></script>
<script>
  async function doLogin() {
    await login('a@b.com', 'x')
    location.href = 'index.html'
  }
</script>
""",
"js/api.js": """async function fetchCustomers() {
  const res = await fetch('/api/customers')
  return res.json()
}

async function createCustomer(name) {
  await fetch('/api/customers', { method: 'POST', body: JSON.stringify({ name }) })
}

async function login(email, password) {
  await fetch('/api/login', { method: 'POST', body: JSON.stringify({ email, password }) })
}
""",
"js/main.js": """function renderCustomers(customers) {
  const list = document.getElementById('list')
  list.innerHTML = customers.map(customerRow).join('')
}

function customerRow(c) {
  return `<li>${escapeHtml(c.name)}</li>`
}

function escapeHtml(s) {
  return s.replace(/</g, '&lt;')
}
""",
},
"""index.html:refresh login.html:doLogin js/api.js:fetchCustomers js/api.js:createCustomer js/api.js:login
js/main.js:renderCustomers js/main.js:customerRow js/main.js:escapeHtml""",
"""index.html:refresh>js/api.js:fetchCustomers index.html:refresh>js/main.js:renderCustomers
index.html:<module>>js/api.js:createCustomer index.html:<module>>index.html:refresh
login.html:doLogin>js/api.js:login
js/main.js:renderCustomers>js/main.js:customerRow js/main.js:customerRow>js/main.js:escapeHtml""",
[], "index.html:index login.html:login", [], [],
"js/api.js:fetchCustomers")

# 13 ------------------------------------------------------------------------
fx("django", {
"manage.py": """import os
import sys


def main():
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "mysite.settings")
    from django.core.management import execute_from_command_line

    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
""",
"mysite/__init__.py": "",
"mysite/urls.py": """from django.urls import include, path

urlpatterns = [
    path("", include("customers.urls")),
]
""",
"customers/__init__.py": "",
"customers/models.py": """from django.db import models


class Customer(models.Model):
    name = models.CharField(max_length=200)
    email = models.EmailField()
""",
"customers/services.py": """from customers.models import Customer


def list_customers():
    return Customer.objects.all()


def create_customer(name, email):
    return Customer.objects.create(name=name, email=email)
""",
"customers/views.py": """from django.contrib.auth import authenticate, login
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from .services import create_customer, list_customers


@login_required
def customer_list(request):
    return render(request, "customers/list.html", {"customers": list_customers()})


@require_POST
def customer_create(request):
    create_customer(request.POST["name"], request.POST["email"])
    return redirect("customer_list")


def login_view(request):
    user = authenticate(request, username=request.POST.get("u"), password=request.POST.get("p"))
    if user:
        login(request, user)
    return render(request, "login.html")
""",
"customers/urls.py": """from django.urls import path

from . import views

urlpatterns = [
    path("customers/", views.customer_list, name="customer_list"),
    path("customers/new/", views.customer_create, name="customer_create"),
    path("login/", views.login_view, name="login"),
]
""",
},
"""manage.py:main customers/models.py:Customer customers/services.py:list_customers customers/services.py:create_customer
customers/views.py:customer_list customers/views.py:customer_create customers/views.py:login_view""",
"""customers/services.py:list_customers>customers/models.py:Customer
customers/services.py:create_customer>customers/models.py:Customer
customers/views.py:customer_list>customers/services.py:list_customers
customers/views.py:customer_create>customers/services.py:create_customer""",
[["GET", "/customers/"], ["POST", "/customers/new/"], ["POST", "/login/"]],
"customers/views.py:customer_list customers/views.py:login_view", [],
[["customers/services.py:list_customers", "customers"]],
"customers/services.py:list_customers")

# 14 ------------------------------------------------------------------------
fx("tanstack-start", {
"tsconfig.json": '{"compilerOptions": {"paths": {"~/*": ["./src/*"]}}}\n',
"src/server/db.ts": """import { drizzle } from 'drizzle-orm/node-postgres'
import { pgTable, text } from 'drizzle-orm/pg-core'

export const customers = pgTable('customers', { name: text('name') })
export const db = drizzle(process.env.DATABASE_URL!)
""",
"src/server/customers.ts": """import { createServerFn } from '@tanstack/react-start'
import { db, customers } from './db'

export async function findCustomers() {
  return db.select().from(customers)
}

export const getCustomers = createServerFn({ method: 'GET' }).handler(async () => {
  return findCustomers()
})

export const createCustomer = createServerFn({ method: 'POST' })
  .validator((data: { name: string }) => data)
  .handler(async ({ data }) => {
    await db.insert(customers).values(data)
  })
""",
"src/server/auth.ts": """import { createServerFn } from '@tanstack/react-start'

export const loginFn = createServerFn({ method: 'POST' })
  .validator((d: { email: string }) => d)
  .handler(async ({ data }) => ({ token: data.email }))
""",
"src/routes/customers.tsx": """import { createFileRoute, useRouter } from '@tanstack/react-router'
import { getCustomers, createCustomer } from '~/server/customers'

export const Route = createFileRoute('/customers')({
  loader: () => getCustomers(),
  component: CustomersPage,
})

function CustomersPage() {
  const data = Route.useLoaderData()
  const router = useRouter()

  const handleAdd = async () => {
    await createCustomer({ data: { name: 'a' } })
    router.invalidate()
  }

  return <button onClick={handleAdd}>{data.length}</button>
}
""",
"src/routes/login.tsx": """import { createFileRoute } from '@tanstack/react-router'
import { loginFn } from '~/server/auth'

export const Route = createFileRoute('/login')({
  component: LoginPage,
})

function LoginPage() {
  return <button onClick={() => loginFn({ data: { email: 'a@b.com' } })}>Login</button>
}
""",
"src/routes/api/customers.ts": """import { createFileRoute } from '@tanstack/react-router'
import { findCustomers } from '~/server/customers'

export const Route = createFileRoute('/api/customers')({
  server: {
    handlers: {
      GET: async () => Response.json(await findCustomers()),
    },
  },
})
""",
},
"""src/server/customers.ts:findCustomers src/server/customers.ts:getCustomers src/server/customers.ts:createCustomer
src/server/auth.ts:loginFn src/routes/customers.tsx:CustomersPage src/routes/customers.tsx:handleAdd
src/routes/login.tsx:LoginPage src/routes/api/customers.ts:GET""",
"""src/server/customers.ts:getCustomers>src/server/customers.ts:findCustomers
src/routes/customers.tsx:<module>>src/server/customers.ts:getCustomers
src/routes/customers.tsx:CustomersPage>src/routes/customers.tsx:handleAdd
src/routes/customers.tsx:handleAdd>src/server/customers.ts:createCustomer
src/routes/login.tsx:LoginPage>src/server/auth.ts:loginFn
src/routes/api/customers.ts:GET>src/server/customers.ts:findCustomers""",
[["GET", "/api/customers"]],
"src/routes/customers.tsx:CustomersPage src/routes/login.tsx:LoginPage", [],
[["src/server/customers.ts:findCustomers", "customers"]],
"src/server/customers.ts:findCustomers")


def config(name, files):
    src = []
    if any(f.endswith((".py",)) for f in files):
        if name == "react-fastapi":
            src.append(("backend", "python", "app"))
        elif name == "django":
            src += [("customers", "python", "customers"), ("mysite", "python", "mysite"), ("manage.py", "python", "")]
            src.pop()  # manage.py không phải thư mục; thêm bằng nguồn gốc bên dưới
        else:
            src.append((".", "python", ""))
    if name == "django":
        src = [(".", "python", "")]
    if name != "streamlit" and name != "django":
        src.append(("frontend" if name == "react-fastapi" else ".", "typescript", ""))
    out = f"project: {name}\nsources:\n"
    for p, lang, base in src:
        out += f"  - path: '{p}'\n    language: {lang}\n    exclude: [node_modules]\n"
        if base:
            out += f"    base_module: {base}\n"
    return out + "output:\n  dir: cbm-out\n  formats: [json]\n"


if __name__ == "__main__":
    if ROOT.exists():
        shutil.rmtree(ROOT)
    for name, d in FX.items():
        base = ROOT / name
        for rel, body in d["files"].items():
            p = base / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(body)
        (base / "codebase-map.yaml").write_text(config(name, d["files"]))
        (base / "expected.json").write_text(json.dumps(d["exp"], indent=1, ensure_ascii=False))
    print(len(FX), "fixtures")
