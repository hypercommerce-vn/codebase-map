import { contextBridge, ipcRenderer } from 'electron'

contextBridge.exposeInMainWorld('api', {
  listCustomers: () => ipcRenderer.invoke('customers:list'),
  createCustomer: (name: string, email: string) =>
    ipcRenderer.invoke('customers:create', name, email),
})
