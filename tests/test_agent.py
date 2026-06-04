from app.agent.confidence import compute_confidence, decide
from app.agent.validation import (
    check_duplicate,
    check_fuel_surcharge,
    check_over_billing,
    reconcile_unit,
    validate_contract_dates,
    validate_rate,
    validate_weight,
)


class TestValidationDuplicate:
    def test_no_duplicate(self):
        result = check_duplicate("SFX/2025/00234", "CAR001", [])
        assert result["passed"] is True

    def test_duplicate_found(self):
        existing = [{"carrier_id": "CAR001", "bill_number": "SFX/2025/00234", "id": "FB-2025-101"}]
        result = check_duplicate("SFX/2025/00234", "CAR001", existing)
        assert result["passed"] is False

    def test_same_number_different_carrier(self):
        existing = [{"carrier_id": "CAR002", "bill_number": "SFX/2025/00234", "id": "FB-2025-999"}]
        result = check_duplicate("SFX/2025/00234", "CAR001", existing)
        assert result["passed"] is True


class TestValidationContractDates:
    def test_contract_active(self):
        contract = {"contract_id": "CC-001", "effective_date": "2025-01-01", "expiry_date": "2025-12-31"}
        result = validate_contract_dates(contract, "2025-06-15")
        assert result["passed"] is True

    def test_contract_expired(self):
        contract = {"contract_id": "CC-001", "effective_date": "2024-01-01", "expiry_date": "2024-06-30"}
        result = validate_contract_dates(contract, "2025-03-20")
        assert result["passed"] is False

    def test_contract_not_yet_effective(self):
        contract = {"contract_id": "CC-001", "effective_date": "2025-06-01", "expiry_date": "2025-12-31"}
        result = validate_contract_dates(contract, "2025-03-01")
        assert result["passed"] is False


class TestValidationWeight:
    def test_exact_match(self):
        bols = [{"id": "BOL-001", "actual_weight_kg": 850}]
        result = validate_weight(850, bols)
        assert result["passed"] is True
        assert result["deviation"] == 0

    def test_within_tolerance(self):
        bols = [{"id": "BOL-001", "actual_weight_kg": 850}]
        result = validate_weight(875, bols, tolerance=0.05)
        assert result["passed"] is True

    def test_outside_tolerance(self):
        bols = [{"id": "BOL-001", "actual_weight_kg": 850}]
        result = validate_weight(1000, bols, tolerance=0.05)
        assert result["passed"] is False

    def test_multiple_bols(self):
        bols = [
            {"id": "BOL-001", "actual_weight_kg": 1200},
            {"id": "BOL-002", "actual_weight_kg": 800},
        ]
        result = validate_weight(2000, bols)
        assert result["passed"] is True

    def test_no_bols(self):
        result = validate_weight(850, [])
        assert result["passed"] is False


class TestValidationRate:
    def test_exact_rate(self):
        result = validate_rate(15.00, 15.00)
        assert result["passed"] is True
        assert result["deviation"] == 0

    def test_rate_within_tolerance(self):
        result = validate_rate(15.70, 15.00, tolerance=0.05)
        assert result["passed"] is True

    def test_rate_outside_tolerance(self):
        result = validate_rate(18.00, 15.00, tolerance=0.05)
        assert result["passed"] is False

    def test_rate_drift_small(self):
        """FB-105 scenario: 8.70 vs 8.00 = 8.75% should fail with 5% tolerance"""
        result = validate_rate(8.70, 8.00, tolerance=0.05)
        assert result["passed"] is False


class TestValidationOverBilling:
    def test_no_overbilling(self):
        result = check_over_billing(2000, 0, 800)
        assert result["passed"] is True

    def test_overbilling(self):
        result = check_over_billing(2000, 800, 1500)
        assert result["passed"] is False
        assert result["deviation"] == 300

    def test_exact_total(self):
        result = check_over_billing(2000, 1200, 800)
        assert result["passed"] is True


class TestValidationUnitReconciliation:
    def test_ftl_match(self):
        rate_card = {"unit": "FTL", "rate_per_unit": 48000, "alternate_rate_per_kg": 6.50}
        result = reconcile_unit(7800, 6.50, rate_card)
        assert result["passed"] is True

    def test_standard_kg(self):
        rate_card = {"unit": "kg", "rate_per_kg": 12.50}
        result = reconcile_unit(800, 12.50, rate_card)
        assert result["passed"] is True


class TestValidationFuelSurcharge:
    def test_standard_surcharge(self):
        rate_card = {"fuel_surcharge_percent": 8}
        result = check_fuel_surcharge("2025-01-15", rate_card, 1020, 12750)
        assert result["passed"] is True

    def test_revised_surcharge(self):
        """FB-108 scenario: use revised surcharge after revision date"""
        rate_card = {
            "fuel_surcharge_percent": 12,
            "revised_on": "2024-10-01",
            "revised_fuel_surcharge_percent": 18,
        }
        result = check_fuel_surcharge("2024-11-20", rate_card, 3825, 21250)
        assert result["passed"] is True


class TestConfidence:
    def test_high_confidence_clean_match(self):
        """FB-101: Clean match should score high"""
        matched_carrier = {"id": "CAR001", "name": "Safexpress", "match_type": "exact_id"}
        matched_contract = {
            "contract_id": "CC-001",
            "ambiguous": False,
            "rate_card": {"rate_per_kg": 15.00},
        }
        matched_shipment = {
            "id": "SHP-2025-002",
            "match_type": "explicit_reference",
        }
        validations = [
            {"check": "weight_validation", "passed": True, "deviation": 0},
            {"check": "rate_validation", "passed": True, "deviation": 0},
        ]
        score, _ = compute_confidence(matched_carrier, matched_contract, matched_shipment, validations)
        assert score >= 85, f"Expected >=85, got {score}"

    def test_low_confidence_no_matches(self):
        score, _ = compute_confidence(None, None, None, [])
        assert score < 50, f"Expected <50, got {score}"

    def test_unknown_carrier_zero(self):
        """FB-110: Unknown carrier should score 0 on carrier match"""
        score, breakdown = compute_confidence(None, None, None, [])
        assert breakdown["carrier_match"]["points"] == 0

    def test_decision_thresholds(self):
        assert decide(90) == "APPROVE"
        assert decide(70) == "AWAITING_REVIEW"
        assert decide(50) == "DISPUTE"

    def test_decision_critical_flags(self):
        """Even high confidence should dispute if there are critical flags"""
        assert decide(90, has_critical_flags=True) == "DISPUTE"
