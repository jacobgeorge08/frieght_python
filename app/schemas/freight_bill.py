from datetime import datetime

from pydantic import BaseModel, Field


class FreightBillRequest(BaseModel):
    id: str
    carrier_id: str | None = None
    carrier_name: str
    bill_number: str
    bill_date: str
    shipment_reference: str | None = None
    lane: str
    billed_weight_kg: float
    rate_per_kg: float
    billing_unit: str = "kg"
    base_charge: float
    fuel_surcharge: float
    gst_amount: float
    total_amount: float


class ValidationDetail(BaseModel):
    check: str
    passed: bool
    detail: str
    deviation: float | None = None


class FreightBillResponse(BaseModel):
    id: str
    carrier_id: str | None
    carrier_name: str
    bill_number: str
    bill_date: str
    lane: str
    billed_weight_kg: float
    rate_per_kg: float
    total_amount: float
    status: str
    decision: str | None = None
    confidence_score: float | None = None
    confidence_breakdown: dict | None = None
    matched_carrier_id: str | None = None
    matched_contract_id: str | None = None
    matched_shipment_id: str | None = None
    matched_bol_ids: list | None = None
    validation_results: list | None = None
    evidence: list | None = None
    reviewer_decision: str | None = None
    reviewer_notes: str | None = None
    error_message: str | None = None
    llm_explanation: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None

    class Config:
        from_attributes = True


class ReviewSubmission(BaseModel):
    decision: str = Field(..., description="approve or dispute")
    notes: str | None = None


class ReviewQueueItem(BaseModel):
    id: str
    carrier_name: str
    bill_number: str
    lane: str
    billed_weight_kg: float
    total_amount: float
    confidence_score: float | None
    status: str
    created_at: datetime | None

    class Config:
        from_attributes = True
