<script setup lang="ts">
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
