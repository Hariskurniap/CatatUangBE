import datetime as dt
from collections import defaultdict
from decimal import Decimal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import EntryKind, Transaction, TxType, User, Wallet, WalletEntry, WalletKind
from ..schemas import TransferIn, WalletHistory, WalletHistoryItem, WalletIn, WalletOut, WalletsOverview
from ..security import get_current_user
from ..timeutil import month_bounds
from ..wallet_service import ZERO, balances, ensure_wallets, month_flows, period_label, run_rollovers

router = APIRouter(prefix="/api/wallets", tags=["wallets"])


def get_owned_wallet(db: Session, user: User, wallet_id: int) -> Wallet:
    w = db.get(Wallet, wallet_id)
    if w is None or w.user_id != user.id:
        raise HTTPException(404, "Dompet tidak ditemukan")
    return w


def _month(user: User, month: str | None) -> tuple[int, int]:
    if month:
        y, m = map(int, month.split("-"))
        return y, m
    now = dt.datetime.now(ZoneInfo(user.timezone))
    return now.year, now.month


def _out(w: Wallet, bal: dict, flows: dict) -> WalletOut:
    f = flows.get(w.id, {"in": ZERO, "out": ZERO})
    return WalletOut(
        id=w.id, name=w.name, icon=w.icon, description=w.description, kind=w.kind, is_system=w.is_system,
        monthly_allocation=w.monthly_allocation, sort_order=w.sort_order,
        balance=bal.get(w.id, ZERO), month_in=f["in"], month_out=f["out"],
    )


@router.get("", response_model=WalletsOverview)
def list_wallets(
    month: str | None = Query(None, pattern=r"^\d{4}-\d{2}$"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rolled = run_rollovers(db, user)  # tutup bulan yang sudah lewat (otomatis)
    db.commit()
    y, m = _month(user, month)
    start, end = month_bounds(y, m, user.timezone)
    wallets = list(db.scalars(select(Wallet).where(Wallet.user_id == user.id).order_by(Wallet.sort_order, Wallet.id)))
    bal = balances(db, user.id)
    flows = month_flows(db, user.id, start, end)

    income = db.scalar(
        select(func.coalesce(func.sum(Transaction.amount), 0)).where(
            Transaction.user_id == user.id, Transaction.type == TxType.income,
            Transaction.occurred_at >= start, Transaction.occurred_at < end,
        )
    ) or ZERO
    allocated = db.scalar(
        select(func.coalesce(func.sum(WalletEntry.amount), 0))
        .join(Transaction, Transaction.id == WalletEntry.transaction_id)
        .where(WalletEntry.user_id == user.id, WalletEntry.kind == EntryKind.allocation.value,
               Transaction.occurred_at >= start, Transaction.occurred_at < end)
    ) or ZERO
    return WalletsOverview(
        month=f"{y:04d}-{m:02d}",
        wallets=[_out(w, bal, flows) for w in wallets],
        total_balance=sum((bal.get(w.id, ZERO) for w in wallets), ZERO),
        income_this_month=Decimal(income),
        unallocated_this_month=max(Decimal(income) - Decimal(allocated), ZERO),
        rolled_over=rolled,
    )


@router.post("", response_model=WalletOut, status_code=201)
def create_wallet(body: WalletIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ensure_wallets(db, user)
    w = Wallet(user_id=user.id, **body.model_dump())
    db.add(w)
    db.commit()
    return _out(w, {}, {})


@router.put("/{wallet_id}", response_model=WalletOut)
def update_wallet(wallet_id: int, body: WalletIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    w = get_owned_wallet(db, user, wallet_id)
    data = body.model_dump()
    if w.is_system:  # dompet rollover: hanya tampilan yang boleh diubah
        data = {k: data[k] for k in ("name", "icon", "description")}
    for k, v in data.items():
        setattr(w, k, v)
    db.commit()
    return _out(w, balances(db, user.id), {})


@router.delete("/{wallet_id}", status_code=204)
def delete_wallet(wallet_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    w = get_owned_wallet(db, user, wallet_id)
    if w.is_system:
        raise HTTPException(409, "Dompet rollover tidak bisa dihapus")
    bal = balances(db, user.id).get(w.id, ZERO)
    if bal != 0:
        raise HTTPException(409, f"Saldo dompet masih Rp {bal:,.0f}. Pindahkan saldonya dulu sebelum menghapus.".replace(",", "."))
    db.delete(w)
    db.commit()


@router.post("/transfer", status_code=201)
def transfer(body: TransferIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Pindahkan saldo antar dompet, mis. dari Rollover ke Tabungan."""
    src = get_owned_wallet(db, user, body.from_wallet_id)
    dst = get_owned_wallet(db, user, body.to_wallet_id)
    if src.id == dst.id:
        raise HTTPException(422, "Dompet asal dan tujuan harus berbeda")
    available = balances(db, user.id).get(src.id, ZERO)
    if body.amount > available:
        raise HTTPException(422, f"Saldo {src.name} tidak cukup (sisa Rp {available:,.0f})".replace(",", "."))
    now = dt.datetime.now(dt.timezone.utc)
    db.add(WalletEntry(user_id=user.id, wallet_id=src.id, kind=EntryKind.transfer_out.value, amount=-body.amount,
                       counterpart_wallet_id=dst.id, note=body.note, occurred_at=now))
    db.add(WalletEntry(user_id=user.id, wallet_id=dst.id, kind=EntryKind.transfer_in.value, amount=body.amount,
                       counterpart_wallet_id=src.id, note=body.note, occurred_at=now))
    db.commit()
    return {"ok": True}


def _cp_name(e: WalletEntry) -> str:
    return f"{e.counterpart.icon} {e.counterpart.name}" if e.counterpart else "dompet yang sudah dihapus"


@router.get("/{wallet_id}/history", response_model=WalletHistory)
def wallet_history(
    wallet_id: int,
    month: str | None = Query(None, pattern=r"^\d{4}-\d{2}$"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Mutasi dompet dalam sebulan, lengkap dengan penjelasan asal & tujuan setiap rupiah."""
    run_rollovers(db, user)
    db.commit()
    w = get_owned_wallet(db, user, wallet_id)
    y, m = _month(user, month)
    start, end = month_bounds(y, m, user.timezone)

    items: list[WalletHistoryItem] = []
    sources: dict[str, Decimal] = defaultdict(lambda: ZERO)
    entries = db.scalars(
        select(WalletEntry).where(WalletEntry.user_id == user.id, WalletEntry.wallet_id == w.id,
                                  WalletEntry.occurred_at >= start, WalletEntry.occurred_at < end)
    )
    for e in entries:
        if e.kind == EntryKind.allocation.value:
            tx = e.transaction
            cat = f"{tx.category.icon} {tx.category.name}" if tx and tx.category else "Pemasukan"
            title, subtitle = f"Dari pemasukan {cat}", (tx.source if tx else "") or e.note
            sources[f"Pemasukan · {cat}"] += e.amount
        elif e.kind == EntryKind.rollover_in.value:
            title, subtitle = f"Sisa dompet {_cp_name(e)}", f"Sisa akhir bulan {period_label(e.period)}"
            sources[f"Sisa {_cp_name(e)}"] += e.amount
        elif e.kind == EntryKind.rollover_out.value:
            title, subtitle = f"Sisa bulan dipindah ke {_cp_name(e)}", f"Tutup bulan {period_label(e.period)}"
        elif e.kind == EntryKind.transfer_in.value:
            title, subtitle = f"Pindahan dari {_cp_name(e)}", e.note
            sources[f"Pindahan {_cp_name(e)}"] += e.amount
        else:
            title, subtitle = f"Dipindah ke {_cp_name(e)}", e.note
        items.append(WalletHistoryItem(key=f"e{e.id}", occurred_at=e.occurred_at, kind=e.kind, amount=e.amount,
                                       title=title, subtitle=subtitle, transaction_id=e.transaction_id))

    expenses = db.scalars(
        select(Transaction).where(Transaction.user_id == user.id, Transaction.wallet_id == w.id,
                                  Transaction.type == TxType.expense,
                                  Transaction.occurred_at >= start, Transaction.occurred_at < end)
    )
    for tx in expenses:
        cat = f"{tx.category.icon} {tx.category.name}" if tx.category else "Pengeluaran"
        items.append(WalletHistoryItem(key=f"t{tx.id}", occurred_at=tx.occurred_at, kind="expense", amount=-tx.amount,
                                       title=cat, subtitle=" · ".join(x for x in (tx.source, tx.note) if x),
                                       transaction_id=tx.id))

    for it in items:  # SQLite mengembalikan waktu tanpa zona
        if it.occurred_at.tzinfo is None:
            it.occurred_at = it.occurred_at.replace(tzinfo=dt.timezone.utc)
    items.sort(key=lambda i: i.occurred_at, reverse=True)

    opening = balances(db, user.id, before=start).get(w.id, ZERO)
    closing = balances(db, user.id, before=end).get(w.id, ZERO)
    total_in = sum((i.amount for i in items if i.amount > 0), ZERO)
    total_out = -sum((i.amount for i in items if i.amount < 0), ZERO)
    return WalletHistory(
        wallet=_out(w, balances(db, user.id), {w.id: {"in": total_in, "out": total_out}}),
        month=f"{y:04d}-{m:02d}",
        opening_balance=opening, total_in=total_in, total_out=total_out, closing_balance=closing,
        items=items,
        sources=[{"label": k, "amount": float(v)} for k, v in sorted(sources.items(), key=lambda kv: -kv[1])],
    )


__all__ = ["router", "get_owned_wallet", "WalletKind"]
