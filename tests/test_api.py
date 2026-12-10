"""Test end-to-end. Database dibuat lewat migrasi Alembic (sama seperti produksi).

Default memakai SQLite sementara:
    .venv\\Scripts\\python -m pytest -q
Uji di PostgreSQL (pakai database KHUSUS test, bukan database utama):
    $env:TEST_DATABASE_URL="postgresql+psycopg://catatuang:...@localhost:5432/catatuang_test"; python -m pytest -q
"""

import datetime as dt
import os
import tempfile
import uuid

def _test_db_url() -> str | None:
    """TEST_DATABASE_URL dari environment, atau dari backend/.env (diisi oleh setup_postgres.ps1)."""
    if os.environ.get("TEST_DATABASE_URL"):
        return os.environ["TEST_DATABASE_URL"]
    env = os.path.join(os.path.dirname(__file__), "..", ".env")
    if os.path.exists(env):
        for line in open(env, encoding="utf-8"):
            if line.startswith("TEST_DATABASE_URL="):
                return line.split("=", 1)[1].strip() or None
    return None


_db = os.path.join(tempfile.mkdtemp(), "test.db")
os.environ["DATABASE_URL"] = _test_db_url() or f"sqlite:///{_db}"
os.environ["AUTO_MIGRATE"] = "true"
os.environ["JWT_SECRET"] = "test-secret-that-is-long-enough-for-hs256"
os.environ["GOOGLE_CLIENT_IDS"] = "test-client-id"

import pytest  # noqa: E402
from alembic.autogenerate import compare_metadata  # noqa: E402
from alembic.migration import MigrationContext  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.database import Base, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.routers import auth as auth_router  # noqa: E402
from app.timeutil import add_months  # noqa: E402

_started = TestClient(app)
_started.__enter__()  # menjalankan lifespan -> migrasi otomatis


def _email(prefix="user"):
    return f"{prefix}-{uuid.uuid4().hex[:8]}@example.com"


def _client(email=None, password="rahasia123"):
    c = TestClient(app)
    r = c.post("/api/auth/register", json={"name": "Budi", "email": email or _email(), "password": password})
    assert r.status_code == 201, r.text
    c.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
    return c


def test_migrations_match_models():
    """Gagal jika model diubah tanpa membuat file migrasi baru."""
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata)
    assert diff == [], f"Model dan migrasi tidak sama, buat migrasi baru: {diff}"


def test_email_password_auth():
    c = TestClient(app)
    email = _email("Siti")
    r = c.post("/api/auth/register", json={"name": "Siti", "email": email, "password": "rahasia123"})
    assert r.status_code == 201 and r.json()["user"]["has_password"] is True
    assert r.json()["user"]["email"] == email.lower()

    # duplikat (beda huruf besar/kecil tetap dianggap sama)
    assert c.post("/api/auth/register", json={"name": "X", "email": email.upper(), "password": "rahasia123"}).status_code == 409
    # password lemah
    assert c.post("/api/auth/register", json={"name": "X", "email": _email(), "password": "12345678"}).status_code == 422
    assert c.post("/api/auth/register", json={"name": "X", "email": _email(), "password": "abc1"}).status_code == 422
    assert c.post("/api/auth/register", json={"name": "X", "email": "bukan-email", "password": "rahasia123"}).status_code == 422

    assert c.post("/api/auth/login", json={"email": email, "password": "salah123"}).status_code == 401
    assert c.post("/api/auth/login", json={"email": _email(), "password": "rahasia123"}).status_code == 401
    r = c.post("/api/auth/login", json={"email": email.upper(), "password": "rahasia123"})
    assert r.status_code == 200
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}

    assert c.post("/api/auth/password", headers=h, json={"current_password": "keliru99", "new_password": "baru12345"}).status_code == 400
    assert c.post("/api/auth/password", headers=h, json={"current_password": "rahasia123", "new_password": "baru12345"}).status_code == 200
    assert c.post("/api/auth/login", json={"email": email, "password": "baru12345"}).status_code == 200


def test_google_login_links_existing_account(monkeypatch):
    email = _email("andi")
    c = _client(email=email)
    cats_before = len(c.get("/api/categories").json())

    sub = uuid.uuid4().hex
    fake = {"sub": sub, "email": email, "email_verified": True, "name": "Andi", "picture": "https://x/p.png"}
    monkeypatch.setattr(auth_router.id_token, "verify_oauth2_token", lambda *a, **k: fake)
    r = TestClient(app).post("/api/auth/google", json={"credential": "dummy"})
    assert r.status_code == 200, r.text
    u = r.json()["user"]
    assert u["has_google"] is True
    # email manual belum terverifikasi -> password lama dihapus (cegah pengambilalihan akun)
    assert u["has_password"] is False
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert len(TestClient(app).get("/api/categories", headers=h).json()) == cats_before  # akun yang sama
    r = TestClient(app).post("/api/auth/login", json={"email": email, "password": "rahasia123"})
    assert r.status_code == 401 and "Google" in r.json()["detail"]

    # user Google bisa membuat password -> sekarang punya 2 cara login
    assert TestClient(app).post("/api/auth/password", headers=h, json={"new_password": "baru12345"}).status_code == 200
    assert TestClient(app).post("/api/auth/login", json={"email": email, "password": "baru12345"}).status_code == 200

    # login Google kedua kali tidak membuat akun baru
    r2 = TestClient(app).post("/api/auth/google", json={"credential": "dummy"})
    assert r2.json()["user"]["id"] == u["id"]


def test_flow():
    c = _client()
    assert c.get("/api/transactions").status_code == 200
    assert TestClient(app).get("/api/auth/me").status_code == 401

    cats = c.get("/api/categories").json()
    gaji = next(x for x in cats if x["name"] == "Gaji")
    makan = next(x for x in cats if x["name"] == "Makan & Minum")
    jajan = next(x for x in cats if x["name"] == "Jajan & Ngopi")

    # kategori salah jenis ditolak
    now = dt.datetime.now().replace(microsecond=0)
    bad = c.post("/api/transactions", json={"type": "income", "amount": 1, "category_id": makan["id"],
                                             "occurred_at": now.isoformat()})
    assert bad.status_code == 422

    # data 3 bulan terakhir: gaji 8jt, makan 2jt, jajan 1jt per bulan
    for i in (1, 2, 3):
        y, m = add_months(now.year, now.month, -i)
        when = dt.datetime(y, m, 5, 9, 30).isoformat()
        for typ, cat, amt in (("income", gaji, 8_000_000), ("expense", makan, 2_000_000), ("expense", jajan, 1_000_000)):
            r = c.post("/api/transactions", json={"type": typ, "amount": amt, "category_id": cat["id"],
                                                  "source": "PT Maju" if typ == "income" else "Warung",
                                                  "occurred_at": when})
            assert r.status_code == 201, r.text

    # budget jajan 500rb -> akan over budget
    r = c.put(f"/api/categories/{jajan['id']}", json={**jajan, "monthly_budget": 500_000})
    assert r.status_code == 200 and r.json()["monthly_budget"] == 500_000

    c.post("/api/assets", json={"name": "Tabungan BCA", "kind": "bank", "value": 4_000_000, "is_emergency_fund": True})
    c.post("/api/assets", json={"name": "Motor", "kind": "vehicle", "value": 15_000_000, "is_liquid": False})
    g = c.post("/api/goals", json={"name": "DP Rumah", "target_amount": 30_000_000, "saved_amount": 0}).json()

    y, m = add_months(now.year, now.month, -1)
    s = c.get(f"/api/reports/summary?month={y:04d}-{m:02d}").json()
    assert s["income"] == 8_000_000 and s["expense"] == 3_000_000 and s["net"] == 5_000_000
    assert s["daily"][4]["expense"] == 3_000_000

    f = c.get("/api/reports/forecast").json()
    assert f["basis"] == "history" and len(f["basis_months"]) == 3
    assert f["average"]["income"] == 8_000_000
    assert f["saving_capacity"] == 5_000_000
    ef = f["emergency_fund"]
    assert ef["essential_monthly"] == 2_000_000 and ef["target"] == 12_000_000  # 6 bulan x kebutuhan
    assert ef["gap"] == 8_000_000 and ef["monthly_allocation"] == 2_500_000 and ef["months_to_target"] == 4
    plan = next(p for p in f["goals"] if p["goal_id"] == g["id"])
    assert plan["monthly_contribution"] == 2_500_000 and plan["months_needed"] == 12
    assert any(p["name"] == "Jajan & Ngopi" and p["over_budget"] for p in f["projection"])
    assert f["rule_50_30_20"]["needs_pct"] == 25.0

    # filter rentang tanggal
    start = dt.datetime(y, m, 1).isoformat()
    lst = c.get("/api/transactions", params={"start": start, "type": "expense"}).json()
    assert lst["total"] == 2


def test_wallets_allocation_expense_and_rollover():
    """Skenario: gaji dibagi ke dompet, belanja memotong dompet, sisa akhir bulan pindah ke Rollover."""
    c = _client()
    ov = c.get("/api/wallets").json()
    w = {x["name"]: x for x in ov["wallets"]}
    assert {"Belanja Harian", "Tagihan & Listrik", "Transportasi", "Tabungan", "Rollover (Sisa Bulanan)"} <= set(w)
    belanja, tagihan, transport, tabungan, rollover = (
        w["Belanja Harian"]["id"], w["Tagihan & Listrik"]["id"], w["Transportasi"]["id"],
        w["Tabungan"]["id"], w["Rollover (Sisa Bulanan)"]["id"])
    assert w["Rollover (Sisa Bulanan)"]["is_system"] is True

    cats = {x["name"]: x["id"] for x in c.get("/api/categories").json()}
    now = dt.datetime.now()
    y1, m1 = add_months(now.year, now.month, -1)
    y2, m2 = add_months(now.year, now.month, -2)

    def income(amount, when, allocs, expect=201):
        r = c.post("/api/transactions", json={"type": "income", "amount": amount, "category_id": cats["Gaji"],
                                              "source": "PT Maju", "occurred_at": when, "allocations": allocs})
        assert r.status_code == expect, r.text
        return r.json()

    def expense(amount, when, wallet, expect=201, **extra):
        r = c.post("/api/transactions", json={"type": "expense", "amount": amount, "category_id": cats["Makan & Minum"],
                                              "occurred_at": when, "wallet_id": wallet, **extra})
        assert r.status_code == expect, r.text
        return r.json()

    # --- validasi ---
    when1 = dt.datetime(y1, m1, 1, 9).isoformat()
    income(1_000_000, when1, [{"wallet_id": belanja, "amount": 2_000_000}], expect=422)  # melebihi pemasukan
    income(1_000_000, when1, [{"wallet_id": rollover, "amount": 100}], expect=422)  # rollover tidak boleh diisi manual
    income(1_000_000, when1, [{"wallet_id": belanja, "amount": 1}, {"wallet_id": belanja, "amount": 1}], expect=422)
    expense(10_000, when1, belanja, expect=422, allocations=[{"wallet_id": belanja, "amount": 1}])

    # --- 2 bulan lalu: transport diisi 500rb, terpakai 200rb ---
    income(500_000, dt.datetime(y2, m2, 3, 9).isoformat(), [{"wallet_id": transport, "amount": 500_000}])
    expense(200_000, dt.datetime(y2, m2, 10, 8).isoformat(), transport)

    # --- bulan lalu: gaji 10jt -> belanja 3jt, listrik 1jt, nabung 2jt (4jt tidak dibagi) ---
    gaji = income(10_000_000, when1, [{"wallet_id": belanja, "amount": 3_000_000},
                                       {"wallet_id": tagihan, "amount": 1_000_000},
                                       {"wallet_id": tabungan, "amount": 2_000_000}])
    assert len(gaji["allocations"]) == 3 and gaji["allocations"][0]["wallet"]["name"] == "Belanja Harian"
    exp = expense(2_600_000, dt.datetime(y1, m1, 15, 12).isoformat(), belanja)
    assert exp["wallet"]["name"] == "Belanja Harian"
    expense(900_000, dt.datetime(y1, m1, 20, 12).isoformat(), tagihan)

    # --- buka daftar dompet: rollover otomatis untuk 2 bulan yang sudah lewat ---
    ov = c.get("/api/wallets").json()
    assert ov["rolled_over"] == 3  # transport (2 bln lalu), belanja & tagihan (bulan lalu)
    w = {x["id"]: x for x in ov["wallets"]}
    assert w[rollover]["balance"] == 300_000 + 400_000 + 100_000
    assert w[belanja]["balance"] == 0 and w[tagihan]["balance"] == 0 and w[transport]["balance"] == 0
    assert w[tabungan]["balance"] == 2_000_000  # tabungan tidak di-rollover
    assert c.get("/api/wallets").json()["rolled_over"] == 0  # tidak dobel

    # --- penjelasan isi dompet rollover ---
    hist = c.get(f"/api/wallets/{rollover}/history").json()  # bulan ini: berisi sisa bulan lalu
    titles = [i["title"] for i in hist["items"]]
    assert any("Belanja Harian" in t for t in titles) and any("Tagihan & Listrik" in t for t in titles)
    assert {s["label"] for s in hist["sources"]} >= {"Sisa 🛒 Belanja Harian", "Sisa 💡 Tagihan & Listrik"}
    assert hist["opening_balance"] == 300_000 and hist["closing_balance"] == 800_000

    hb = c.get(f"/api/wallets/{belanja}/history", params={"month": f"{y1:04d}-{m1:02d}"}).json()
    assert hb["opening_balance"] == 0 and hb["total_in"] == 3_000_000
    assert hb["total_out"] == 3_000_000 and hb["closing_balance"] == 0  # 2,6jt belanja + 400rb rollover
    assert {i["kind"] for i in hb["items"]} == {"allocation", "expense", "rollover_out"}

    # --- pemasukan bulan ini yang belum dibagi ---
    income(5_000_000, now.isoformat(), [{"wallet_id": belanja, "amount": 1_000_000}])
    ov = c.get("/api/wallets").json()
    assert ov["income_this_month"] == 5_000_000 and ov["unallocated_this_month"] == 4_000_000

    # --- pindah saldo rollover -> tabungan ---
    assert c.post("/api/wallets/transfer", json={"from_wallet_id": rollover, "to_wallet_id": tabungan,
                                                 "amount": 300_000, "note": "nabung sisa"}).status_code == 201
    assert c.post("/api/wallets/transfer", json={"from_wallet_id": rollover, "to_wallet_id": tabungan,
                                                 "amount": 9_000_000}).status_code == 422
    w = {x["id"]: x for x in c.get("/api/wallets").json()["wallets"]}
    assert w[rollover]["balance"] == 500_000 and w[tabungan]["balance"] == 2_300_000

    # --- hapus dompet bersaldo ditolak, dompet sistem tidak bisa dihapus ---
    assert c.delete(f"/api/wallets/{tabungan}").status_code == 409
    assert c.delete(f"/api/wallets/{rollover}").status_code == 409

    # --- ubah pembagian pemasukan & hapus pemasukan ---
    body = {"type": "income", "amount": 10_000_000, "category_id": cats["Gaji"], "source": "PT Maju",
            "occurred_at": when1, "allocations": [{"wallet_id": tabungan, "amount": 2_500_000}]}
    r = c.put(f"/api/transactions/{gaji['id']}", json=body)
    assert r.status_code == 200 and [a["amount"] for a in r.json()["allocations"]] == [2_500_000]
    c.delete(f"/api/transactions/{gaji['id']}")
    w = {x["id"]: x for x in c.get("/api/wallets").json()["wallets"]}
    assert w[tabungan]["balance"] == 300_000  # alokasi ikut terhapus, pindahan rollover tetap

    # --- dompet milik orang lain tidak bisa dipakai ---
    other = _client()
    r = other.post("/api/transactions", json={"type": "expense", "amount": 1000, "occurred_at": now.isoformat(),
                                              "wallet_id": belanja})
    assert r.status_code == 404
