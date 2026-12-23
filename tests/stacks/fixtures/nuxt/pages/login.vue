<script setup lang="ts">
const { login } = useAuth()
const onSubmit = () => login('a@b.com', 'x')
</script>

<template>
  <form @submit.prevent="onSubmit"><button>Login</button></form>
</template>
