# Sube la base real de esta PC a PostgreSQL en Azure, como base nueva, y la compara celda por celda con la local.
# Si ya estaba subida, no la modifica: solo la compara. La base local solo se lee. Pide la contrasena de PostgreSQL y no la guarda.
#   .\subir-azure.ps1                 sube la base a "asi_real"
#   .\subir-azure.ps1 -BorrarEnsayo   ademas borra las bases de ensayo, solo si la comparacion salio bien
param(
    [switch]$BorrarEnsayo,
    [string]$Base = 'asi_real',
    [string]$Config = (Join-Path $PSScriptRoot '.env.azure'),
    [string]$Certificado = (Join-Path $PSScriptRoot 'infra\certs\raices-azure.pem'),
    [string]$PostgreSQL = 'C:\Program Files\PostgreSQL\16\bin'
)

$ErrorActionPreference = 'Stop'
$ensayo = 'asi_ensayo', 'asi_interfaz', 'asi_video'
$backend = Join-Path $PSScriptRoot 'apps\backend'
$python = Join-Path $backend '.venv\Scripts\python.exe'
if ($Base -notmatch '^[a-z][a-z0-9_]{0,62}$' -or $Base -in ($ensayo + 'postgres')) { throw "No se puede usar el nombre $Base." }
foreach ($f in $python, $Config, $Certificado, (Join-Path $PostgreSQL 'createdb.exe')) { if (-not (Test-Path $f)) { throw "Falta $f" } }
if (Get-NetTCPConnection -LocalPort 8010 -State Listen -ErrorAction SilentlyContinue) { throw 'Cierra la app antes de subir la base.' }

$datos = @{}
foreach ($linea in Get-Content $Config) { if ($linea -match '^\s*(DB_HOST|DB_PORT|DB_USER)\s*=\s*(\S+)\s*$') { $datos[$Matches[1]] = $Matches[2] } }
foreach ($n in 'DB_HOST', 'DB_USER') { if (-not $datos[$n]) { throw "Falta $n en $Config" } }
if (-not $datos['DB_PORT']) { $datos['DB_PORT'] = '5432' }

# Ejecuta un programa y se detiene si falla. Sin 'Continue', PowerShell 5.1 toma por error cualquier aviso.
function Correr([string]$Que, [string]$Programa, [string[]]$Con) {
    $ErrorActionPreference = 'Continue'
    & $Programa @Con
    if ($LASTEXITCODE -ne 0) { throw "Fallo: $Que." }
}
function Pg([string]$Nombre) { Join-Path $PostgreSQL "$Nombre.exe" }
$nombres = 'DB_HOST', 'DB_PORT', 'DB_NAME', 'DB_USER', 'DB_PASSWORD', 'PGHOST', 'PGPORT', 'PGUSER', 'PGPASSWORD', 'PGSSLMODE',
    'PGSSLROOTCERT', 'PGCONNECT_TIMEOUT', 'PYTHONIOENCODING', 'MARKET_AUTO_REFRESH'
$antes = @{}
foreach ($n in $nombres) { $antes[$n] = [Environment]::GetEnvironmentVariable($n) }
$temp = Join-Path ([IO.Path]::GetTempPath()) ('asi-subida-' + [guid]::NewGuid().ToString('N'))
$copia = Join-Path $temp 'copia.sqlite3'
Push-Location $backend
try {
    $clave = $env:DB_PASSWORD
    if (-not $clave) {
        $segura = Read-Host "Contrasena de $($datos['DB_USER']) en Azure (no se vera al escribir)" -AsSecureString
        $clave = [Net.NetworkCredential]::new('', $segura).Password
    }
    $env:PYTHONIOENCODING = 'utf-8'
    [Console]::OutputEncoding = [Text.Encoding]::UTF8
    $env:MARKET_AUTO_REFRESH = '0'
    $env:PGSSLROOTCERT = $Certificado
    $env:PGCONNECT_TIMEOUT = '20'
    New-Item -ItemType Directory $temp | Out-Null

    Write-Host '1/4 Entrando a Azure...'
    $env:DB_HOST = $env:PGHOST = $datos['DB_HOST']; $env:DB_PORT = $env:PGPORT = $datos['DB_PORT']
    $env:DB_USER = $env:PGUSER = $datos['DB_USER']; $env:DB_PASSWORD = $env:PGPASSWORD = $clave
    $env:PGSSLMODE = 'verify-full'
    $bases = @(Correr 'no se pudo entrar. Revisa la contrasena y que el firewall permita tu IP actual' (Pg psql) @('-w', '-X', '-A', '-t', '-d', 'postgres', '-c', 'SELECT datname FROM pg_database'))

    Write-Host '2/4 Copiando tu base (la de esta PC solo se lee)...'
    $codigo = "import sqlite3,sys; a=sqlite3.connect('file:db.sqlite3?mode=ro',uri=True); b=sqlite3.connect(sys.argv[1]); a.backup(b); b.close()"
    Correr 'copiar la base' $python @('-c', $codigo, $copia)

    Write-Host "3/4 Preparando las tablas de $Base en Azure (puede tardar unos minutos)..."
    if ($Base -notin $bases) { Correr 'crear la base en Azure' (Pg createdb) @('-w', $Base) }
    $env:DB_NAME = $Base
    Correr 'crear las tablas' $python @('manage.py', 'migrate', '--verbosity', '0')

    Write-Host '4/4 Subiendo los datos y comparando...'
    Correr 'subir o comparar la base. No se guardo nada; puedes repetirlo' $python @('manage.py', 'sqlite_to_postgres', $copia)
    Correr 'medir la conexion' $python @('manage.py', 'check_db')
    Write-Host "Listo: tu base real esta en Azure como $Base. La de esta PC no cambio."

    if ($BorrarEnsayo) {
        $borrar = @($ensayo | Where-Object { $_ -in $bases })
        if (-not $borrar) { Write-Host 'No hay bases de ensayo por borrar.' }
        else {
            Write-Host "Se borraran de Azure, sin poder recuperarlas: $($borrar -join ', ')"
            if ((Read-Host 'Escribe BORRAR para confirmar') -ceq 'BORRAR') {
                foreach ($b in $borrar) { Correr "borrar $b" (Pg dropdb) @('-w', $b); Write-Host "Borrada: $b" }
            } else { Write-Host 'No se borro ninguna.' }
        }
    }
    Write-Host "Para usarla con iniciar-azure.ps1, pon DB_NAME=$Base en $Config"
} finally {
    $ErrorActionPreference = 'Continue'
    Remove-Item $temp -Recurse -Force -ErrorAction SilentlyContinue   # la copia tiene tus datos
    if (Test-Path $temp) { Write-Warning "Borra a mano esta carpeta, tiene tus datos: $temp" }
    foreach ($n in $nombres) { [Environment]::SetEnvironmentVariable($n, $antes[$n]) }
    Pop-Location
}
