# Membuat file migrasi baru dari perubahan di app\models.py.
#   powershell -ExecutionPolicy Bypass -File backend\scripts\new_migration.ps1 "tambah tabel utang"
# Periksa file hasilnya di backend\migrations\versions sebelum commit.
# Migrasi akan diterapkan otomatis saat backend start berikutnya (AUTO_MIGRATE=true).
param([Parameter(Mandatory = $true)][string]$Message)
$ErrorActionPreference = "Stop"
$backend = Split-Path $PSScriptRoot -Parent
Push-Location $backend
try {
    & .\.venv\Scripts\python -m alembic upgrade head        # pastikan DB sudah versi terbaru dulu
    & .\.venv\Scripts\python -m alembic revision --autogenerate -m $Message
} finally {
    Pop-Location
}
