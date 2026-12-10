from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool, text

from app import models  # noqa: F401  (mendaftarkan semua tabel ke metadata)
from app.config import settings
from app.database import Base

config = context.config
# Saat dijalankan dari CLI (`alembic ...`) pakai logging dari alembic.ini.
# Saat dijalankan otomatis oleh server, logging server tidak diubah.
if config.config_file_name and not config.attributes.get("embedded"):
    fileConfig(config.config_file_name)

target_metadata = Base.metadata
MIGRATION_LOCK_ID = 727_274  # kunci advisory Postgres agar 2 proses tidak migrasi bersamaan


def _configure(connection):
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        render_as_batch=connection.dialect.name == "sqlite",  # SQLite butuh mode batch untuk ALTER
    )


def run_migrations_offline() -> None:
    """`alembic upgrade head --sql`: hasilkan skrip SQL tanpa koneksi ke database."""
    context.configure(url=settings.database_url, target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(settings.database_url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        is_pg = connection.dialect.name == "postgresql"
        if is_pg:
            connection.execute(text("SELECT pg_advisory_lock(:id)"), {"id": MIGRATION_LOCK_ID})
            connection.commit()
        try:
            _configure(connection)
            with context.begin_transaction():
                context.run_migrations()
        finally:
            if is_pg:
                connection.execute(text("SELECT pg_advisory_unlock(:id)"), {"id": MIGRATION_LOCK_ID})
                connection.commit()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
