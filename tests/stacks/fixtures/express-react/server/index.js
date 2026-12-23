const express = require('express')
const customers = require('./routes/customers')

const app = express()
app.use(express.json())
app.use('/api', customers)

app.post('/api/login', async (req, res) => {
  res.json({ token: 'x' })
})

app.listen(3000)
