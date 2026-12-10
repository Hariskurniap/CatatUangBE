"""Menjalankan migrasi Alembic dari kode (dipakai saat server start dan di test)."""

import logging
from pathlib import Path

from alembic import command
from alembic.config import Config

BACKEND_DIR = Path(__file__).resolve().parent.parent
log = logging.getLogger("catatuang.migrate")


def alembic_config() -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    cfg.attributes["embedded"] = True  # jangan timpa konfigurasi logging server
    return cfg


def upgrade_to_head() -> None:
    log.info("Menjalankan migrasi database (alembic upgrade head)…")
    command.upgrade(alembic_config(), "head")
    log.info("Database sudah versi terbaru.")
