# Arranca la app con la base PostgreSQL de Azure (.env.azure). La base local no se usa ni se modifica.
#   -CambiarClave demo   pide una contrasena nueva para ese usuario de la app antes de arrancar.
param([string]$CambiarClave)

$ErrorActionPreference = 'Stop'
$raiz = $PSScriptRoot
$backend = Join-Path $raiz 'apps\backend'
$python = Join-Path $backend '.venv\Scripts\python.exe'
$config = Join-Path $raiz '.env.azure'
if (-not (Test-Path $config)) { throw 'Falta .env.azure. Copia .env.azure.example con ese nombre y pon los datos del servidor.' }

$nombres = 'DB_HOST', 'DB_PORT', 'DB_NAME', 'DB_USER', 'DB_PASSWORD', 'PGSSLMODE', 'PGSSLROOTCERT', 'PGCONNECT_TIMEOUT'
$antes = @{}
foreach ($n in $nombres) { $antes[$n] = [Environment]::GetEnvironmentVariable($n) }
try {
    foreach ($linea in Get-Content $config) {
        if ($linea -match '^\s*(DB_HOST|DB_PORT|DB_NAME|DB_USER)\s*=\s*(\S+)\s*$') { Set-Item "Env:$($Matches[1])" $Matches[2] }
        elseif ($linea -match '^\s*DB_PASSWORD\s*=') { throw 'Quita DB_PASSWORD de .env.azure: la contrasena no se guarda en archivos.' }
    }
    foreach ($n in 'DB_HOST', 'DB_NAME', 'DB_USER') {
        if (-not [Environment]::GetEnvironmentVariable($n)) { throw "Falta $n en .env.azure." }
    }
    $env:PGSSLMODE = 'verify-full'
    $env:PGSSLROOTCERT = Join-Path $raiz 'infra\certs\raices-azure.pem'
    $env:PGCONNECT_TIMEOUT = '20'

    Write-Host "Servidor: $env:DB_HOST  Base: $env:DB_NAME"
    $clave = Read-Host "Contrasena de $env:DB_USER (no se vera al escribir)" -AsSecureString
    $env:DB_PASSWORD = [Net.NetworkCredential]::new('', $clave).Password

    Push-Location $backend
    $ErrorActionPreference = 'Continue'
    try {
        & $python manage.py check_db
        if ($LASTEXITCODE -ne 0) { throw 'No se pudo entrar a la base. Revisa la contrasena y que el firewall del servidor permita tu IP actual.' }
        if ($CambiarClave) {
            & $python manage.py changepassword $CambiarClave
            if ($LASTEXITCODE -ne 0) { throw 'No se cambio la contrasena de la app.' }
        }
    } finally {
        $ErrorActionPreference = 'Stop'
        Pop-Location
    }
    & (Join-Path $raiz 'iniciar.ps1')
} finally {
    # Los servicios ya recibieron su copia; esta ventana no conserva la contrasena.
    foreach ($n in $nombres) { [Environment]::SetEnvironmentVariable($n, $antes[$n]) }
}
