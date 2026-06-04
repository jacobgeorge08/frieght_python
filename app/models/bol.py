from sqlalchemy import Column, Date, Float, ForeignKey, String, Text
from sqlalchemy.orm import relationship

from app.database import Base


class BillOfLading(Base):
    __tablename__ = "bills_of_lading"

    id = Column(String, primary_key=True)
    shipment_id = Column(String, ForeignKey("shipments.id"))
    delivery_date = Column(Date)
    actual_weight_kg = Column(Float)
    notes = Column(Text)

    shipment = relationship("Shipment", back_populates="bills_of_lading")
