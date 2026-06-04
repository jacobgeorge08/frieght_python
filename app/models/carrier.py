from sqlalchemy import Column, Date, String
from sqlalchemy.orm import relationship

from app.database import Base


class Carrier(Base):
    __tablename__ = "carriers"

    id = Column(String, primary_key=True)
    name = Column(String, nullable=False)
    carrier_code = Column(String, nullable=False)
    gstin = Column(String)
    bank_account = Column(String)
    status = Column(String, default="active")
    onboarded_on = Column(Date)

    contracts = relationship("CarrierContract", back_populates="carrier")
    shipments = relationship("Shipment", back_populates="carrier")
