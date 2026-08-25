"""Merchant-facing view (spec section 48).

Answers "Why are my deliveries failing today?" using actual current demo data:
NDR count, high-priority NDRs, expected recoverable GMV, the largest courier and
geographic concentrations, and the recommended priority orders.
"""
from __future__ import annotations

from fastapi import APIRouter
from sqlalchemy import desc, func, select

from app.services.health import model_health
from shared.config import settings
from shared.database.models import Order, Prediction, Shipment
from shared.database.session import session_scope

router = APIRouter(prefix="/api/v1/merchant", tags=["merchant"])


@router.get("/summary")
async def summary():
    async with session_scope() as session:
        ndr_count = await session.scalar(
            select(func.count()).select_from(Shipment).where(Shipment.current_status == "NDR")
        ) or 0

        # latest prediction per NDR shipment (join to order for value + geo)
        rows = (await session.execute(
            select(Prediction, Shipment, Order)
            .join(Shipment, Shipment.shipment_id == Prediction.shipment_id)
            .join(Order, Order.order_id == Shipment.order_id)
            .where(Shipment.current_status == "NDR")
            .order_by(desc(Prediction.predicted_at))
            .limit(500)
        )).all()

        # keep only the newest prediction per shipment
        seen: set[str] = set()
        latest = []
        for pred, ship, order in rows:
            if ship.shipment_id in seen:
                continue
            seen.add(ship.shipment_id)
            latest.append((pred, ship, order))

        total_gmv = round(sum(p.expected_recoverable_gmv for p, _, _ in latest), 2)
        high_priority = [
            (p, s, o) for p, s, o in latest
            if p.recovery_probability >= settings.agent_high_prob_threshold
            and p.expected_recoverable_gmv >= settings.agent_high_gmv_threshold
        ]

        courier_conc: dict[str, int] = {}
        geo_conc: dict[str, int] = {}
        for _, s, o in latest:
            courier_conc[s.courier_id] = courier_conc.get(s.courier_id, 0) + 1
            geo_conc[o.pincode] = geo_conc.get(o.pincode, 0) + 1

        top_courier = max(courier_conc.items(), key=lambda kv: kv[1], default=("-", 0))
        top_geo = max(geo_conc.items(), key=lambda kv: kv[1], default=("-", 0))

        recommended = sorted(
            latest, key=lambda t: t[0].expected_recoverable_gmv, reverse=True
        )[:8]

        mh = await model_health(session)

    return {
        "answer": _answer(ndr_count, len(high_priority), total_gmv, top_courier, top_geo, mh),
        "ndr_count": ndr_count,
        "high_priority_ndrs": len(high_priority),
        "expected_recoverable_gmv": total_gmv,
        "largest_courier_concentration": {"courier_id": top_courier[0], "count": top_courier[1]},
        "largest_geographic_concentration": {"pincode": top_geo[0], "count": top_geo[1]},
        "model_status": mh["status"],
        "recommended_priority_orders": [{
            "shipment_id": s.shipment_id, "order_id": o.order_id,
            "courier_id": s.courier_id, "pincode": o.pincode,
            "order_value": o.order_value,
            "recovery_probability": p.recovery_probability,
            "expected_recoverable_gmv": p.expected_recoverable_gmv,
        } for p, s, o in recommended],
    }


def _answer(ndr, high, gmv, courier, geo, mh) -> str:
    if mh["status"] != "HEALTHY":
        return (f"Model is {mh['status']} ({mh['reason']}). Recovery actions are paused by the "
                f"guardrails until data health is restored. {ndr} NDRs are waiting.")
    return (f"You have {ndr} NDRs today; {high} are high-priority. Estimated recoverable GMV is "
            f"Rs.{gmv:,.0f}. Most failures are on {courier[0]} ({courier[1]}) and pincode "
            f"{geo[0]} ({geo[1]}). The agent recommends prioritising the highest-GMV orders below.")
