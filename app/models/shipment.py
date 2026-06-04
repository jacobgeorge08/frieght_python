from sqlalchemy import Column, Date, Float, ForeignKey, String, Text
from sqlalchemy.orm import relationship

from app.database import Base


class Shipment(Base):
    __tablename__ = "shipments"

    id = Column(String, primary_key=True)
    carrier_id = Column(String, ForeignKey("carriers.id"))
    contract_id = Column(String, ForeignKey("carrier_contracts.id"))
    lane = Column(String, nullable=False)
    shipment_date = Column(Date, nullable=False)
    status = Column(String, default="pending")
    total_weight_kg = Column(Float)
    notes = Column(Text)

    carrier = relationship("Carrier", back_populates="shipments")
    contract = relationship("CarrierContract", back_populates="shipments")
    bills_of_lading = relationship("BillOfLading", back_populates="shipment")
