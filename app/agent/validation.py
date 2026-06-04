from datetime import date, datetime


def parse_date(s: str) -> date:
    return datetime.strptime(s, "%Y-%m-%d").date()


def check_duplicate(bill_number: str, carrier_id: str | None, existing_bills: list) -> dict:
    for eb in existing_bills:
        if eb.get("carrier_id") == carrier_id and eb.get("bill_number") == bill_number:
            return {
                "check": "duplicate",
                "passed": False,
                "detail": f"Duplicate bill: {bill_number} from carrier {carrier_id} already exists ({eb['id']}).",
                "deviation": None,
            }
    return {
        "check": "duplicate",
        "passed": True,
        "detail": "No duplicate found.",
        "deviation": None,
    }


def validate_contract_dates(contract: dict, bill_date_str: str) -> dict:
    bill_date = parse_date(bill_date_str)
    effective = parse_date(contract["effective_date"])
    expiry = parse_date(contract["expiry_date"])
    if not (effective <= bill_date <= expiry):
        return {
            "check": "contract_active",
            "passed": False,
            "detail": (
                f"Contract {contract['contract_id']} is not active on {bill_date_str} "
                f"(effective: {contract['effective_date']}, expiry: {contract['expiry_date']})."
            ),
            "deviation": None,
        }
    return {
        "check": "contract_active",
        "passed": True,
        "detail": f"Contract {contract['contract_id']} is active on {bill_date_str}.",
        "deviation": None,
    }


def validate_weight(billed_kg: float, bols: list[dict], tolerance: float = 0.05) -> dict:
    if not bols:
        return {
            "check": "weight_validation",
            "passed": False,
            "detail": "No BOL records found to validate weight against.",
            "deviation": None,
        }
    total_actual = sum(b.get("actual_weight_kg", 0) for b in bols)
    if total_actual == 0:
        return {
            "check": "weight_validation",
            "passed": False,
            "detail": "BOL records found but no actual weight recorded.",
            "deviation": None,
        }
    deviation = abs(billed_kg - total_actual) / total_actual
    passed = deviation <= tolerance
    return {
        "check": "weight_validation",
        "passed": passed,
        "detail": (
            f"Billed: {billed_kg} kg vs BOL actual: {total_actual} kg "
            f"(deviation: {deviation:.2%}, tolerance: {tolerance:.0%})."
        ),
        "deviation": round(deviation, 4),
    }


def validate_rate(
    billed_rate: float, contract_rate: float | None, tolerance: float = 0.05
) -> dict:
    if contract_rate is None or contract_rate == 0:
        return {
            "check": "rate_validation",
            "passed": False,
            "detail": "No contract rate available for comparison.",
            "deviation": None,
        }
    deviation = abs(billed_rate - contract_rate) / contract_rate
    passed = deviation <= tolerance
    return {
        "check": "rate_validation",
        "passed": passed,
        "detail": (
            f"Billed rate: ₹{billed_rate}/kg vs Contract rate: ₹{contract_rate}/kg "
            f"(deviation: {deviation:.2%}, tolerance: {tolerance:.0%})."
        ),
        "deviation": round(deviation, 4),
    }


def check_over_billing(
    shipment_total_kg: float, previously_billed_kg: float, new_bill_kg: float
) -> dict:
    total_billed = previously_billed_kg + new_bill_kg
    excess = max(0, total_billed - shipment_total_kg)
    passed = excess <= shipment_total_kg * 0.01
    return {
        "check": "over_billing",
        "passed": passed,
        "detail": (
            f"Shipment total: {shipment_total_kg} kg, previously billed: {previously_billed_kg} kg, "
            f"this bill: {new_bill_kg} kg → total billed: {total_billed} kg "
            f"(excess: {excess:.1f} kg)."
        ),
        "deviation": round(excess, 4) if excess > 0 else None,
    }


def reconcile_unit(billed_kg: float, billed_rate: float, rate_card: dict) -> dict:
    unit = rate_card.get("unit", "kg")
    if unit == "FTL":
        ftl_charge = rate_card.get("rate_per_unit", 0)
        alt_rate = rate_card.get("alternate_rate_per_kg", 0)
        billed_charge = billed_kg * billed_rate
        alt_charge = billed_kg * alt_rate
        ftl_match = abs(billed_charge - ftl_charge) < 1
        alt_match = alt_rate > 0 and abs(billed_charge - alt_charge) < 10
        passed = ftl_match or alt_match
        used_unit = "FTL" if ftl_match else ("per-kg alternate" if alt_match else "unknown")
        return {
            "check": "unit_reconciliation",
            "passed": passed,
            "detail": (
                f"Contract is per-FTL (₹{ftl_charge}/FTL). "
                f"Bill is at ₹{billed_rate}/kg ({billed_kg} kg → ₹{billed_charge}). "
                f"Resolved as: {used_unit}."
            ),
            "deviation": None,
        }
    return {
        "check": "unit_reconciliation",
        "passed": True,
        "detail": "Standard per-kg billing. No unit mismatch.",
        "deviation": None,
    }


def check_fuel_surcharge(
    bill_date_str: str,
    rate_card: dict,
    billed_surcharge: float,
    base_charge: float,
) -> dict:
    fuel_pct = rate_card.get("fuel_surcharge_percent", 0)
    revised_on = rate_card.get("revised_on")
    if revised_on:
        bill_date = parse_date(bill_date_str)
        revision_date = parse_date(revised_on)
        if bill_date >= revision_date:
            revised_pct = rate_card.get("revised_fuel_surcharge_percent")
            if revised_pct is not None:
                fuel_pct = revised_pct
    expected = base_charge * fuel_pct / 100
    deviation = abs(billed_surcharge - expected)
    passed = deviation < 1.0
    return {
        "check": "fuel_surcharge",
        "passed": passed,
        "detail": (
            f"Expected surcharge: ₹{expected:.2f} ({fuel_pct}% of ₹{base_charge}), "
            f"billed: ₹{billed_surcharge}."
        ),
        "deviation": round(deviation, 2) if deviation > 0 else None,
    }


def run_validations(
    freight_bill: dict,
    matched_contract: dict | None,
    matched_shipment: dict | None,
    matched_bols: list[dict],
    existing_bills: list[dict],
    weight_tolerance: float = 0.05,
    rate_tolerance: float = 0.05,
) -> list[dict]:
    results = []

    results.append(
        check_duplicate(freight_bill["bill_number"], freight_bill.get("carrier_id"), existing_bills)
    )

    if matched_contract:
        results.append(validate_contract_dates(matched_contract, freight_bill["bill_date"]))

        rate_card = matched_contract.get("rate_card", {})
        results.append(reconcile_unit(freight_bill["billed_weight_kg"], freight_bill["rate_per_kg"], rate_card))
        results.append(
            validate_rate(freight_bill["rate_per_kg"], rate_card.get("rate_per_kg"), rate_tolerance)
        )
        results.append(
            check_fuel_surcharge(
                freight_bill["bill_date"],
                rate_card,
                freight_bill.get("fuel_surcharge", 0),
                freight_bill.get("base_charge", 0),
            )
        )
    else:
        results.append(
            {"check": "contract_active", "passed": False, "detail": "No matching contract found.", "deviation": None}
        )
        results.append(
            {"check": "rate_validation", "passed": False, "detail": "No contract to validate rate against.", "deviation": None}
        )
        results.append(
            {"check": "unit_reconciliation", "passed": True, "detail": "No contract — skipping unit check.", "deviation": None}
        )
        results.append(
            {"check": "fuel_surcharge", "passed": False, "detail": "No contract — cannot validate fuel surcharge.", "deviation": None}
        )

    results.append(validate_weight(freight_bill["billed_weight_kg"], matched_bols, weight_tolerance))

    if matched_shipment and matched_bols:
        total_actual = sum(b.get("actual_weight_kg", 0) for b in matched_bols)
        prev_billed = 0.0
        for eb in existing_bills:
            if eb.get("id") != freight_bill.get("id") and eb.get("carrier_id") == freight_bill.get("carrier_id"):
                prev_billed += eb.get("billed_weight_kg", 0)
        results.append(
            check_over_billing(matched_shipment["total_weight_kg"], prev_billed, freight_bill["billed_weight_kg"])
        )

    return results
