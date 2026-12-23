<script lang="ts">
  export let data
  async function refresh() {
    await fetch('/api/customers')
  }
</script>

<ul>{#each data.customers as c}<li>{c.name}</li>{/each}</ul>
<form method="POST" action="?/create"><input name="name" /></form>
<button on:click={refresh}>Refresh</button>
