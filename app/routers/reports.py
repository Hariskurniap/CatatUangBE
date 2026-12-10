"""Ringkasan bulanan dan forecast keuangan.

Agregasi dilakukan di Python (bukan SQL) supaya pengelompokan per hari/bulan
selalu memakai zona waktu pengguna, dan tetap jalan di PostgreSQL maupun SQLite.
"""

import calendar
import datetime as dt
import math
from collections import defaultdict
from decimal import Decimal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Asset, Category, Goal, SpendGroup, Transaction, TxType, User
from ..security import get_current_user
from ..timeutil import add_months, month_bounds, to_local

router = APIRouter(prefix="/api/reports", tags=["reports"])
ZERO = Decimal(0)


def _f(v: Decimal | float | int) -> float:
    return round(float(v), 2)


def _now_local(user: User) -> dt.datetime:
    return dt.datetime.now(ZoneInfo(user.timezone))


def _fetch(db: Session, user: User, year: int, month: int) -> list[Transaction]:
    start, end = month_bounds(year, month, user.timezone)
    return list(
        db.scalars(
            select(Transaction).where(
                Transaction.user_id == user.id, Transaction.occurred_at >= start, Transaction.occurred_at < end
            )
        ).all()
    )


def _month_totals(txs: list[Transaction]) -> dict:
    t = {"income": ZERO, "expense": ZERO, "needs": ZERO, "wants": ZERO, "savings": ZERO}
    by_cat: dict[int | None, Decimal] = defaultdict(lambda: ZERO)
    for tx in txs:
        if tx.type == TxType.income:
            t["income"] += tx.amount
            continue
        t["expense"] += tx.amount
        by_cat[tx.category_id] += tx.amount
        group = tx.category.group if tx.category else None
        t[group.value if group else "wants"] += tx.amount  # tanpa kelompok dianggap keinginan
    t["consumption"] = t["needs"] + t["wants"]  # pengeluaran yang benar-benar "habis"
    t["by_cat"] = by_cat
    return t


@router.get("/summary")
def monthly_summary(
    month: str | None = Query(None, pattern=r"^\d{4}-\d{2}$", description="YYYY-MM, default bulan ini"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if month:
        year, mon = map(int, month.split("-"))
    else:
        now = _now_local(user)
        year, mon = now.year, now.month
    txs = _fetch(db, user, year, mon)
    totals = _month_totals(txs)
    cats = {c.id: c for c in db.scalars(select(Category).where(Category.user_id == user.id))}

    # Per kategori (pemasukan & pengeluaran)
    agg: dict[tuple[str, int | None], dict] = {}
    for tx in txs:
        key = (tx.type.value, tx.category_id)
        if key not in agg:
            c = cats.get(tx.category_id)
            agg[key] = {
                "category_id": tx.category_id,
                "name": c.name if c else "Tanpa kategori",
                "icon": c.icon if c else "❔",
                "type": tx.type.value,
                "group": c.group.value if c and c.group else None,
                "budget": _f(c.monthly_budget) if c and c.monthly_budget is not None else None,
                "total": ZERO,
                "count": 0,
            }
        agg[key]["total"] += tx.amount
        agg[key]["count"] += 1
    # Kategori ber-budget yang belum ada transaksinya tetap ditampilkan
    for c in cats.values():
        if c.type == TxType.expense and c.monthly_budget and ("expense", c.id) not in agg:
            agg[("expense", c.id)] = {
                "category_id": c.id, "name": c.name, "icon": c.icon, "type": "expense",
                "group": c.group.value if c.group else None, "budget": _f(c.monthly_budget),
                "total": ZERO, "count": 0,
            }
    by_category = sorted(
        ({**v, "total": _f(v["total"])} for v in agg.values()), key=lambda x: (x["type"], -x["total"])
    )

    # Per hari
    days_in_month = calendar.monthrange(year, mon)[1]
    daily = [{"day": d, "income": ZERO, "expense": ZERO} for d in range(1, days_in_month + 1)]
    for tx in txs:
        d = to_local(tx.occurred_at, user.timezone).day
        daily[d - 1][tx.type.value] += tx.amount

    income, expense = totals["income"], totals["expense"]
    return {
        "month": f"{year:04d}-{mon:02d}",
        "income": _f(income),
        "expense": _f(expense),
        "net": _f(income - expense),
        "groups": {k: _f(totals[k]) for k in ("needs", "wants", "savings")},
        "savings_rate": _f((income - totals["consumption"]) / income * 100) if income else None,
        "transaction_count": len(txs),
        "by_category": by_category,
        "daily": [{"day": d["day"], "income": _f(d["income"]), "expense": _f(d["expense"])} for d in daily],
    }


def _recommended_emergency_months(dependents: int) -> int:
    # Patokan umum perencana keuangan: lajang 3 bln, punya tanggungan 6 bln, tanggungan banyak 9 bln.
    if dependents <= 0:
        return 3
    if dependents <= 2:
        return 6
    return 9


def _months_between(a: dt.date, b: dt.date) -> int:
    """Jumlah bulan penuh dari a ke b (minimal 0)."""
    m = (b.year - a.year) * 12 + (b.month - a.month) - (1 if b.day < a.day else 0)
    return max(m, 0)


def _eta(today: dt.date, months: int) -> str:
    y, m = add_months(today.year, today.month, months)
    return dt.date(y, m, min(today.day, calendar.monthrange(y, m)[1])).isoformat()


@router.get("/forecast")
def forecast(
    months: int = Query(3, ge=1, le=12, description="Jumlah bulan terakhir (yang sudah selesai) sebagai dasar rata-rata"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    now = _now_local(user)
    today = now.date()

    # 1) Rata-rata dari bulan-bulan sebelumnya yang punya data
    history = []
    for i in range(months, 0, -1):
        y, m = add_months(now.year, now.month, -i)
        t = _month_totals(_fetch(db, user, y, m))
        t["month"] = f"{y:04d}-{m:02d}"
        history.append(t)
    basis_months = [h for h in history if h["income"] or h["expense"]]
    basis = "history"
    if not basis_months:  # pengguna baru: pakai bulan berjalan sebagai perkiraan awal
        t = _month_totals(_fetch(db, user, now.year, now.month))
        t["month"] = f"{now.year:04d}-{now.month:02d}"
        basis_months, basis = [t], "current_month"
    n = Decimal(len(basis_months))

    def avg(key: str) -> Decimal:
        return sum((h[key] for h in basis_months), ZERO) / n

    avg_income, avg_expense = avg("income"), avg("expense")
    avg_needs, avg_wants, avg_savings = avg("needs"), avg("wants"), avg("savings")
    avg_consumption = avg_needs + avg_wants
    saving_capacity = avg_income - avg_consumption

    # 2) Proyeksi pengeluaran per kategori bulan depan
    cats = {c.id: c for c in db.scalars(select(Category).where(Category.user_id == user.id))}
    cat_avg: dict[int | None, Decimal] = defaultdict(lambda: ZERO)
    for h in basis_months:
        for cid, amt in h["by_cat"].items():
            cat_avg[cid] += amt / n
    for c in cats.values():
        if c.type == TxType.expense and c.monthly_budget:
            cat_avg.setdefault(c.id, ZERO)
    projection = []
    for cid, amt in cat_avg.items():
        c = cats.get(cid)
        budget = c.monthly_budget if c else None
        projection.append({
            "category_id": cid,
            "name": c.name if c else "Tanpa kategori",
            "icon": c.icon if c else "❔",
            "group": c.group.value if c and c.group else None,
            "average": _f(amt),
            "budget": _f(budget) if budget is not None else None,
            "over_budget": bool(budget is not None and amt > budget),
        })
    projection.sort(key=lambda x: -x["average"])

    # 3) Aset & dana darurat
    assets = list(db.scalars(select(Asset).where(Asset.user_id == user.id)))
    total_assets = sum((a.value for a in assets), ZERO)
    liquid = sum((a.value for a in assets if a.is_liquid), ZERO)
    flagged = [a for a in assets if a.is_emergency_fund]
    ef_current = sum((a.value for a in flagged), ZERO) if flagged else liquid
    essential = avg_needs if avg_needs > 0 else avg_consumption
    ef_target = essential * user.emergency_months
    ef_gap = max(ef_target - ef_current, ZERO)

    # 4) Alokasi potensi tabungan: dana darurat dulu (maks 50%), sisanya ke tujuan
    to_emergency = to_goals = ZERO
    if saving_capacity > 0:
        to_emergency = min(ef_gap, saving_capacity / 2) if ef_gap > 0 else ZERO
        to_goals = saving_capacity - to_emergency

    # 5) Estimasi tujuan
    goals = list(db.scalars(select(Goal).where(Goal.user_id == user.id).order_by(Goal.priority, Goal.id)))
    open_goals = [g for g in goals if g.saved_amount < g.target_amount]
    fixed = sum((g.monthly_contribution for g in open_goals if g.monthly_contribution), ZERO)
    flexible = [g for g in open_goals if not g.monthly_contribution]
    share = max(to_goals - fixed, ZERO) / len(flexible) if flexible else ZERO
    goal_plans = []
    for g in goals:
        remaining = max(g.target_amount - g.saved_amount, ZERO)
        contribution = g.monthly_contribution or (share if g in flexible else ZERO)
        months_needed = 0 if remaining == 0 else (math.ceil(remaining / contribution) if contribution > 0 else None)
        plan = {
            "goal_id": g.id,
            "name": g.name,
            "target_amount": _f(g.target_amount),
            "saved_amount": _f(g.saved_amount),
            "remaining": _f(remaining),
            "progress_pct": _f(min(g.saved_amount / g.target_amount * 100, Decimal(100))),
            "monthly_contribution": _f(contribution),
            "contribution_source": "fixed" if g.monthly_contribution else "auto",
            "months_needed": months_needed,
            "eta": _eta(today, months_needed) if months_needed is not None else None,
            "target_date": g.target_date.isoformat() if g.target_date else None,
            "required_monthly": None,
            "on_track": None,
        }
        if g.target_date and remaining > 0:
            months_left = max(_months_between(today, g.target_date), 1)
            required = remaining / months_left
            plan["required_monthly"] = _f(required)
            plan["on_track"] = bool(contribution >= required)
        goal_plans.append(plan)

    # 6) Cek 50/30/20 (dibanding pemasukan)
    rule = None
    if avg_income > 0:
        rule = {
            "needs_pct": _f(avg_needs / avg_income * 100),
            "wants_pct": _f(avg_wants / avg_income * 100),
            "savings_pct": _f(max(saving_capacity, ZERO) / avg_income * 100),
        }

    # 7) Insight sederhana dalam bahasa sehari-hari
    insights: list[str] = []
    if basis == "current_month":
        insights.append("Perkiraan masih berdasarkan bulan berjalan. Akurasi meningkat setelah 1–3 bulan pencatatan rutin.")
    if avg_income == 0:
        insights.append("Belum ada pemasukan tercatat. Catat gaji/penghasilan agar forecast bisa dihitung.")
    elif saving_capacity <= 0:
        insights.append("Pengeluaran rata-rata lebih besar dari pemasukan. Prioritaskan memangkas pos 'keinginan'.")
    if rule and rule["needs_pct"] > 50:
        insights.append(f"Kebutuhan pokok memakan {rule['needs_pct']:.0f}% pemasukan (patokan ≤50%).")
    if rule and rule["wants_pct"] > 30:
        insights.append(f"Pengeluaran keinginan {rule['wants_pct']:.0f}% pemasukan (patokan ≤30%).")
    if rule and rule["savings_pct"] >= 20:
        insights.append(f"Mantap! Potensi tabunganmu {rule['savings_pct']:.0f}% dari pemasukan.")
    if ef_target > 0 and ef_gap > 0:
        insights.append(
            f"Dana darurat baru {_f(ef_current / essential if essential else 0):.1f} dari target {user.emergency_months} bulan."
        )
    elif ef_target > 0:
        insights.append("Dana darurat sudah mencapai target. Potensi tabungan bisa difokuskan ke tujuan.")
    over = [p["name"] for p in projection if p["over_budget"]]
    if over:
        insights.append("Rata-rata melebihi budget: " + ", ".join(over[:3]) + ("…" if len(over) > 3 else ""))

    return {
        "basis": basis,
        "basis_months": [h["month"] for h in basis_months],
        "average": {
            "income": _f(avg_income),
            "expense": _f(avg_expense),
            "consumption": _f(avg_consumption),
            "needs": _f(avg_needs),
            "wants": _f(avg_wants),
            "savings_transfer": _f(avg_savings),
        },
        "saving_capacity": _f(saving_capacity),
        "projection": projection,
        "budget_total": _f(sum((c.monthly_budget for c in cats.values() if c.monthly_budget), ZERO)),
        "assets": {"total": _f(total_assets), "liquid": _f(liquid), "count": len(assets)},
        "emergency_fund": {
            "essential_monthly": _f(essential),
            "target_months": user.emergency_months,
            "recommended_months": _recommended_emergency_months(user.dependents),
            "target": _f(ef_target),
            "current": _f(ef_current),
            "source": "flagged" if flagged else "liquid_assets",
            "gap": _f(ef_gap),
            "coverage_months": _f(ef_current / essential) if essential > 0 else None,
            "monthly_allocation": _f(to_emergency),
            "months_to_target": (math.ceil(ef_gap / to_emergency) if to_emergency > 0 else None) if ef_gap > 0 else 0,
        },
        "allocation": {"emergency": _f(to_emergency), "goals": _f(to_goals)},
        "rule_50_30_20": rule,
        "goals": goal_plans,
        "insights": insights,
    }
