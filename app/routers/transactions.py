import datetime as dt

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import EntryKind, Transaction, TxType, User, WalletEntry, WalletKind
from ..schemas import TransactionIn, TransactionOut, TransactionPage
from ..security import get_current_user
from ..timeutil import to_utc
from .categories import get_owned_category
from .wallets import get_owned_wallet

router = APIRouter(prefix="/api/transactions", tags=["transactions"])


def _get_owned(db: Session, user: User, tx_id: int) -> Transaction:
    tx = db.get(Transaction, tx_id)
    if tx is None or tx.user_id != user.id:
        raise HTTPException(404, "Transaksi tidak ditemukan")
    return tx


def _validate(db: Session, user: User, body: TransactionIn) -> dict:
    if body.category_id is not None:
        cat = get_owned_category(db, user, body.category_id)
        if cat.type != body.type:
            raise HTTPException(422, "Kategori tidak sesuai dengan jenis transaksi")
    data = body.model_dump(exclude={"allocations"})
    data["occurred_at"] = to_utc(body.occurred_at, user.timezone)

    if body.type == TxType.expense:
        if body.wallet_id is not None:
            get_owned_wallet(db, user, body.wallet_id)
        if body.allocations:
            raise HTTPException(422, "Pengeluaran tidak bisa dibagi ke dompet; pilih dompet pembayarnya")
    else:
        data["wallet_id"] = None  # pemasukan tidak "dibayar dari" dompet, melainkan dibagi ke dompet
        allocs = body.allocations or []
        ids = [a.wallet_id for a in allocs]
        if len(ids) != len(set(ids)):
            raise HTTPException(422, "Satu dompet hanya boleh muncul sekali dalam pembagian")
        for a in allocs:
            w = get_owned_wallet(db, user, a.wallet_id)
            if w.kind == WalletKind.rollover.value:
                raise HTTPException(422, "Dompet rollover diisi otomatis dari sisa bulanan, tidak dari pemasukan")
        total = sum((a.amount for a in allocs), 0)
        if total > body.amount:
            raise HTTPException(422, "Total pembagian ke dompet melebihi jumlah pemasukan")
    return data


@router.get("", response_model=TransactionPage)
def list_transactions(
    start: dt.datetime | None = Query(None, description="ISO datetime, inklusif"),
    end: dt.datetime | None = Query(None, description="ISO datetime, eksklusif"),
    type: TxType | None = None,
    category_id: int | None = None,
    q: str | None = None,
    limit: int = Query(100, le=1000),
    offset: int = 0,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    cond = [Transaction.user_id == user.id]
    if start:
        cond.append(Transaction.occurred_at >= to_utc(start, user.timezone))
    if end:
        cond.append(Transaction.occurred_at < to_utc(end, user.timezone))
    if type:
        cond.append(Transaction.type == type)
    if category_id:
        cond.append(Transaction.category_id == category_id)
    if q:
        like = f"%{q}%"
        cond.append(or_(Transaction.source.ilike(like), Transaction.note.ilike(like)))
    total = db.scalar(select(func.count()).select_from(Transaction).where(*cond))
    items = db.scalars(
        select(Transaction).where(*cond).order_by(Transaction.occurred_at.desc(), Transaction.id.desc())
        .limit(limit).offset(offset)
    ).all()
    return TransactionPage(items=items, total=total or 0)


def _save_allocations(db: Session, user: User, tx: Transaction, body: TransactionIn) -> None:
    """Ganti pembagian pemasukan ke dompet (dihapus semua lalu ditulis ulang)."""
    db.execute(
        delete(WalletEntry).where(WalletEntry.transaction_id == tx.id, WalletEntry.kind == EntryKind.allocation.value)
    )
    if tx.type != TxType.income:
        return
    for a in body.allocations or []:
        db.add(WalletEntry(
            user_id=user.id, wallet_id=a.wallet_id, kind=EntryKind.allocation.value, amount=a.amount,
            transaction_id=tx.id, occurred_at=tx.occurred_at,
            note=f"Pembagian dari pemasukan {tx.source}".strip(),
        ))


def _reload(db: Session, tx_id: int) -> Transaction:
    return db.scalars(select(Transaction).where(Transaction.id == tx_id).execution_options(populate_existing=True)).one()


@router.post("", response_model=TransactionOut, status_code=201)
def create_transaction(body: TransactionIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    tx = Transaction(user_id=user.id, **_validate(db, user, body))
    db.add(tx)
    db.flush()
    _save_allocations(db, user, tx, body)
    db.commit()
    return _reload(db, tx.id)


@router.put("/{tx_id}", response_model=TransactionOut)
def update_transaction(
    tx_id: int, body: TransactionIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    tx = _get_owned(db, user, tx_id)
    for k, v in _validate(db, user, body).items():
        setattr(tx, k, v)
    db.flush()
    _save_allocations(db, user, tx, body)
    db.commit()
    return _reload(db, tx.id)


@router.delete("/{tx_id}", status_code=204)
def delete_transaction(tx_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    db.delete(_get_owned(db, user, tx_id))
    db.commit()
