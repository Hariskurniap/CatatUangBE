"""Menjalankan backend CatatUang.

    py run.py                  # http://localhost:8000, auto-reload saat kode / .env berubah
    py run.py --port 9000
    py run.py --host 0.0.0.0   # bisa diakses dari HP di jaringan yang sama (uji Capacitor)
    py run.py --no-reload      # mode tanpa auto-reload (mirip produksi)

Boleh dijalankan dengan Python sistem (`py` / `python`): skrip otomatis memakai
virtualenv backend/.venv, dan membuatnya + menginstal dependency bila belum ada.
Migrasi database (Alembic) berjalan otomatis saat server start (AUTO_MIGRATE=true).
"""

import argparse
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
VENV = HERE / ".venv"
VENV_PY = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
REQUIREMENTS = HERE / "requirements.txt"
STAMP = VENV / ".requirements-installed"


def _in_venv() -> bool:
    return Path(sys.prefix).resolve() == VENV.resolve()


def _ensure_venv_and_reexec() -> None:
    """Pastikan .venv ada & dependency terpasang, lalu jalankan ulang skrip ini dengan Python milik .venv."""
    if not VENV_PY.exists():
        print("==> Membuat virtualenv backend/.venv (sekali saja)…")
        subprocess.check_call([sys.executable, "-m", "venv", str(VENV)])
    if not STAMP.exists() or REQUIREMENTS.stat().st_mtime > STAMP.stat().st_mtime:
        print("==> Menginstal dependency dari requirements.txt…")
        subprocess.check_call(
            [str(VENV_PY), "-m", "pip", "install", "-q", "--disable-pip-version-check", "-r", str(REQUIREMENTS)]
        )
        STAMP.touch()
    try:
        code = subprocess.call([str(VENV_PY), str(Path(__file__).resolve()), *sys.argv[1:]])
    except KeyboardInterrupt:
        code = 0
    sys.exit(code)


def main() -> None:
    parser = argparse.ArgumentParser(description="Jalankan backend CatatUang")
    parser.add_argument("--host", default=os.getenv("HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.getenv("PORT", "8000")))
    parser.add_argument("--no-reload", action="store_true", help="matikan auto-reload")
    args = parser.parse_args()

    if not _in_venv():
        _ensure_venv_and_reexec()

    # .env dibaca relatif terhadap folder kerja -> selalu jalankan dari folder backend,
    # supaya `py backend\run.py` dari folder project juga berfungsi.
    os.chdir(HERE)
    if not (HERE / ".env").exists():
        sys.exit("backend/.env belum ada. Salin dari .env.example lalu isi DATABASE_URL.")

    import uvicorn

    shown_host = "localhost" if args.host in ("127.0.0.1", "0.0.0.0") else args.host
    print(f"==> Backend: http://{shown_host}:{args.port}   Dokumentasi API: http://{shown_host}:{args.port}/docs")
    uvicorn.run(
        "app.main:app",
        host=args.host,
        port=args.port,
        reload=not args.no_reload,
        # Pantau folder backend (kode + .env); .venv dan tests diabaikan.
        reload_dirs=[str(HERE)] if not args.no_reload else None,
        reload_includes=["*.py", ".env"] if not args.no_reload else None,
        reload_excludes=[".venv", "tests"] if not args.no_reload else None,
    )


if __name__ == "__main__":
    main()
