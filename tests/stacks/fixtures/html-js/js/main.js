function renderCustomers(customers) {
  const list = document.getElementById('list')
  list.innerHTML = customers.map(customerRow).join('')
}

function customerRow(c) {
  return `<li>${escapeHtml(c.name)}</li>`
}

function escapeHtml(s) {
  return s.replace(/</g, '&lt;')
}
