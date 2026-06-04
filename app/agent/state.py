from typing import Any, NotRequired, TypedDict


class AgentState(TypedDict):
    freight_bill_id: str
    freight_bill: dict

    matched_carrier: dict | None
    matched_contract: dict | None
    matched_shipment: dict | None
    matched_bols: list[dict]

    validation_results: list[dict]
    confidence_score: float
    confidence_breakdown: dict

    decision: str
    evidence: list[str]
    error_message: str | None

    reviewer_decision: str | None
    reviewer_notes: str | None
