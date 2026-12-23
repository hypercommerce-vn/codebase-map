import { app, BrowserWindow, ipcMain, IpcMainInvokeEvent } from 'electron'
import path from 'node:path'
import { getAllCustomers, insertCustomer } from './db'

async function handleListCustomers() {
  return getAllCustomers()
}

async function handleCreateCustomer(_event: IpcMainInvokeEvent, name: string, email: string) {
  insertCustomer(name, email)
}

function createWindow() {
  const win = new BrowserWindow({
    webPreferences: { preload: path.join(__dirname, 'preload.js') },
  })
  win.loadFile('index.html')
}

app.whenReady().then(() => {
  ipcMain.handle('customers:list', handleListCustomers)
  ipcMain.handle('customers:create', handleCreateCustomer)
  createWindow()
})
