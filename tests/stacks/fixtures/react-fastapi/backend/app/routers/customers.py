from app import services
from app.database import get_db
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

router = APIRouter()


@router.get("/")
def read_customers(db: Session = Depends(get_db)):
    return services.list_customers(db)


@router.post("/", status_code=201)
def add_customer(payload: dict, db: Session = Depends(get_db)):
    return services.create_customer(db, payload["name"], payload["email"])
