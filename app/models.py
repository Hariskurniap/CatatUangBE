import datetime as dt
import enum
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base

MONEY = Numeric(16, 2)


class TxType(str, enum.Enum):
    income = "income"
    expense = "expense"


class SpendGroup(str, enum.Enum):
    """Kelompok pengeluaran untuk analisis 50/30/20."""

    needs = "needs"  # kebutuhan pokok
    wants = "wants"  # keinginan / gaya hidup
    savings = "savings"  # tabungan, investasi, bayar utang lebih cepat


def _enum(e, name):
    return Enum(e, name=name, values_callable=lambda x: [m.value for m in x])


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)  # selalu huruf kecil
    email_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    # Dua cara login: Google (google_sub) dan/atau email + password (password_hash). Minimal salah satu terisi.
    google_sub: Mapped[str | None] = mapped_column(String(128), unique=True, nullable=True)
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    name: Mapped[str] = mapped_column(String(255), default="")
    picture: Mapped[str | None] = mapped_column(String(1024))
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Jakarta")
    dependents: Mapped[int] = mapped_column(Integer, default=0)  # jumlah tanggungan
    emergency_months: Mapped[int] = mapped_column(Integer, default=6)  # target dana darurat (x pengeluaran bulanan)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    @property
    def has_password(self) -> bool:
        return self.password_hash is not None

    @property
    def has_google(self) -> bool:
        return self.google_sub is not None


class Category(Base):
    __tablename__ = "categories"
    __table_args__ = (UniqueConstraint("user_id", "name", "type", name="uq_category_user_name_type"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    type: Mapped[TxType] = mapped_column(_enum(TxType, "tx_type"))
    group: Mapped[SpendGroup | None] = mapped_column(_enum(SpendGroup, "spend_group"), nullable=True)
    icon: Mapped[str] = mapped_column(String(16), default="")
    monthly_budget: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)


class Transaction(Base):
    __tablename__ = "transactions"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    type: Mapped[TxType] = mapped_column(_enum(TxType, "tx_type"))
    amount: Mapped[Decimal] = mapped_column(MONEY)
    category_id: Mapped[int | None] = mapped_column(ForeignKey("categories.id", ondelete="SET NULL"), nullable=True)
    # Pemasukan: dari mana (mis. "PT Maju", "Klien A"). Pengeluaran: di mana (mis. "Indomaret").
    source: Mapped[str] = mapped_column(String(120), default="")
    note: Mapped[str] = mapped_column(String(500), default="")
    payment_method: Mapped[str] = mapped_column(String(40), default="cash")
    occurred_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), index=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Khusus pengeluaran: dibayar dari dompet mana (saldo dompet berkurang).
    wallet_id: Mapped[int | None] = mapped_column(
        ForeignKey("wallets.id", ondelete="SET NULL", name="fk_transactions_wallet_id"), nullable=True, index=True
    )

    category: Mapped[Category | None] = relationship(lazy="joined")
    wallet: Mapped["Wallet | None"] = relationship(lazy="joined")
    # Khusus pemasukan: dibagi ke dompet mana saja.
    # (hanya-baca; ditulis di routers/transactions.py, terhapus otomatis lewat ON DELETE CASCADE)
    allocations: Mapped[list["WalletEntry"]] = relationship(
        lazy="selectin", viewonly=True, order_by="WalletEntry.id",
        primaryjoin="and_(Transaction.id == foreign(WalletEntry.transaction_id), WalletEntry.kind == 'allocation')",
    )


class WalletKind(str, enum.Enum):
    spending = "spending"  # untuk dibelanjakan; sisa akhir bulan otomatis pindah ke dompet rollover
    saving = "saving"  # tabungan; saldo menumpuk, tidak di-rollover
    rollover = "rollover"  # dompet sistem penampung sisa bulanan (1 per pengguna)


class EntryKind(str, enum.Enum):
    allocation = "allocation"  # + dari pemasukan
    rollover_out = "rollover_out"  # − sisa akhir bulan keluar dari dompet
    rollover_in = "rollover_in"  # + sisa akhir bulan masuk ke dompet rollover
    transfer_out = "transfer_out"  # − dipindah ke dompet lain
    transfer_in = "transfer_in"  # + pindahan dari dompet lain


class Wallet(Base):
    """Dompet/amplop anggaran. Saldo = jumlah WalletEntry − pengeluaran yang dibayar dari dompet ini."""

    __tablename__ = "wallets"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    icon: Mapped[str] = mapped_column(String(16), default="👛")
    description: Mapped[str] = mapped_column(String(300), default="")  # kegunaan dompet
    kind: Mapped[str] = mapped_column(String(20), default=WalletKind.spending.value)
    monthly_allocation: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)  # pembagian standar
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    @property
    def is_system(self) -> bool:
        return self.kind == WalletKind.rollover.value


class WalletEntry(Base):
    """Buku mutasi dompet. Setiap baris menjelaskan asal/tujuan uangnya."""

    __tablename__ = "wallet_entries"
    __table_args__ = (
        # Mencegah rollover ganda: 1 baris per (dompet, jenis, bulan, dompet pasangan).
        # period NULL untuk jenis lain, dan NULL selalu dianggap berbeda -> tidak ikut dibatasi.
        UniqueConstraint("wallet_id", "kind", "period", "counterpart_wallet_id", name="uq_wallet_entry_period"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    wallet_id: Mapped[int] = mapped_column(ForeignKey("wallets.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    amount: Mapped[Decimal] = mapped_column(MONEY)  # bertanda: + masuk, − keluar
    transaction_id: Mapped[int | None] = mapped_column(
        ForeignKey("transactions.id", ondelete="CASCADE"), nullable=True, index=True
    )
    counterpart_wallet_id: Mapped[int | None] = mapped_column(
        ForeignKey("wallets.id", ondelete="SET NULL"), nullable=True
    )
    period: Mapped[str | None] = mapped_column(String(7), nullable=True)  # "YYYY-MM" untuk rollover
    note: Mapped[str] = mapped_column(String(300), default="")
    occurred_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), index=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    wallet: Mapped[Wallet] = relationship(foreign_keys=[wallet_id], lazy="joined")
    counterpart: Mapped[Wallet | None] = relationship(foreign_keys=[counterpart_wallet_id], lazy="joined")
    transaction: Mapped["Transaction | None"] = relationship(lazy="select", viewonly=True)


class Asset(Base):
    __tablename__ = "assets"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    # cash, bank, ewallet, deposit, investment, gold, property, vehicle, other
    kind: Mapped[str] = mapped_column(String(30), default="bank")
    value: Mapped[Decimal] = mapped_column(MONEY, default=0)
    is_liquid: Mapped[bool] = mapped_column(Boolean, default=True)  # bisa dicairkan < 1 minggu
    is_emergency_fund: Mapped[bool] = mapped_column(Boolean, default=False)
    note: Mapped[str] = mapped_column(String(500), default="")
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Goal(Base):
    __tablename__ = "goals"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    target_amount: Mapped[Decimal] = mapped_column(MONEY)
    saved_amount: Mapped[Decimal] = mapped_column(MONEY, default=0)
    target_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    # Kalau kosong, sistem membagi rata potensi tabungan bulanan ke tujuan-tujuan tanpa setoran tetap.
    monthly_contribution: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    priority: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
