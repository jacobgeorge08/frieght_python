from app.config import settings


def compute_confidence(
    matched_carrier: dict | None,
    matched_contract: dict | None,
    matched_shipment: dict | None,
    validation_results: list[dict],
) -> tuple[float, dict]:
    breakdown = {}
    total = 0.0

    if matched_carrier:
        mt = matched_carrier.get("match_type", "")
        if mt == "exact_id":
            points = 20
            reason = "exact carrier ID match"
        elif mt == "exact_name":
            points = 15
            reason = "carrier name match"
        elif mt == "fuzzy":
            points = 10
            reason = "fuzzy carrier name match"
        else:
            points = 8
            reason = "carrier matched by inference"
        breakdown["carrier_match"] = {"points": points, "max": 20, "reason": reason}
        total += points
    else:
        breakdown["carrier_match"] = {"points": 0, "max": 20, "reason": "no carrier matched"}
        return total, breakdown

    if matched_contract:
        ct = matched_contract
        ambiguous = ct.get("ambiguous", False)
        rate_card = ct.get("rate_card", {})
        alternate = ct.get("selected_by_alternate_rate", False)
        if not ambiguous:
            points = 25
            reason = "unambiguous single contract match"
        elif rate_card:
            points = 18
            reason = "contract disambiguated by rate match" if not alternate else "contract matched via alternate billing"
        elif ct.get("selected_by_recency"):
            points = 15
            reason = "contract selected by recency among overlaps"
        else:
            points = 5
            reason = "multiple ambiguous contracts"
        breakdown["contract_match"] = {"points": points, "max": 25, "reason": reason}
        total += points
    else:
        breakdown["contract_match"] = {"points": 0, "max": 25, "reason": "no matching contract"}

    if matched_shipment:
        mt = matched_shipment.get("match_type", "")
        if mt == "explicit_reference":
            points = 15
            reason = "explicit shipment reference"
        elif mt:
            points = 8
            reason = f"shipment inferred by {mt}"
        else:
            points = 5
            reason = "shipment loosely matched"
        breakdown["shipment_match"] = {"points": points, "max": 15, "reason": reason}
        total += points
    else:
        breakdown["shipment_match"] = {"points": 0, "max": 15, "reason": "no shipment matched"}

    weight_result = _find_validation(validation_results, "weight_validation")
    if weight_result:
        if weight_result.get("passed") and weight_result.get("deviation") == 0:
            points = 20
            reason = "weight exactly matches BOL"
        elif weight_result.get("passed") and weight_result.get("deviation", 0) <= 0.03:
            points = 15
            reason = "weight within 3% of BOL"
        elif weight_result.get("passed"):
            points = 10
            reason = "weight within tolerance"
        elif weight_result.get("deviation") is not None and weight_result["deviation"] <= 0.10:
            points = 5
            reason = "weight within 10%"
        else:
            points = 0
            reason = "weight deviation exceeds tolerance"
        breakdown["weight_validation"] = {"points": points, "max": 20, "reason": reason}
        total += points
    else:
        breakdown["weight_validation"] = {"points": 5, "max": 20, "reason": "no BOL available to validate"}

    rate_result = _find_validation(validation_results, "rate_validation")
    if rate_result:
        if rate_result.get("passed") and rate_result.get("deviation") == 0:
            points = 20
            reason = "rate exactly matches contract"
        elif rate_result.get("passed") and rate_result.get("deviation", 0) <= 0.02:
            points = 15
            reason = "rate within 2% of contract"
        elif rate_result.get("passed"):
            points = 10
            reason = "rate within tolerance"
        elif rate_result.get("deviation") is not None and rate_result["deviation"] <= 0.10:
            points = 5
            reason = "rate deviation within 10%"
        else:
            points = 0
            reason = "rate deviation exceeds tolerance"
        breakdown["rate_validation"] = {"points": points, "max": 20, "reason": reason}
        total += points
    else:
        breakdown["rate_validation"] = {"points": 0, "max": 20, "reason": "no contract to validate rate"}

    # Penalties for critical flags
    for vr in validation_results:
        if vr["check"] == "duplicate" and not vr["passed"]:
            total = min(total, 20)
            breakdown["penalty_duplicate"] = {"reason": "duplicate bill detected"}
        if vr["check"] == "over_billing" and not vr["passed"]:
            total = min(total, 40)
            breakdown["penalty_over_billing"] = {
                "reason": f"over-billing by {vr.get('deviation', 0):.1f} kg"
            }

    return round(total, 1), breakdown


def decide(confidence: float, has_critical_flags: bool = False) -> str:
    if has_critical_flags or confidence < settings.confidence_review_threshold:
        return "DISPUTE"
    if confidence > settings.confidence_approve_threshold:
        return "APPROVE"
    return "AWAITING_REVIEW"


def _find_validation(results: list[dict], check_name: str) -> dict | None:
    for r in results:
        if r.get("check") == check_name:
            return r
    return None
