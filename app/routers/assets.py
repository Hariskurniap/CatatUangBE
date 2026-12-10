from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Asset, User
from ..schemas import AssetIn, AssetOut
from ..security import get_current_user

router = APIRouter(prefix="/api/assets", tags=["assets"])


def _get_owned(db: Session, user: User, asset_id: int) -> Asset:
    a = db.get(Asset, asset_id)
    if a is None or a.user_id != user.id:
        raise HTTPException(404, "Aset tidak ditemukan")
    return a


@router.get("", response_model=list[AssetOut])
def list_assets(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return db.scalars(select(Asset).where(Asset.user_id == user.id).order_by(Asset.value.desc())).all()


@router.post("", response_model=AssetOut, status_code=201)
def create_asset(body: AssetIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    a = Asset(user_id=user.id, **body.model_dump())
    db.add(a)
    db.commit()
    db.refresh(a)
    return a


@router.put("/{asset_id}", response_model=AssetOut)
def update_asset(asset_id: int, body: AssetIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    a = _get_owned(db, user, asset_id)
    for k, v in body.model_dump().items():
        setattr(a, k, v)
    db.commit()
    db.refresh(a)
    return a


@router.delete("/{asset_id}", status_code=204)
def delete_asset(asset_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    db.delete(_get_owned(db, user, asset_id))
    db.commit()
