# Menyiapkan database PostgreSQL untuk CatatUang (sekali saja).
#
# Yang dilakukan:
#   1. Minta password admin "postgres" (yang Anda buat saat instal PostgreSQL) - tidak disimpan.
#   2. Membuat/memperbarui user "catatuang" dengan password acak.
#   3. Membuat database "catatuang" (aplikasi) dan "catatuang_test" (untuk pytest).
#   4. Menulis DATABASE_URL & TEST_DATABASE_URL ke backend\.env.
# Tabel TIDAK dibuat di sini: tabel dibuat oleh migrasi Alembic saat backend start.
#
# Jalankan dari folder project:
#   powershell -ExecutionPolicy Bypass -File backend\scripts\setup_postgres.ps1

param(
    [string]$PgBin = "C:\Program Files\PostgreSQL\15\bin",
    [string]$PgHost = "localhost",
    [int]$Port = 5432,
    [string]$AdminUser = "postgres",
    [string]$AppUser = "catatuang",
    [string]$AppDb = "catatuang"
)
$ErrorActionPreference = "Stop"

$psql = Join-Path $PgBin "psql.exe"
if (-not (Test-Path $psql)) {
    $cmd = Get-Command psql -ErrorAction SilentlyContinue
    if (-not $cmd) { throw "psql.exe tidak ditemukan. Jalankan ulang dengan -PgBin 'C:\Program Files\PostgreSQL\<versi>\bin'" }
    $psql = $cmd.Source
}

$secure = Read-Host "Password user '$AdminUser' PostgreSQL" -AsSecureString
$bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
$env:PGPASSWORD = [Runtime.InteropServices.Marshal]::PtrToStringAuto($bstr)
[Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)

function Invoke-Psql([string]$Sql, [string]$Db = "postgres") {
    # SQL dikirim lewat stdin: PowerShell 5.1 membuang tanda kutip ganda di argumen program native,
    # sehingga nama database huruf besar ("FamilyCollection") bisa berubah jadi huruf kecil.
    $out = $Sql | & $psql -h $PgHost -p $Port -U $AdminUser -d $Db -v ON_ERROR_STOP=1 -tA -f -
    if ($LASTEXITCODE -ne 0) { throw "Perintah SQL gagal (cek password admin / service PostgreSQL)." }
    return $out
}

try {
    Write-Host "Menghubungkan ke PostgreSQL di ${PgHost}:$Port ..."
    $version = Invoke-Psql "SHOW server_version;"
    Write-Host "  Terhubung. Versi server: $version"

    # Password acak huruf+angka (aman ditaruh di URL)
    $chars = [char[]]"ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789"
    $appPw = -join (1..28 | ForEach-Object { $chars | Get-Random })

    $roleSql = @'
DO $$ BEGIN
  IF EXISTS (SELECT FROM pg_roles WHERE rolname = '__USER__') THEN
    ALTER ROLE "__USER__" WITH LOGIN PASSWORD '__PW__';
  ELSE
    CREATE ROLE "__USER__" WITH LOGIN PASSWORD '__PW__';
  END IF;
END $$;
'@ -replace "__USER__", $AppUser -replace "__PW__", $appPw
    Invoke-Psql $roleSql | Out-Null
    Write-Host "  User '$AppUser' siap."

    foreach ($db in @($AppDb, "${AppDb}_test")) {
        $exists = Invoke-Psql "SELECT 1 FROM pg_database WHERE datname = '$db';"
        if ($exists -ne "1") {
            Invoke-Psql "CREATE DATABASE `"$db`" OWNER `"$AppUser`" ENCODING 'UTF8' TEMPLATE template0;" | Out-Null
            Write-Host "  Database '$db' dibuat."
        } else {
            Invoke-Psql "ALTER DATABASE `"$db`" OWNER TO `"$AppUser`";" | Out-Null
            Write-Host "  Database '$db' sudah ada (pemilik dipastikan '$AppUser')."
        }
    }

    # Tulis ke backend\.env
    $envFile = Join-Path (Split-Path $PSScriptRoot -Parent) ".env"
    $url = "postgresql+psycopg://${AppUser}:${appPw}@${PgHost}:$Port/$AppDb"
    $testUrl = "postgresql+psycopg://${AppUser}:${appPw}@${PgHost}:$Port/${AppDb}_test"
    $lines = @()
    if (Test-Path $envFile) {
        $lines = Get-Content $envFile | Where-Object { $_ -notmatch '^\s*#?\s*(TEST_)?DATABASE_URL\s*=' }
    }
    $lines = @("DATABASE_URL=$url", "TEST_DATABASE_URL=$testUrl") + $lines
    [IO.File]::WriteAllLines($envFile, $lines)   # UTF-8 tanpa BOM
    Write-Host ""
    Write-Host "Selesai. DATABASE_URL & TEST_DATABASE_URL ditulis ke $envFile" -ForegroundColor Green
    Write-Host "Langkah berikutnya: jalankan backend; migrasi akan membuat tabel otomatis."
}
finally {
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
}
