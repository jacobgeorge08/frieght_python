from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.workflow import (
    init_workflow,
    refresh_graph_queries,
    run_agent_for_bill,
    resume_agent,
    shutdown_workflow,
)
from app.config import settings
from app.database import async_session_factory, engine, init_db
from app.dependencies import get_db
from app.models.freight_bill import FreightBill
from app.schemas.freight_bill import (
    FreightBillRequest,
    FreightBillResponse,
    ReviewQueueItem,
    ReviewSubmission,
)
from app.services.llm import get_llm_client
from app.services.seed import is_db_seeded, seed_from_json

logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    max_retries = 30
    for i in range(max_retries):
        try:
            await init_db()
            logger.info("Database tables created.")
            break
        except Exception as e:
            if i < max_retries - 1:
                logger.info(f"Waiting for database... attempt {i + 1}/{max_retries}")
                await asyncio.sleep(2)
            else:
                logger.error(f"Database initialization failed after {max_retries} attempts: {e}")
                raise

    async with async_session_factory() as session:
        if not await is_db_seeded(session):
            logger.info("Seeding database from seed_data.json...")
            counts = await seed_from_json(session, settings.seed_data_path)
            await session.commit()
            logger.info(f"Seed complete: {counts}")
        else:
            logger.info("Database already seeded.")

    async with async_session_factory() as session:
        logger.info("Initializing LangGraph workflow...")
        for i in range(10):
            try:
                await init_workflow()
                await refresh_graph_queries(session)
                logger.info("LangGraph workflow initialized.")
                break
            except Exception as e:
                if i < 9:
                    logger.info(f"Workflow init attempt {i + 1}/10: {e}")
                    await asyncio.sleep(3)
                else:
                    logger.error(f"Workflow initialization failed: {e}")
                    raise

    llm = get_llm_client()
    await llm.initialize()

    logger.info("Application startup complete.")
    yield
    await shutdown_workflow()
    await engine.dispose()
    logger.info("Application shutdown.")


app = FastAPI(title="Freight Bill Processor", lifespan=lifespan)


@app.post("/freight-bills", response_model=FreightBillResponse)
async def ingest_freight_bill(
    bill_data: FreightBillRequest, db: AsyncSession = Depends(get_db)
):
    existing = await db.execute(select(FreightBill).where(FreightBill.id == bill_data.id))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail=f"Freight bill {bill_data.id} already exists.")

    fb = FreightBill(
        id=bill_data.id,
        carrier_id=bill_data.carrier_id,
        carrier_name=bill_data.carrier_name,
        bill_number=bill_data.bill_number,
        bill_date=bill_data.bill_date,
        shipment_reference=bill_data.shipment_reference,
        lane=bill_data.lane,
        billed_weight_kg=bill_data.billed_weight_kg,
        rate_per_kg=bill_data.rate_per_kg,
        billing_unit=bill_data.billing_unit,
        base_charge=bill_data.base_charge,
        fuel_surcharge=bill_data.fuel_surcharge,
        gst_amount=bill_data.gst_amount,
        total_amount=bill_data.total_amount,
        status="PROCESSING",
    )
    db.add(fb)
    await db.commit()
    await db.refresh(fb)

    await refresh_graph_queries(db)

    fb_dict = {
        "id": fb.id,
        "carrier_id": fb.carrier_id,
        "carrier_name": fb.carrier_name,
        "bill_number": fb.bill_number,
        "bill_date": fb.bill_date,
        "shipment_reference": fb.shipment_reference,
        "lane": fb.lane,
        "billed_weight_kg": fb.billed_weight_kg,
        "rate_per_kg": fb.rate_per_kg,
        "billing_unit": fb.billing_unit,
        "base_charge": fb.base_charge,
        "fuel_surcharge": fb.fuel_surcharge,
        "gst_amount": fb.gst_amount,
        "total_amount": fb.total_amount,
    }

    try:
        result = await run_agent_for_bill(fb_dict)
    except Exception as e:
        logger.exception(f"Agent failed for {fb.id}: {e}")
        fb.status = "ERROR"
        fb.error_message = str(e)
        fb.decision = "DISPUTE"
        await db.commit()
        await db.refresh(fb)
        return FreightBillResponse.model_validate(fb)

    fb.status = _status_from_decision(result.get("decision", ""))
    fb.decision = result.get("decision")
    fb.confidence_score = result.get("confidence_score")
    fb.confidence_breakdown = result.get("confidence_breakdown")
    fb.evidence = result.get("evidence", [])
    fb.llm_explanation = result.get("llm_explanation")
    fb.matched_carrier_id = (
        result.get("matched_carrier", {}).get("id")
        if isinstance(result.get("matched_carrier"), dict)
        else None
    )
    fb.matched_contract_id = (
        result.get("matched_contract", {}).get("contract_id")
        if isinstance(result.get("matched_contract"), dict)
        else None
    )
    fb.matched_shipment_id = (
        result.get("matched_shipment", {}).get("id")
        if isinstance(result.get("matched_shipment"), dict)
        else None
    )
    fb.matched_bol_ids = [
        b.get("id") for b in (result.get("matched_bols") or [])
    ]
    fb.validation_results = result.get("validation_results")
    if fb.status == "AWAITING_REVIEW":
        fb.decision = fb.decision or "AWAITING_REVIEW"
    if not fb.decision and fb.status == "PROCESSING":
        fb.status = "AWAITING_REVIEW"
        fb.decision = "AWAITING_REVIEW"
    await db.commit()
    await db.refresh(fb)

    return FreightBillResponse.model_validate(fb)


@app.get("/freight-bills/{bill_id}", response_model=FreightBillResponse)
async def get_freight_bill(bill_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(FreightBill).where(FreightBill.id == bill_id))
    fb = result.scalar_one_or_none()
    if not fb:
        raise HTTPException(status_code=404, detail="Freight bill not found.")
    return FreightBillResponse.model_validate(fb)


@app.get("/review-queue", response_model=list[ReviewQueueItem])
async def get_review_queue(db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(FreightBill).where(FreightBill.status == "AWAITING_REVIEW")
    )
    bills = result.scalars().all()
    return [ReviewQueueItem.model_validate(b) for b in bills]


@app.post("/review/{bill_id}", response_model=FreightBillResponse)
async def submit_review(
    bill_id: str, review: ReviewSubmission, db: AsyncSession = Depends(get_db)
):
    result = await db.execute(select(FreightBill).where(FreightBill.id == bill_id))
    fb = result.scalar_one_or_none()
    if not fb:
        raise HTTPException(status_code=404, detail="Freight bill not found.")
    if fb.status != "AWAITING_REVIEW":
        raise HTTPException(
            status_code=409,
            detail=f"Bill is not awaiting review (current status: {fb.status}).",
        )

    try:
        agent_result = await resume_agent(bill_id, review.decision, review.notes)
    except Exception as e:
        logger.exception(f"Review resume failed for {bill_id}: {e}")
        fb.status = "ERROR"
        fb.error_message = str(e)
        await db.commit()
        await db.refresh(fb)
        return FreightBillResponse.model_validate(fb)

    fb.reviewer_decision = review.decision
    fb.reviewer_notes = review.notes
    fb.decision = agent_result.get("decision")
    fb.status = _status_from_decision(fb.decision)
    fb.evidence = agent_result.get("evidence", fb.evidence or [])
    fb.llm_explanation = agent_result.get("llm_explanation") or fb.llm_explanation
    fb.confidence_score = agent_result.get("confidence_score", fb.confidence_score)
    await db.commit()
    await db.refresh(fb)

    return FreightBillResponse.model_validate(fb)


def _status_from_decision(decision: str) -> str:
    if not decision:
        return "PROCESSING"
    decision = decision.upper()
    if decision == "APPROVE":
        return "APPROVED"
    if decision == "DISPUTE":
        return "DISPUTED"
    if decision == "AWAITING_REVIEW":
        return "AWAITING_REVIEW"
    return decision
