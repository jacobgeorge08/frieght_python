from __future__ import annotations

import networkx as nx


class GraphBuilder:
    def __init__(self):
        self.graph = nx.DiGraph()

    def add_carrier(self, carrier_id: str, data: dict):
        self.graph.add_node(f"CARRIER:{carrier_id}", type="CARRIER", **data)

    def add_contract(self, contract_id: str, data: dict):
        carrier_id = data.pop("carrier_id", None)
        self.graph.add_node(f"CONTRACT:{contract_id}", type="CONTRACT", **data)
        if carrier_id:
            self.graph.add_edge(
                f"CARRIER:{carrier_id}", f"CONTRACT:{contract_id}", relation="HAS_CONTRACT"
            )

    def add_shipment(self, shipment_id: str, data: dict):
        carrier_id = data.pop("carrier_id", None)
        contract_id = data.pop("contract_id", None)
        self.graph.add_node(f"SHIPMENT:{shipment_id}", type="SHIPMENT", **data)
        if carrier_id:
            self.graph.add_edge(
                f"CARRIER:{carrier_id}", f"SHIPMENT:{shipment_id}", relation="HANDLED_BY"
            )
        if contract_id:
            self.graph.add_edge(
                f"SHIPMENT:{shipment_id}", f"CONTRACT:{contract_id}", relation="USES_CONTRACT"
            )

    def add_bol(self, bol_id: str, data: dict):
        shipment_id = data.pop("shipment_id", None)
        self.graph.add_node(f"BOL:{bol_id}", type="BOL", **data)
        if shipment_id:
            self.graph.add_edge(
                f"BOL:{bol_id}", f"SHIPMENT:{shipment_id}", relation="FOR_SHIPMENT"
            )

    def add_freight_bill(self, bill_id: str, data: dict):
        data = dict(data)
        carrier_id = data.pop("carrier_id", None)
        shipment_ref = data.pop("shipment_ref", None)
        data["carrier_id"] = carrier_id
        data["shipment_ref"] = shipment_ref
        self.graph.add_node(f"FREIGHT_BILL:{bill_id}", type="FREIGHT_BILL", **data)
        if carrier_id:
            self.graph.add_edge(
                f"FREIGHT_BILL:{bill_id}", f"CARRIER:{carrier_id}", relation="FROM_CARRIER"
            )
        if shipment_ref:
            self.graph.add_edge(
                f"FREIGHT_BILL:{bill_id}",
                f"SHIPMENT:{shipment_ref}",
                relation="REFERENCES",
            )

    def build_from_db(self, carriers, contracts, shipments, bols, freight_bills):
        self.graph.clear()
        for c in carriers:
            self.add_carrier(
                c.id,
                {"name": c.name, "carrier_code": c.carrier_code, "status": c.status},
            )
        for ct in contracts:
            self.add_contract(
                ct.id,
                {
                    "carrier_id": ct.carrier_id,
                    "effective_date": ct.effective_date.isoformat() if ct.effective_date else None,
                    "expiry_date": ct.expiry_date.isoformat() if ct.expiry_date else None,
                    "status": ct.status,
                    "rate_cards": [
                        {
                            "lane": rc.lane,
                            "rate_per_kg": rc.rate_per_kg,
                            "rate_per_unit": rc.rate_per_unit,
                            "unit": rc.unit,
                            "unit_capacity_kg": rc.unit_capacity_kg,
                            "alternate_rate_per_kg": rc.alternate_rate_per_kg,
                            "min_charge": rc.min_charge,
                            "fuel_surcharge_percent": rc.fuel_surcharge_percent,
                            "revised_on": rc.revised_on.isoformat() if rc.revised_on else None,
                            "revised_fuel_surcharge_percent": rc.revised_fuel_surcharge_percent,
                        }
                        for rc in ct.rate_cards
                    ],
                },
            )
        for s in shipments:
            self.add_shipment(
                s.id,
                {
                    "carrier_id": s.carrier_id,
                    "contract_id": s.contract_id,
                    "lane": s.lane,
                    "shipment_date": s.shipment_date.isoformat() if s.shipment_date else None,
                    "total_weight_kg": s.total_weight_kg,
                    "status": s.status,
                },
            )
        for b in bols:
            self.add_bol(
                b.id,
                {
                    "shipment_id": b.shipment_id,
                    "delivery_date": b.delivery_date.isoformat() if b.delivery_date else None,
                    "actual_weight_kg": b.actual_weight_kg,
                },
            )
        for fb in freight_bills:
            self.add_freight_bill(
                fb.id,
                {
                    "carrier_id": fb.carrier_id,
                    "carrier_name": fb.carrier_name,
                    "bill_number": fb.bill_number,
                    "bill_date": fb.bill_date,
                    "shipment_ref": fb.shipment_reference,
                    "lane": fb.lane,
                    "billed_weight_kg": fb.billed_weight_kg,
                    "rate_per_kg": fb.rate_per_kg,
                    "base_charge": fb.base_charge,
                    "fuel_surcharge": fb.fuel_surcharge,
                    "total_amount": fb.total_amount,
                },
            )
        return self.graph
