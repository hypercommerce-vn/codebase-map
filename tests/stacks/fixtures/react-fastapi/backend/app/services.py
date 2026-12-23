from app.models import Customer
from sqlalchemy.orm import Session


def list_customers(db: Session):
    return db.query(Customer).all()


def create_customer(db: Session, name: str, email: str):
    customer = Customer(name=name, email=email)
    db.add(customer)
    db.commit()
    return customer
