"""Tes keamanan: data setiap akun terisolasi, dan token palsu/kedaluwarsa ditolak.

Skenario: Budi (A) membuat semua jenis data. Siti (B) mencoba melihat, mengubah, menghapus,
dan "meminjam" data Budi lewat ID. Semuanya harus gagal, dan data Budi harus tetap utuh.
"""

import datetime as dt
import re

import jwt
import pytest
from fastapi.testclient import TestClient

from test_api import _client, app  # noqa: F401  (memakai setup database yang sama)

from app.config import settings

PUBLIC = {"/api/health", "/api/auth/register", "/api/auth/login", "/api/auth/google"}


def _seed(c):
    """Buat satu data untuk setiap jenis; kembalikan id-nya."""
    cats = c.get("/api/categories").json()
    gaji = next(x for x in cats if x["name"] == "Gaji")
    makan = next(x for x in cats if x["name"] == "Makan & Minum")
    wallets = c.get("/api/wallets").json()["wallets"]
    belanja = next(w for w in wallets if w["name"] == "Belanja Harian")
    tabungan = next(w for w in wallets if w["name"] == "Tabungan")
    now = dt.datetime.now().isoformat()
    income = c.post("/api/transactions", json={
        "type": "income", "amount": 9_999_000, "category_id": gaji["id"], "source": "RAHASIA-BUDI",
        "occurred_at": now, "allocations": [{"wallet_id": belanja["id"], "amount": 1_000_000}]}).json()
    expense = c.post("/api/transactions", json={
        "type": "expense", "amount": 123_000, "category_id": makan["id"], "source": "RAHASIA-BUDI",
        "occurred_at": now, "wallet_id": belanja["id"]}).json()
    asset = c.post("/api/assets", json={"name": "RAHASIA-BUDI", "kind": "bank", "value": 50_000_000}).json()
    goal = c.post("/api/goals", json={"name": "RAHASIA-BUDI", "target_amount": 100_000_000}).json()
    return {"cat": makan["id"], "cat_income": gaji["id"], "income": income["id"], "expense": expense["id"],
            "asset": asset["id"], "goal": goal["id"], "wallet": belanja["id"], "wallet2": tabungan["id"]}


def test_every_api_endpoint_requires_login():
    """Semua endpoint /api (kecuali daftar/masuk/health) menolak permintaan tanpa token."""
    anon = TestClient(app)
    checked = 0
    for path, ops in app.openapi()["paths"].items():
        if not path.startswith("/api") or path in PUBLIC:
            continue
        url = re.sub(r"\{[^}]+\}", "1", path)  # parameter path diganti angka
        for method in ops:
            r = anon.request(method.upper(), url, json={})
            assert r.status_code == 401, f"{method} {path} bisa diakses tanpa login ({r.status_code})"
            checked += 1
    assert checked >= 20


def test_other_user_cannot_read_or_modify_data():
    budi, siti = _client(), _client()
    ids = _seed(budi)

    # --- 1. Daftar milik Siti tidak memuat apa pun milik Budi ---
    for path in ("/api/transactions", "/api/categories", "/api/assets", "/api/goals", "/api/wallets",
                 "/api/reports/summary", "/api/reports/forecast"):
        r = siti.get(path)
        assert r.status_code == 200
        assert "RAHASIA-BUDI" not in r.text, f"data Budi bocor di {path}"
    assert siti.get("/api/transactions").json()["total"] == 0
    assert siti.get("/api/reports/summary").json()["income"] == 0
    siti_wallet_ids = {w["id"] for w in siti.get("/api/wallets").json()["wallets"]}
    assert ids["wallet"] not in siti_wallet_ids

    # Filter dengan id kategori Budi tidak membuka transaksi Budi
    assert siti.get("/api/transactions", params={"category_id": ids["cat"]}).json()["total"] == 0

    # --- 2. Akses langsung lewat ID milik Budi -> 404 (tidak membocorkan bahwa datanya ada) ---
    assert siti.get(f"/api/wallets/{ids['wallet']}/history").status_code == 404
    attempts = [
        ("PUT", f"/api/transactions/{ids['expense']}",
         {"type": "expense", "amount": 1, "occurred_at": dt.datetime.now().isoformat()}),
        ("DELETE", f"/api/transactions/{ids['income']}", None),
        ("PUT", f"/api/categories/{ids['cat']}", {"name": "diretas", "type": "expense"}),
        ("DELETE", f"/api/categories/{ids['cat']}", None),
        ("PUT", f"/api/assets/{ids['asset']}", {"name": "diretas", "value": 0}),
        ("DELETE", f"/api/assets/{ids['asset']}", None),
        ("PUT", f"/api/goals/{ids['goal']}", {"name": "diretas", "target_amount": 1}),
        ("DELETE", f"/api/goals/{ids['goal']}", None),
        ("PUT", f"/api/wallets/{ids['wallet']}", {"name": "diretas"}),
        ("DELETE", f"/api/wallets/{ids['wallet']}", None),
    ]
    for method, url, body in attempts:
        r = siti.request(method, url, json=body)
        assert r.status_code == 404, f"{method} {url} -> {r.status_code}"

    # --- 3. Siti tidak bisa memakai/menguras dompet atau kategori Budi dari data miliknya sendiri ---
    now = dt.datetime.now().isoformat()
    own_wallet = next(iter(siti_wallet_ids))
    bad = [
        {"type": "expense", "amount": 1, "occurred_at": now, "wallet_id": ids["wallet"]},  # bayar pakai dompet Budi
        {"type": "expense", "amount": 1, "occurred_at": now, "category_id": ids["cat"]},  # kategori Budi
        {"type": "income", "amount": 5, "occurred_at": now,  # isi dompet Budi
         "allocations": [{"wallet_id": ids["wallet"], "amount": 5}]},
    ]
    for body in bad:
        assert siti.post("/api/transactions", json=body).status_code == 404, body
    for src, dst in ((ids["wallet"], own_wallet), (own_wallet, ids["wallet"])):  # pindah saldo dari/ke dompet Budi
        r = siti.post("/api/wallets/transfer", json={"from_wallet_id": src, "to_wallet_id": dst, "amount": 1})
        assert r.status_code == 404

    # --- 4. Field user_id di body diabaikan (tidak bisa menulis atas nama orang lain) ---
    budi_id = budi.get("/api/auth/me").json()["id"]
    r = siti.post("/api/assets", json={"name": "titipan", "value": 1, "user_id": budi_id})
    assert r.status_code == 201
    assert all(a["name"] != "titipan" for a in budi.get("/api/assets").json())

    # --- 5. Data Budi tetap utuh ---
    txs = budi.get("/api/transactions").json()
    assert txs["total"] == 2 and all(t["source"] == "RAHASIA-BUDI" for t in txs["items"])
    assert any(a["name"] == "RAHASIA-BUDI" for a in budi.get("/api/assets").json())
    assert any(g["name"] == "RAHASIA-BUDI" for g in budi.get("/api/goals").json())
    w = {x["id"]: x for x in budi.get("/api/wallets").json()["wallets"]}
    assert w[ids["wallet"]]["name"] == "Belanja Harian" and w[ids["wallet"]]["balance"] == 1_000_000 - 123_000


def _token(sub, secret=None, exp_delta=dt.timedelta(days=1)):
    now = dt.datetime.now(dt.timezone.utc)
    return jwt.encode({"sub": str(sub), "iat": now, "exp": now + exp_delta}, secret or settings.jwt_secret,
                      algorithm="HS256")


@pytest.mark.parametrize("case", ["wrong_secret", "expired", "unknown_user", "garbage", "alg_none"])
def test_forged_or_invalid_tokens_rejected(case):
    budi = _client()
    budi_id = budi.get("/api/auth/me").json()["id"]
    token = {
        "wrong_secret": lambda: _token(budi_id, secret="tebakan-penyerang-yang-salah-0123456789"),
        "expired": lambda: _token(budi_id, exp_delta=dt.timedelta(seconds=-10)),
        "unknown_user": lambda: _token(99_999_999),
        "garbage": lambda: "bukan.token.jwt",
        # token tanpa tanda tangan (serangan "alg=none")
        "alg_none": lambda: jwt.encode({"sub": str(budi_id)}, key=None, algorithm="none"),
    }[case]()
    r = TestClient(app).get("/api/transactions", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401
