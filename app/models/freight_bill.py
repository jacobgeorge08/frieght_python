from datetime import datetime

from sqlalchemy import Column, DateTime, Float, String, Text
from sqlalchemy.dialects.postgresql import JSONB

from app.database import Base


class FreightBill(Base):
    __tablename__ = "freight_bills"

    id = Column(String, primary_key=True)
    carrier_id = Column(String)
    carrier_name = Column(String, nullable=False)
    bill_number = Column(String, nullable=False)
    bill_date = Column(String, nullable=False)
    shipment_reference = Column(String)
    lane = Column(String)
    billed_weight_kg = Column(Float)
    rate_per_kg = Column(Float)
    billing_unit = Column(String, default="kg")
    base_charge = Column(Float)
    fuel_surcharge = Column(Float)
    gst_amount = Column(Float)
    total_amount = Column(Float)

    status = Column(String, default="PENDING")
    decision = Column(String)
    confidence_score = Column(Float)
    confidence_breakdown = Column(JSONB)
    evidence = Column(JSONB)
    matched_carrier_id = Column(String)
    matched_contract_id = Column(String)
    matched_shipment_id = Column(String)
    matched_bol_ids = Column(JSONB)
    validation_results = Column(JSONB)
    reviewer_decision = Column(String)
    reviewer_notes = Column(Text)
    error_message = Column(Text)
    llm_explanation = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(
        DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )
