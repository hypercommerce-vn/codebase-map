const { listCustomers, createCustomer } = require('../services/customerService')

const getCustomers = async (req, res) => {
  res.json(await listCustomers())
}

const postCustomer = async (req, res) => {
  res.status(201).json(await createCustomer(req.body.name, req.body.email))
}

module.exports = { getCustomers, postCustomer }
