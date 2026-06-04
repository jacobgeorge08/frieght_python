from __future__ import annotations

from datetime import date, datetime

import networkx as nx


class GraphQueries:
    def __init__(self, graph: nx.DiGraph):
        self.graph = graph

    def find_carrier(self, carrier_id: str | None, carrier_name: str | None) -> list[dict]:
        results = []
        for node, data in self.graph.nodes(data=True):
            if data.get("type") != "CARRIER":
                continue
            cid = node.removeprefix("CARRIER:")
            if carrier_id and cid == carrier_id:
                results.append({"id": cid, **data, "match_type": "exact_id"})
            elif carrier_name and data.get("name", "").lower() == carrier_name.lower():
                results.append({"id": cid, **data, "match_type": "exact_name"})
        return results

    def get_all_carriers(self) -> list[dict]:
        results = []
        for node, data in self.graph.nodes(data=True):
            if data.get("type") != "CARRIER":
                continue
            cid = node.removeprefix("CARRIER:")
            results.append({"id": cid, "name": data.get("name", ""), "carrier_code": data.get("carrier_code", "")})
        return results

    def find_contracts_for_lane(
        self, carrier_id: str, lane: str, bill_date_str: str
    ) -> list[dict]:
        bill_date = datetime.strptime(bill_date_str, "%Y-%m-%d").date()
        results = []
        carrier_node = f"CARRIER:{carrier_id}"
        if carrier_node not in self.graph:
            return results

        for _, contract_node in self.graph.out_edges(carrier_node):
            ct = self.graph.nodes[contract_node]
            if ct.get("type") != "CONTRACT":
                continue
            effective = self._parse_date(ct.get("effective_date"))
            expiry = self._parse_date(ct.get("expiry_date"))
            if effective and expiry and not (effective <= bill_date <= expiry):
                continue
            for rc in ct.get("rate_cards", []):
                if rc["lane"] == lane:
                    results.append(
                        {
                            "contract_id": contract_node.removeprefix("CONTRACT:"),
                            "effective_date": ct.get("effective_date"),
                            "expiry_date": ct.get("expiry_date"),
                            "status": ct.get("status"),
                            "rate_card": rc,
                        }
                    )
        return results

    def find_shipment(
        self, shipment_reference: str | None, carrier_id: str | None, lane: str | None
    ) -> list[dict]:
        results = []
        if shipment_reference:
            node = f"SHIPMENT:{shipment_reference}"
            if node in self.graph:
                data = self.graph.nodes[node]
                results.append(
                    {"id": shipment_reference, **data, "match_type": "explicit_reference"}
                )
                return results

        for node, data in self.graph.nodes(data=True):
            if data.get("type") != "SHIPMENT":
                continue
            sid = node.removeprefix("SHIPMENT:")
            match = False
            match_type = ""
            if carrier_id:
                shp_carrier = data.get("carrier_id", "")
                if shp_carrier == carrier_id:
                    match = True
            if lane and data.get("lane") == lane:
                if match:
                    match_type = "carrier_and_lane"
                else:
                    match = True
                    match_type = "lane_only"
            if match:
                results.append({"id": sid, **data, "match_type": match_type})
        return results

    def find_bols_for_shipment(self, shipment_id: str) -> list[dict]:
        results = []
        shipment_node = f"SHIPMENT:{shipment_id}"
        if shipment_node not in self.graph:
            return results

        for bol_node, _ in self.graph.in_edges(shipment_node):
            bol = self.graph.nodes[bol_node]
            if bol.get("type") == "BOL":
                results.append(
                    {"id": bol_node.removeprefix("BOL:"), **bol}
                )
        return results

    def find_existing_freight_bills(
        self, bill_number: str, carrier_id: str | None
    ) -> list[dict]:
        results = []
        for node, data in self.graph.nodes(data=True):
            if data.get("type") != "FREIGHT_BILL":
                continue
            fb_carrier = data.get("carrier_id")
            fb_number = data.get("bill_number")
            if fb_number == bill_number and fb_carrier == carrier_id:
                results.append({"id": node.removeprefix("FREIGHT_BILL:"), **data})
        return results

    def find_freight_bills_for_shipment(self, shipment_id: str) -> list[dict]:
        results = []
        shipment_node = f"SHIPMENT:{shipment_id}"
        if shipment_node not in self.graph:
            return results

        for fb_node, _ in self.graph.in_edges(shipment_node):
            fb = self.graph.nodes[fb_node]
            if fb.get("type") == "FREIGHT_BILL":
                results.append({"id": fb_node.removeprefix("FREIGHT_BILL:"), **fb})
        return results

    @staticmethod
    def _parse_date(s: str | None) -> date | None:
        if not s:
            return None
        return datetime.strptime(s, "%Y-%m-%d").date()
