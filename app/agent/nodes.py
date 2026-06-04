from __future__ import annotations

from langgraph.types import interrupt

from app.agent.confidence import compute_confidence, decide
from app.agent.state import AgentState
from app.agent.validation import run_validations


async def check_duplicate_node(state: AgentState) -> dict:
    fb = state["freight_bill"]
    results = state.get("validation_results", [])
    evidence = list(state.get("evidence", []))

    dup_result = None
    for vr in results:
        if vr.get("check") == "duplicate":
            dup_result = vr
            break

    if dup_result and not dup_result["passed"]:
        evidence.append(f"DUPLICATE: {dup_result['detail']}")
        return {
            "evidence": evidence,
            "decision": "DISPUTE",
            "error_message": dup_result["detail"],
        }

    evidence.append("Duplicate check passed: no prior bill with same number and carrier.")
    return {"evidence": evidence}


async def match_carrier_node(state: AgentState) -> dict:
    fb = state["freight_bill"]
    matched = state.get("matched_carrier")
    evidence = list(state.get("evidence", []))

    if matched:
        evidence.append(f"Carrier matched: {matched.get('name')} ({matched.get('id')}) via {matched.get('match_type')}")
        return {"evidence": evidence}

    evidence.append(f"No carrier match found for '{fb.get('carrier_name', 'Unknown')}'. Review required.")
    return {"evidence": evidence}


async def match_contract_node(state: AgentState) -> dict:
    matched = state.get("matched_contract")
    evidence = list(state.get("evidence", []))

    if matched:
        cid = matched.get("contract_id", "unknown")
        rate = matched.get("rate_card", {}).get("rate_per_kg", "N/A")
        evidence.append(f"Contract matched: {cid} at ₹{rate}/kg")
        return {"evidence": evidence}

    evidence.append("No matching contract found - no active contracts for this carrier+lane on the bill date.")
    return {"evidence": evidence}


async def match_shipment_node(state: AgentState) -> dict:
    matched = state.get("matched_shipment")
    evidence = list(state.get("evidence", []))

    if matched:
        sid = matched.get("id")
        mt = matched.get("match_type", "unknown")
        evidence.append(f"Shipment matched: {sid} via {mt}")
    else:
        evidence.append("No shipment matched - no reference and no suitable shipment found by lane/date.")
    return {"evidence": evidence}


async def match_bol_node(state: AgentState) -> dict:
    matched_bols = state.get("matched_bols", [])
    evidence = list(state.get("evidence", []))

    if matched_bols:
        ids = [b.get("id") for b in matched_bols]
        total = sum(b.get("actual_weight_kg", 0) for b in matched_bols)
        evidence.append(f"BOLs matched: {ids}, total actual weight: {total} kg")
    else:
        evidence.append("No BOL records found for matched shipment.")
    return {"evidence": evidence}


async def validate_node(state: AgentState) -> dict:
    evidence = list(state.get("evidence", []))
    results = state.get("validation_results", [])
    results = [r for r in results if r.get("check") != "duplicate"]

    passed = sum(1 for r in results if r.get("passed", False))
    total = len(results)
    evidence.append(f"Validation: {passed}/{total} checks passed.")

    return {"evidence": evidence, "validation_results": results}


async def compute_confidence_node(state: AgentState) -> dict:
    matched_carrier = state.get("matched_carrier")
    matched_contract = state.get("matched_contract")
    matched_shipment = state.get("matched_shipment")
    validation_results = state.get("validation_results", [])
    evidence = list(state.get("evidence", []))

    score, breakdown = compute_confidence(
        matched_carrier, matched_contract, matched_shipment, validation_results
    )
    evidence.append(f"Confidence score: {score}/100")

    return {
        "confidence_score": score,
        "confidence_breakdown": breakdown,
        "evidence": evidence,
    }


async def route_decision_node(state: AgentState) -> dict:
    confidence = state.get("confidence_score", 0)
    evidence = list(state.get("evidence", []))
    has_critical = any(
        vr.get("check") in ("duplicate", "over_billing") and not vr.get("passed", True)
        for vr in state.get("validation_results", [])
    )

    decision = decide(confidence, has_critical)
    evidence.append(f"Decision: {decision} (score={confidence}, critical_flags={has_critical})")

    return {"decision": decision, "evidence": evidence}


async def approve_node(state: AgentState) -> dict:
    evidence = list(state.get("evidence", []))
    evidence.append("Final decision: APPROVED (auto).")
    return {"evidence": evidence}


async def dispute_node(state: AgentState) -> dict:
    evidence = list(state.get("evidence", []))
    reason = state.get("error_message") or "Disputed by agent due to low confidence or critical flags."
    evidence.append(f"Final decision: DISPUTED (auto). Reason: {reason}")
    return {"evidence": evidence}


async def flag_review_node(state: AgentState) -> dict:
    evidence = list(state.get("evidence", []))
    summary = (
        f"Freight bill {state['freight_bill_id']} requires human review.\n"
        f"Carrier: {state['freight_bill'].get('carrier_name')}\n"
        f"Lane: {state['freight_bill'].get('lane')}\n"
        f"Amount: ₹{state['freight_bill'].get('total_amount')}\n"
        f"Confidence: {state.get('confidence_score')}/100\n"
        f"Evidence:\n" + "\n".join(f"  - {e}" for e in evidence)
    )
    reviewer_response = interrupt(summary)
    evidence.append(f"Human reviewer responded: {reviewer_response}")
    return reviewer_response


async def apply_review_node(state: AgentState) -> dict:
    decision = state.get("reviewer_decision", "")
    notes = state.get("reviewer_notes", "")
    evidence = list(state.get("evidence", []))

    if decision == "approve":
        evidence.append(f"Human reviewer APPROVED. Notes: {notes or 'None'}")
        final_decision = "APPROVE"
    elif decision == "dispute":
        evidence.append(f"Human reviewer DISPUTED. Notes: {notes or 'None'}")
        final_decision = "DISPUTE"
    else:
        evidence.append(f"Human reviewer submitted: {decision}. Notes: {notes or 'None'}")
        final_decision = decision.upper()

    return {"evidence": evidence, "decision": final_decision}
