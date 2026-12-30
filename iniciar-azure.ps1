# Arranca la app con la base PostgreSQL de Azure (.env.azure). La base local no se usa ni se modifica.
#   -CambiarClave usuario   pide una contrasena nueva para ese usuario de la app antes de arrancar.
#   -MismaClave usuario     le pone la misma contrasena del servidor, sin pedir otra. Solo en la base de ensayo.
param([string]$CambiarClave, [string]$MismaClave)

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

    if ($MismaClave -and $env:DB_NAME -ne 'asi_ensayo') { throw '-MismaClave solo se permite con la base de ensayo asi_ensayo.' }
    Write-Host "Servidor: $env:DB_HOST  Base: $env:DB_NAME"
    $clave = Read-Host "Contrasena de $env:DB_USER (no se vera al escribir)" -AsSecureString
    $env:DB_PASSWORD = [Net.NetworkCredential]::new('', $clave).Password

    Push-Location $backend
    $ErrorActionPreference = 'Continue'
    try {
        & $python manage.py check_db
        if ($LASTEXITCODE -ne 0) { throw 'No se pudo entrar a la base. Revisa la contrasena y que el firewall del servidor permita tu IP actual.' }
        if ($MismaClave) {
            $env:APP_USUARIO = $MismaClave
            & $python manage.py shell -v 0 -c "import os; from django.contrib.auth import get_user_model as g; u = g().objects.get(username=os.environ['APP_USUARIO']); u.set_password(os.environ['DB_PASSWORD']); u.save()"
            Remove-Item Env:APP_USUARIO
            if ($LASTEXITCODE -ne 0) { throw "No se pudo preparar el usuario $MismaClave de la app." }
            Write-Host "En la app entra con el usuario $MismaClave y esta misma contrasena."
        }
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
