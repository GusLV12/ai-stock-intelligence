# Respaldo cifrado de la base, con prueba de restauracion.
# La clave se pide cada vez: no se guarda en ningun archivo. Conservala en tu gestor de contrasenas.
#   .\respaldar.ps1 -NuevaClave     muestra una clave nueva (una sola vez)
#   .\respaldar.ps1                 crea el respaldo en Escritorio\backups
param(
    [string]$Destino = (Join-Path ([Environment]::GetFolderPath('Desktop')) 'backups'),
    [int]$Conservar = 0,   # 0 = no borrar ninguno
    [switch]$NuevaClave
)

$ErrorActionPreference = 'Stop'
$backend = Join-Path $PSScriptRoot 'apps\backend'
$python = Join-Path $backend '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { throw 'Faltan dependencias. Sigue la instalacion inicial del README.' }

Push-Location $backend
$claveDelEntorno = [bool]$env:BACKUP_KEY
$prueba = Join-Path ([System.IO.Path]::GetTempPath()) ("asi-restauracion-" + [guid]::NewGuid().ToString('N') + ".sqlite3")
try {
    if ($NuevaClave) {
        & $python manage.py generate_backup_key
        return
    }
    if (-not $claveDelEntorno) {
        $segura = Read-Host 'Clave de respaldo' -AsSecureString
        $env:BACKUP_KEY = [System.Net.NetworkCredential]::new('', $segura).Password
    }
    & $python manage.py backup_db --dest $Destino --keep $Conservar
    if ($LASTEXITCODE -ne 0) { throw 'No se creo el respaldo.' }
    $archivo = Get-ChildItem $Destino -Filter 'asi-backup-*.asibak' | Sort-Object Name | Select-Object -Last 1
    & $python manage.py restore_db $archivo.FullName --target $prueba
    if ($LASTEXITCODE -ne 0) { throw 'El respaldo se creo, pero no se pudo restaurar.' }
    Write-Host "Listo: $($archivo.FullName) (restauracion comprobada)."
} finally {
    Remove-Item $prueba -Force -ErrorAction SilentlyContinue   # la copia restaurada tiene tus datos
    if (-not $claveDelEntorno) { Remove-Item Env:BACKUP_KEY -ErrorAction SilentlyContinue }
    Pop-Location
}
