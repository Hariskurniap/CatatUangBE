from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Category, TxType, User
from ..schemas import CategoryIn, CategoryOut
from ..security import get_current_user

router = APIRouter(prefix="/api/categories", tags=["categories"])


def get_owned_category(db: Session, user: User, category_id: int) -> Category:
    cat = db.get(Category, category_id)
    if cat is None or cat.user_id != user.id:
        raise HTTPException(404, "Kategori tidak ditemukan")
    return cat


def _clean(body: CategoryIn) -> dict:
    data = body.model_dump()
    if body.type == TxType.income:  # kelompok & budget hanya berlaku untuk pengeluaran
        data["group"] = None
        data["monthly_budget"] = None
    return data


@router.get("", response_model=list[CategoryOut])
def list_categories(type: TxType | None = None, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    q = select(Category).where(Category.user_id == user.id)
    if type:
        q = q.where(Category.type == type)
    return db.scalars(q.order_by(Category.type, Category.id)).all()


@router.post("", response_model=CategoryOut, status_code=201)
def create_category(body: CategoryIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    cat = Category(user_id=user.id, **_clean(body))
    db.add(cat)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Nama kategori sudah dipakai")
    return cat


@router.put("/{category_id}", response_model=CategoryOut)
def update_category(
    category_id: int, body: CategoryIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    cat = get_owned_category(db, user, category_id)
    if body.type != cat.type:
        raise HTTPException(422, "Jenis kategori (pemasukan/pengeluaran) tidak bisa diubah")
    for k, v in _clean(body).items():
        setattr(cat, k, v)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Nama kategori sudah dipakai")
    return cat


@router.delete("/{category_id}", status_code=204)
def delete_category(category_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Transaksi yang memakai kategori ini tetap ada, kategorinya menjadi kosong."""
    db.delete(get_owned_category(db, user, category_id))
    db.commit()
