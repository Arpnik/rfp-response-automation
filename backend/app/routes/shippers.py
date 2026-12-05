from fastapi import APIRouter, Depends
from sqlmodel import Session, select

from ai_workflows.persistence.repo import aware
from backend.app.persistence.session import get_session
from models.api.response.shipper_list import ShipperListResponse, ShipperView
from models.db.tables import Shipper, ShipperAddress

router = APIRouter(tags=["shippers"])


@router.get("/shippers", response_model=ShipperListResponse)
def list_shippers(s: Session = Depends(get_session)) -> ShipperListResponse:
    items = []
    for sh in s.exec(select(Shipper).order_by(Shipper.name)).all():
        addrs = s.exec(select(ShipperAddress).where(ShipperAddress.shipper_id == sh.id)).all()
        items.append(
            ShipperView(
                id=sh.id,
                name=sh.name,
                company=sh.company,
                status=sh.status,
                approved_by=sh.approved_by,
                approved_at=aware(sh.approved_at),
                addresses=[{"email": a.email, "match_source": a.match_source} for a in addrs],
            )
        )
    return ShipperListResponse(items=items)
