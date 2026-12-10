"""Logika dompet (budget amplop).

Saldo dompet = Σ WalletEntry.amount (alokasi, rollover, pindah saldo) − Σ pengeluaran yang dibayar dari dompet itu.
Pengeluaran tidak disalin ke buku mutasi, sehingga mengubah/menghapus pengeluaran langsung tercermin di saldo.
"""

import datetime as dt
from collections import defaultdict
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .models import EntryKind, Transaction, TxType, User, Wallet, WalletEntry, WalletKind
from .timeutil import add_months, month_bounds, to_local

ZERO = Decimal(0)
BULAN = ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli",
         "Agustus", "September", "Oktober", "November", "Desember"]

DEFAULT_WALLETS = [
    ("Belanja Harian", "🛒", "Makan, belanja dapur, kebutuhan sehari-hari", WalletKind.spending),
    ("Tagihan & Listrik", "💡", "Listrik, air, internet, pulsa, cicilan", WalletKind.spending),
    ("Transportasi", "🛵", "Bensin, ojek online, parkir, servis", WalletKind.spending),
    ("Tabungan", "🏦", "Disisihkan untuk tujuan & masa depan", WalletKind.saving),
    ("Dana Darurat", "🛟", "Hanya dipakai saat darurat", WalletKind.saving),
]
ROLLOVER_NAME, ROLLOVER_ICON = "Rollover (Sisa Bulanan)", "🔁"
ROLLOVER_DESC = "Menampung sisa saldo dompet pengeluaran setiap akhir bulan"


def period_label(period: str) -> str:
    y, m = map(int, period.split("-"))
    return f"{BULAN[m - 1]} {y}"


def ensure_wallets(db: Session, user: User) -> Wallet:
    """Pastikan dompet rollover ada. Pengguna yang belum punya dompet sama sekali mendapat dompet bawaan."""
    rw = db.scalar(select(Wallet).where(Wallet.user_id == user.id, Wallet.kind == WalletKind.rollover.value))
    if rw:
        return rw
    has_any = db.scalar(select(func.count()).select_from(Wallet).where(Wallet.user_id == user.id))
    if not has_any:
        for i, (name, icon, desc, kind) in enumerate(DEFAULT_WALLETS):
            db.add(Wallet(user_id=user.id, name=name, icon=icon, description=desc, kind=kind.value, sort_order=i))
    rw = Wallet(user_id=user.id, name=ROLLOVER_NAME, icon=ROLLOVER_ICON, description=ROLLOVER_DESC,
                kind=WalletKind.rollover.value, sort_order=999)
    db.add(rw)
    db.flush()
    return rw


def balances(db: Session, user_id: int, before: dt.datetime | None = None) -> dict[int, Decimal]:
    """Saldo setiap dompet (opsional: per waktu tertentu, eksklusif)."""
    q_in = select(WalletEntry.wallet_id, func.sum(WalletEntry.amount)).where(WalletEntry.user_id == user_id)
    q_out = select(Transaction.wallet_id, func.sum(Transaction.amount)).where(
        Transaction.user_id == user_id, Transaction.type == TxType.expense, Transaction.wallet_id.is_not(None)
    )
    if before is not None:
        q_in = q_in.where(WalletEntry.occurred_at < before)
        q_out = q_out.where(Transaction.occurred_at < before)
    result: dict[int, Decimal] = defaultdict(lambda: ZERO)
    for wid, total in db.execute(q_in.group_by(WalletEntry.wallet_id)):
        result[wid] += total or ZERO
    for wid, total in db.execute(q_out.group_by(Transaction.wallet_id)):
        result[wid] -= total or ZERO
    return result


def month_flows(db: Session, user_id: int, start: dt.datetime, end: dt.datetime) -> dict[int, dict[str, Decimal]]:
    """Uang masuk & keluar per dompet dalam rentang waktu."""
    flows: dict[int, dict[str, Decimal]] = defaultdict(lambda: {"in": ZERO, "out": ZERO})
    rows = db.execute(
        select(WalletEntry.wallet_id, WalletEntry.amount).where(
            WalletEntry.user_id == user_id, WalletEntry.occurred_at >= start, WalletEntry.occurred_at < end
        )
    )
    for wid, amount in rows:
        if amount >= 0:
            flows[wid]["in"] += amount
        else:
            flows[wid]["out"] -= amount
    rows = db.execute(
        select(Transaction.wallet_id, func.sum(Transaction.amount))
        .where(Transaction.user_id == user_id, Transaction.type == TxType.expense,
               Transaction.wallet_id.is_not(None), Transaction.occurred_at >= start, Transaction.occurred_at < end)
        .group_by(Transaction.wallet_id)
    )
    for wid, total in rows:
        flows[wid]["out"] += total or ZERO
    return flows


def run_rollovers(db: Session, user: User) -> int:
    """Tutup bulan-bulan yang sudah lewat: sisa saldo positif dompet jenis 'spending' dipindah ke dompet rollover.

    Dipanggil setiap kali daftar dompet dibuka (tidak butuh cron). Aman dipanggil berulang:
    bulan yang sudah diproses dilewati, dan constraint unik mencegah rollover ganda.
    Mengembalikan jumlah dompet yang di-rollover.
    """
    rw = ensure_wallets(db, user)
    tz = user.timezone
    now = dt.datetime.now(ZoneInfo(tz))

    first_entry = db.scalar(select(func.min(WalletEntry.occurred_at)).where(WalletEntry.user_id == user.id))
    first_tx = db.scalar(
        select(func.min(Transaction.occurred_at)).where(Transaction.user_id == user.id, Transaction.wallet_id.is_not(None))
    )
    firsts = [to_local(x, tz) for x in (first_entry, first_tx) if x is not None]
    if not firsts:
        return 0
    first = min(firsts)
    y, m = first.year, first.month

    # Lanjutkan dari bulan setelah rollover terakhir (bulan lama tidak perlu dihitung ulang).
    last_period = db.scalar(
        select(func.max(WalletEntry.period)).where(
            WalletEntry.user_id == user.id, WalletEntry.kind == EntryKind.rollover_out.value
        )
    )
    if last_period:
        ly, lm = add_months(*map(int, last_period.split("-")), 1)
        if (ly, lm) > (y, m):
            y, m = ly, lm

    spending = list(db.scalars(select(Wallet).where(Wallet.user_id == user.id, Wallet.kind == WalletKind.spending.value)))
    moved = 0
    while (y, m) < (now.year, now.month):
        period = f"{y:04d}-{m:02d}"
        _, end = month_bounds(y, m, tz)
        bal = balances(db, user.id, before=end)
        label = period_label(period)
        for w in spending:
            leftover = bal.get(w.id, ZERO)
            if leftover <= 0:
                continue
            try:
                with db.begin_nested():
                    db.add(WalletEntry(
                        user_id=user.id, wallet_id=w.id, kind=EntryKind.rollover_out.value, amount=-leftover,
                        counterpart_wallet_id=rw.id, period=period, occurred_at=end - dt.timedelta(seconds=1),
                        note=f"Sisa {label} dipindah ke {rw.name}",
                    ))
                    db.add(WalletEntry(
                        user_id=user.id, wallet_id=rw.id, kind=EntryKind.rollover_in.value, amount=leftover,
                        counterpart_wallet_id=w.id, period=period, occurred_at=end,
                        note=f"Sisa dompet {w.name} bulan {label}",
                    ))
                moved += 1
            except IntegrityError:
                pass  # sudah diproses oleh request lain yang berjalan bersamaan
        y, m = add_months(y, m, 1)
    db.flush()
    return moved
