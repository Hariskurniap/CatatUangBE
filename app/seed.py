from sqlalchemy.orm import Session

from .models import Category, SpendGroup, TxType

INCOME = [
    ("Gaji", "💼"),
    ("Bonus / THR", "🎁"),
    ("Usaha / Freelance", "🧑‍💻"),
    ("Hasil Investasi", "📈"),
    ("Pemberian / Hadiah", "🤝"),
    ("Lainnya", "➕"),
]

EXPENSE = [
    ("Makan & Minum", "🍚", SpendGroup.needs),
    ("Belanja Dapur", "🛒", SpendGroup.needs),
    ("Transportasi", "🛵", SpendGroup.needs),
    ("Listrik, Air & Gas", "💡", SpendGroup.needs),
    ("Pulsa & Internet", "📶", SpendGroup.needs),
    ("Sewa / Cicilan Rumah", "🏠", SpendGroup.needs),
    ("Kesehatan", "💊", SpendGroup.needs),
    ("Pendidikan & Anak", "🎒", SpendGroup.needs),
    ("Cicilan / Utang", "💳", SpendGroup.needs),
    ("Jajan & Ngopi", "☕", SpendGroup.wants),
    ("Hiburan & Nongkrong", "🎬", SpendGroup.wants),
    ("Belanja Pribadi", "👕", SpendGroup.wants),
    ("Langganan Digital", "📺", SpendGroup.wants),
    ("Sedekah & Donasi", "🤲", SpendGroup.wants),
    ("Tabungan & Investasi", "🏦", SpendGroup.savings),
    ("Lainnya", "📦", SpendGroup.wants),
]


def seed_default_categories(db: Session, user_id: int) -> None:
    for name, icon in INCOME:
        db.add(Category(user_id=user_id, name=name, icon=icon, type=TxType.income))
    for name, icon, group in EXPENSE:
        db.add(Category(user_id=user_id, name=name, icon=icon, type=TxType.expense, group=group))
