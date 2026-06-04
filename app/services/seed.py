import json
from datetime import date, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.bol import BillOfLading
from app.models.carrier import Carrier
from app.models.contract import CarrierContract, ContractRateCard
from app.models.freight_bill import FreightBill
from app.models.shipment import Shipment


def _parse_date(s: str) -> date:
    if not s:
        return None
    return datetime.strptime(s, "%Y-%m-%d").date()


async def seed_from_json(db: AsyncSession, filepath: str | Path) -> dict:
    data = json.loads(Path(filepath).read_text())
    counts = {}

    carriers = [
        Carrier(
            id=c["id"],
            name=c["name"],
            carrier_code=c["carrier_code"],
            gstin=c.get("gstin"),
            bank_account=c.get("bank_account"),
            status=c.get("status", "active"),
            onboarded_on=_parse_date(c.get("onboarded_on")),
        )
        for c in data.get("carriers", [])
    ]
    db.add_all(carriers)
    counts["carriers"] = len(carriers)

    contracts = []
    rate_cards = []
    for c in data.get("carrier_contracts", []):
        contracts.append(
            CarrierContract(
                id=c["id"],
                carrier_id=c["carrier_id"],
                effective_date=_parse_date(c["effective_date"]),
                expiry_date=_parse_date(c["expiry_date"]),
                status=c.get("status", "active"),
                notes=c.get("notes"),
            )
        )
        for rc in c.get("rate_card", []):
            rate_cards.append(
                ContractRateCard(
                    contract_id=c["id"],
                    lane=rc["lane"],
                    description=rc.get("description"),
                    rate_per_kg=rc.get("rate_per_kg"),
                    rate_per_unit=rc.get("rate_per_unit"),
                    unit=rc.get("unit", "kg"),
                    unit_capacity_kg=rc.get("unit_capacity_kg"),
                    alternate_rate_per_kg=rc.get("alternate_rate_per_kg"),
                    min_charge=rc.get("min_charge", 0),
                    fuel_surcharge_percent=rc.get("fuel_surcharge_percent", 0),
                    revised_on=_parse_date(rc.get("revised_on")),
                    revised_fuel_surcharge_percent=rc.get("revised_fuel_surcharge_percent"),
                )
            )
    db.add_all(contracts)
    db.add_all(rate_cards)
    counts["contracts"] = len(contracts)
    counts["rate_cards"] = len(rate_cards)

    shipments = [
        Shipment(
            id=s["id"],
            carrier_id=s.get("carrier_id"),
            contract_id=s.get("contract_id"),
            lane=s["lane"],
            shipment_date=_parse_date(s["shipment_date"]),
            status=s.get("status", "pending"),
            total_weight_kg=s.get("total_weight_kg"),
            notes=s.get("notes"),
        )
        for s in data.get("shipments", [])
    ]
    db.add_all(shipments)
    counts["shipments"] = len(shipments)

    bols = [
        BillOfLading(
            id=b["id"],
            shipment_id=b["shipment_id"],
            delivery_date=_parse_date(b["delivery_date"]),
            actual_weight_kg=b.get("actual_weight_kg"),
            notes=b.get("notes"),
        )
        for b in data.get("bills_of_lading", [])
    ]
    db.add_all(bols)
    counts["bills_of_lading"] = len(bols)

    await db.flush()
    return counts


async def is_db_seeded(db: AsyncSession) -> bool:
    result = await db.execute(select(Carrier).limit(1))
    return result.scalar_one_or_none() is not None
