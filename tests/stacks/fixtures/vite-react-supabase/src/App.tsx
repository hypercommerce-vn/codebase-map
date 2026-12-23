import { BrowserRouter, Routes, Route } from 'react-router-dom'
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
