const express = require('express')
const { getCustomers, postCustomer } = require('../controllers/customerController')

const router = express.Router()

router.get('/customers', getCustomers)
router.post('/customers', postCustomer)

module.exports = router
