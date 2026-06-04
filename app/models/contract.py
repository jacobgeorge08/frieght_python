from sqlalchemy import Column, Date, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import relationship

from app.database import Base


class CarrierContract(Base):
    __tablename__ = "carrier_contracts"

    id = Column(String, primary_key=True)
    carrier_id = Column(String, ForeignKey("carriers.id"), nullable=False)
    effective_date = Column(Date, nullable=False)
    expiry_date = Column(Date, nullable=False)
    status = Column(String, default="active")
    notes = Column(Text)

    carrier = relationship("Carrier", back_populates="contracts")
    rate_cards = relationship(
        "ContractRateCard", back_populates="contract", cascade="all, delete-orphan"
    )
    shipments = relationship("Shipment", back_populates="contract")


class ContractRateCard(Base):
    __tablename__ = "contract_rate_cards"

    id = Column(Integer, primary_key=True, autoincrement=True)
    contract_id = Column(String, ForeignKey("carrier_contracts.id"), nullable=False)
    lane = Column(String, nullable=False)
    description = Column(String)
    rate_per_kg = Column(Float)
    rate_per_unit = Column(Float)
    unit = Column(String, default="kg")
    unit_capacity_kg = Column(Float)
    alternate_rate_per_kg = Column(Float)
    min_charge = Column(Float, default=0.0)
    fuel_surcharge_percent = Column(Float, default=0.0)
    revised_on = Column(Date)
    revised_fuel_surcharge_percent = Column(Float)

    contract = relationship("CarrierContract", back_populates="rate_cards")
