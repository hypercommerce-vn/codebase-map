export default defineEventHandler(async (event) => {
  const body = await readBody(event)
  return insertCustomer(body.name)
})
