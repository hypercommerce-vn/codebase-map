from app.routers import auth, customers
from fastapi import FastAPI

app = FastAPI()
app.include_router(customers.router, prefix="/api/customers")
app.include_router(auth.router, prefix="/api/auth")
