<script setup lang="ts">
defineProps<{ items: any[] | null }>()
</script>

<template>
  <ul><li v-for="c in items" :key="c.id">{{ c.name }}</li></ul>
</template>
