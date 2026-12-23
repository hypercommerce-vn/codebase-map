from app.database import Base
from sqlalchemy import Column, Integer, String


class Customer(Base):
    __tablename__ = "customers"

    id = Column(Integer, primary_key=True)
    name = Column(String)
    email = Column(String)
