from __future__ import annotations

import asyncio
import logging
from typing import Any

from langgraph.graph import END, StateGraph
from langgraph.types import Command

try:
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
    from psycopg_pool import AsyncConnectionPool

    HAS_POSTGRES_CHECKPOINT = True
except ImportError:
    from langgraph.checkpoint.memory import MemorySaver

    HAS_POSTGRES_CHECKPOINT = False

from app.agent.nodes import (
    apply_review_node,
    approve_node,
    check_duplicate_node,
    compute_confidence_node,
    dispute_node,
    flag_review_node,
    match_bol_node,
    match_carrier_node,
    match_contract_node,
    match_shipment_node,
    route_decision_node,
    validate_node,
)
from app.agent.state import AgentState
from app.agent.validation import run_validations
from app.config import settings
from app.graph.builder import GraphBuilder
from app.graph.queries import GraphQueries
from app.services.llm import get_llm_client

logger = logging.getLogger(__name__)

_graph_queries: GraphQueries | None = None
_compiled_graph: Any = None
_pool: Any = None
_graph_lock = asyncio.Lock()


def _build_graph() -> StateGraph:
    workflow = StateGraph(AgentState)

    workflow.add_node("check_duplicate", check_duplicate_node)
    workflow.add_node("match_carrier", match_carrier_node)
    workflow.add_node("match_contract", match_contract_node)
    workflow.add_node("match_shipment", match_shipment_node)
    workflow.add_node("match_bol", match_bol_node)
    workflow.add_node("validate", validate_node)
    workflow.add_node("compute_confidence", compute_confidence_node)
    workflow.add_node("route_decision", route_decision_node)
    workflow.add_node("approve", approve_node)
    workflow.add_node("dispute", dispute_node)
    workflow.add_node("flag_review", flag_review_node)
    workflow.add_node("apply_review", apply_review_node)

    workflow.set_entry_point("check_duplicate")

    def route_after_duplicate(state: AgentState) -> str:
        if state.get("decision") == "DISPUTE":
            return "dispute"
        return "match_carrier"

    workflow.add_conditional_edges("check_duplicate", route_after_duplicate, {
        "dispute": "dispute",
        "match_carrier": "match_carrier",
    })

    def route_after_carrier(state: AgentState) -> str:
        if state.get("decision") == "DISPUTE":
            return "dispute"
        if not state.get("matched_carrier"):
            return "flag_review"
        return "match_contract"

    workflow.add_conditional_edges("match_carrier", route_after_carrier, {
        "dispute": "dispute",
        "flag_review": "flag_review",
        "match_contract": "match_contract",
    })

    def route_after_contract(state: AgentState) -> str:
        if not state.get("matched_contract"):
            return "flag_review"
        return "match_shipment"

    workflow.add_conditional_edges("match_contract", route_after_contract, {
        "flag_review": "flag_review",
        "match_shipment": "match_shipment",
    })

    workflow.add_edge("match_shipment", "match_bol")
    workflow.add_edge("match_bol", "validate")
    workflow.add_edge("validate", "compute_confidence")
    workflow.add_edge("compute_confidence", "route_decision")

    def route_final_decision(state: AgentState) -> str:
        decision = state.get("decision", "")
        if decision == "APPROVE":
            return "approve"
        if decision == "DISPUTE":
            return "dispute"
        return "flag_review"

    workflow.add_conditional_edges("route_decision", route_final_decision, {
        "approve": "approve",
        "dispute": "dispute",
        "flag_review": "flag_review",
    })

    workflow.add_edge("approve", END)
    workflow.add_edge("dispute", END)
    workflow.add_edge("flag_review", "apply_review")
    workflow.add_edge("apply_review", END)

    return workflow


def _get_checkpointer_url() -> str:
    url = settings.database_url
    url = url.replace("+asyncpg", "")
    return url


async def init_workflow():
    global _graph_queries, _compiled_graph, _pool
    async with _graph_lock:
        if _compiled_graph is not None:
            return

        logger.info("Initializing LangGraph workflow...")

        if HAS_POSTGRES_CHECKPOINT:
            checkpointer_url = _get_checkpointer_url()
            logger.info("Using Postgres checkpointer.")

            from psycopg import AsyncConnection

            setup_conn = await AsyncConnection.connect(checkpointer_url, autocommit=True)
            try:
                setup_checkpointer = AsyncPostgresSaver(setup_conn)
                await setup_checkpointer.setup()
            finally:
                await setup_conn.close()

            async def configure_conn(conn):
                await conn.set_autocommit(True)

            _pool = AsyncConnectionPool(
                checkpointer_url,
                min_size=2,
                max_size=10,
                configure=configure_conn,
            )
            await _pool.open()
            checkpointer = AsyncPostgresSaver(_pool)
        else:
            logger.info("Postgres checkpointer not available. Using in-memory checkpointer.")
            checkpointer = MemorySaver()

        workflow = _build_graph()
        _compiled_graph = workflow.compile(checkpointer=checkpointer)
        _graph_queries = GraphQueries(GraphBuilder().graph)
        logger.info("LangGraph workflow compiled.")


def get_graph_queries() -> GraphQueries:
    if _graph_queries is None:
        raise RuntimeError("Workflow not initialized. Call init_workflow() first.")
    return _graph_queries


def get_compiled_graph():
    if _compiled_graph is None:
        raise RuntimeError("Workflow not initialized. Call init_workflow() first.")
    return _compiled_graph


async def shutdown_workflow():
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None
        logger.info("Checkpointer pool closed.")


async def refresh_graph_queries(db_session):
    """Rebuild the NetworkX graph from current DB state."""
    from sqlalchemy import select

    from app.models.bol import BillOfLading
    from app.models.carrier import Carrier
    from app.models.contract import CarrierContract
    from app.models.freight_bill import FreightBill
    from app.models.shipment import Shipment

    global _graph_queries

    carriers = (await db_session.execute(select(Carrier))).scalars().all()
    contracts = (await db_session.execute(select(CarrierContract))).scalars().all()
    # Eager load rate_cards
    from sqlalchemy.orm import selectinload

    contracts = (
        (await db_session.execute(select(CarrierContract).options(selectinload(CarrierContract.rate_cards))))
        .scalars()
        .all()
    )
    shipments = (await db_session.execute(select(Shipment))).scalars().all()
    bols = (await db_session.execute(select(BillOfLading))).scalars().all()
    freight_bills = (await db_session.execute(select(FreightBill))).scalars().all()

    builder = GraphBuilder()
    builder.build_from_db(carriers, contracts, shipments, bols, freight_bills)
    _graph_queries = GraphQueries(builder.graph)


async def run_agent_for_bill(
    freight_bill: dict,
) -> dict:
    """Run the LangGraph agent for a freight bill. Returns the final state.
    
    The matching (carrier, contract, shipment, BOL) is done before invoking
    LangGraph, and the results are set in the initial state. LangGraph handles
    validation, confidence scoring, decision routing, and interrupt for review.
    """
    queries = get_graph_queries()
    graph = get_compiled_graph()

    bill_id = freight_bill["id"]
    config = {"configurable": {"thread_id": bill_id}}

    existing = queries.find_existing_freight_bills(
        freight_bill["bill_number"], freight_bill.get("carrier_id")
    )
    existing = [e for e in existing if e.get("id") != bill_id]

    matched_carrier_list = queries.find_carrier(
        freight_bill.get("carrier_id"), freight_bill.get("carrier_name")
    )
    matched_carrier = matched_carrier_list[0] if matched_carrier_list else None

    llm_used_for_carrier = False
    if not matched_carrier and freight_bill.get("carrier_name"):
        llm = get_llm_client()
        if llm.available:
            all_carriers = queries.get_all_carriers()
            llm_result = await llm.normalize_carrier_name(
                freight_bill["carrier_name"], all_carriers
            )
            if llm_result:
                matched_carrier = {
                    "id": llm_result["carrier"]["id"],
                    "name": llm_result["carrier"]["name"],
                    "carrier_code": llm_result["carrier"].get("carrier_code", ""),
                    "match_type": "fuzzy",
                    "llm_confidence": llm_result.get("llm_confidence", 0.5),
                }
                llm_used_for_carrier = True
                logger.info(
                    "LLM matched carrier '%s' → '%s' (confidence: %.2f)",
                    freight_bill["carrier_name"],
                    matched_carrier["name"],
                    matched_carrier["llm_confidence"],
                )

    matched_contract = None
    contract_candidates = []
    if matched_carrier:
        contract_candidates = queries.find_contracts_for_lane(
            matched_carrier["id"], freight_bill["lane"], freight_bill["bill_date"]
        )
        if contract_candidates:
            exact_rate = [
                c
                for c in contract_candidates
                if (c["rate_card"].get("rate_per_kg") or 0) > 0
                and abs((c["rate_card"].get("rate_per_kg") or 0) - freight_bill["rate_per_kg"]) < 0.01
            ]
            if exact_rate:
                matched_contract = exact_rate[0]
                if len(exact_rate) > 1:
                    matched_contract["ambiguous"] = True
                else:
                    matched_contract["ambiguous"] = False
            elif len(contract_candidates) == 1:
                matched_contract = contract_candidates[0]
            else:
                matched_contract = contract_candidates[-1]
                matched_contract["selected_by_recency"] = True
                matched_contract["ambiguous"] = True

    matched_shipment = None
    if freight_bill.get("shipment_reference"):
        candidates = queries.find_shipment(
            freight_bill["shipment_reference"], freight_bill.get("carrier_id"), freight_bill["lane"]
        )
        if candidates:
            matched_shipment = candidates[0]
    if not matched_shipment and matched_carrier:
        candidates = queries.find_shipment(None, matched_carrier["id"], freight_bill["lane"])
        if len(candidates) == 1:
            matched_shipment = candidates[0]

    matched_bols = []
    if matched_shipment:
        matched_bols = queries.find_bols_for_shipment(matched_shipment["id"])

    all_bills_for_shipment = []
    if matched_shipment:
        all_bills_for_shipment = queries.find_freight_bills_for_shipment(matched_shipment["id"])
        all_bills_for_shipment = [b for b in all_bills_for_shipment if b.get("id") != bill_id]

    validation_results = run_validations(
        freight_bill,
        matched_contract,
        matched_shipment,
        matched_bols,
        existing + all_bills_for_shipment,
        settings.weight_tolerance,
        settings.rate_tolerance,
    )

    initial_state: AgentState = {
        "freight_bill_id": bill_id,
        "freight_bill": freight_bill,
        "matched_carrier": matched_carrier,
        "matched_contract": matched_contract,
        "matched_shipment": matched_shipment,
        "matched_bols": matched_bols,
        "validation_results": validation_results,
        "confidence_score": 0,
        "confidence_breakdown": {},
        "decision": "",
        "evidence": [],
        "error_message": None,
        "reviewer_decision": None,
        "reviewer_notes": None,
    }

    result = await graph.ainvoke(initial_state, config)

    llm = get_llm_client()
    if llm.available:
        explanation = await llm.generate_explanation(
            result.get("decision", "UNKNOWN"),
            result.get("evidence", []),
        )
        if explanation:
            evidence = list(result.get("evidence", []))
            evidence.append(f"[LLM] {explanation}")
            result["evidence"] = evidence
            result["llm_explanation"] = explanation

    return result


async def resume_agent(bill_id: str, decision: str, notes: str | None = None) -> dict:
    graph = get_compiled_graph()
    config = {"configurable": {"thread_id": bill_id}}

    cmd = Command(resume={"reviewer_decision": decision, "reviewer_notes": notes or ""})
    result = await graph.ainvoke(cmd, config)

    llm = get_llm_client()
    if llm.available:
        explanation = await llm.generate_explanation(
            result.get("decision", "UNKNOWN"),
            result.get("evidence", []),
        )
        if explanation:
            evidence = list(result.get("evidence", []))
            evidence.append(f"[LLM] {explanation}")
            result["evidence"] = evidence
            result["llm_explanation"] = explanation

    return result
