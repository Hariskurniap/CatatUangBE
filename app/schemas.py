import datetime as dt
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field, PlainSerializer, field_validator

from .models import SpendGroup, TxType

# Nominal uang: diterima sebagai angka, disimpan sebagai Decimal, dikirim ke frontend sebagai number.
Money = Annotated[
    Decimal,
    Field(ge=0, max_digits=16, decimal_places=2),
    PlainSerializer(lambda v: float(v), return_type=float, when_used="json"),
]


# Nominal yang boleh negatif (saldo dompet bisa minus bila belanja melebihi isi dompet).
Money_signed = Annotated[Decimal, PlainSerializer(lambda v: float(v), return_type=float, when_used="json")]


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------- Auth / user ----------
class GoogleLoginIn(BaseModel):
    credential: str  # Google ID token


def _password_rules(v: str) -> str:
    if len(v.encode("utf-8")) > 72:  # batas bcrypt
        raise ValueError("Password terlalu panjang (maks. 72 byte)")
    if v.isdigit() or v.isalpha():
        raise ValueError("Password harus kombinasi huruf dan angka/simbol")
    return v


NewPassword = Annotated[str, Field(min_length=8, max_length=72), AfterValidator(_password_rules)]


class RegisterIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    email: EmailStr
    password: NewPassword


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)


class PasswordChangeIn(BaseModel):
    current_password: str | None = None  # wajib jika akun sudah punya password
    new_password: NewPassword


class UserOut(ORM):
    id: int
    email: str
    name: str
    picture: str | None
    timezone: str
    dependents: int
    emergency_months: int
    has_password: bool
    has_google: bool


class UserUpdate(BaseModel):
    name: str | None = None
    timezone: str | None = None
    dependents: int | None = Field(default=None, ge=0, le=20)
    emergency_months: int | None = Field(default=None, ge=1, le=24)


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


# ---------- Category ----------
class CategoryIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    type: TxType
    group: SpendGroup | None = None
    icon: str = ""
    monthly_budget: Money | None = None


class CategoryOut(ORM):
    id: int
    name: str
    type: TxType
    group: SpendGroup | None
    icon: str
    monthly_budget: Money | None


# ---------- Wallet (dompet) ----------
class WalletBrief(ORM):
    id: int
    name: str
    icon: str
    kind: str


class WalletIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    icon: str = Field(default="👛", max_length=16)
    description: str = Field(default="", max_length=300)
    kind: Literal["spending", "saving"] = "spending"
    monthly_allocation: Money | None = None
    sort_order: int = 0


class WalletOut(BaseModel):
    id: int
    name: str
    icon: str
    description: str
    kind: str
    is_system: bool
    monthly_allocation: Money | None
    sort_order: int
    balance: Money_signed
    month_in: Money_signed
    month_out: Money_signed


class WalletsOverview(BaseModel):
    month: str
    wallets: list[WalletOut]
    total_balance: Money_signed
    income_this_month: Money_signed
    unallocated_this_month: Money_signed  # pemasukan bulan ini yang belum dibagi ke dompet
    rolled_over: int  # jumlah dompet yang baru saja di-rollover saat request ini


class TransferIn(BaseModel):
    from_wallet_id: int
    to_wallet_id: int
    amount: Money = Field(gt=0)
    note: str = Field(default="", max_length=300)


class AllocationIn(BaseModel):
    wallet_id: int
    amount: Money = Field(gt=0)


class AllocationOut(ORM):
    wallet_id: int
    amount: Money
    wallet: WalletBrief


class WalletHistoryItem(BaseModel):
    key: str
    occurred_at: dt.datetime
    kind: str  # allocation | expense | rollover_in | rollover_out | transfer_in | transfer_out
    amount: Money_signed  # + masuk, − keluar
    title: str
    subtitle: str
    transaction_id: int | None = None


class WalletHistory(BaseModel):
    wallet: WalletOut
    month: str
    opening_balance: Money_signed
    total_in: Money_signed
    total_out: Money_signed
    closing_balance: Money_signed
    items: list[WalletHistoryItem]
    sources: list[dict]  # asal uang masuk bulan ini: [{label, amount}]


# ---------- Transaction ----------
class TransactionIn(BaseModel):
    type: TxType
    amount: Money = Field(gt=0)
    category_id: int | None = None
    source: str = Field(default="", max_length=120)
    note: str = Field(default="", max_length=500)
    payment_method: str = Field(default="cash", max_length=40)
    occurred_at: dt.datetime
    wallet_id: int | None = None  # pengeluaran: dibayar dari dompet ini
    allocations: list[AllocationIn] | None = None  # pemasukan: dibagi ke dompet-dompet ini


class TransactionOut(ORM):
    id: int
    type: TxType
    amount: Money
    category_id: int | None
    category: CategoryOut | None
    source: str
    note: str
    payment_method: str
    occurred_at: dt.datetime
    wallet_id: int | None
    wallet: WalletBrief | None
    allocations: list[AllocationOut]

    @field_validator("occurred_at")
    @classmethod
    def _assume_utc(cls, v: dt.datetime) -> dt.datetime:
        # Disimpan dalam UTC; beberapa driver (mis. SQLite) mengembalikan waktu tanpa zona.
        return v if v.tzinfo else v.replace(tzinfo=dt.timezone.utc)


class TransactionPage(BaseModel):
    items: list[TransactionOut]
    total: int


# ---------- Asset ----------
class AssetIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    kind: str = "bank"
    value: Money
    is_liquid: bool = True
    is_emergency_fund: bool = False
    note: str = ""


class AssetOut(ORM):
    id: int
    name: str
    kind: str
    value: Money
    is_liquid: bool
    is_emergency_fund: bool
    note: str
    updated_at: dt.datetime | None


# ---------- Goal ----------
class GoalIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    target_amount: Money = Field(gt=0)
    saved_amount: Money = Decimal(0)
    target_date: dt.date | None = None
    monthly_contribution: Money | None = None
    priority: int = Field(default=1, ge=1, le=5)


class GoalOut(ORM):
    id: int
    name: str
    target_amount: Money
    saved_amount: Money
    target_date: dt.date | None
    monthly_contribution: Money | None
    priority: int
