# Respaldo cifrado de la base, con prueba de restauracion.
# Usa BACKUP_KEY si esta definida; si no, pide la clave. Nunca la guarda. Conservala en tu gestor de contrasenas.
#   .\respaldar.ps1 -NuevaClave     muestra una clave nueva (una sola vez)
#   .\respaldar.ps1                 crea el respaldo en Escritorio\backups (o en BACKUP_DIR, si existe)
#   .\respaldar.ps1 -Programar      uno cada domingo a las 12:00 (o al encender la PC, si estaba apagada)
#   .\respaldar.ps1 -Quitar         deja de hacerlo solo
param(
    [string]$Destino = $(if ($env:BACKUP_DIR) { $env:BACKUP_DIR } else { Join-Path ([Environment]::GetFolderPath('Desktop')) 'backups' }),
    [int]$Conservar = 0,   # 0 = no borrar ninguno
    [switch]$NuevaClave,
    [switch]$Programar,
    [switch]$Quitar,
    [switch]$Automatico   # lo usa la tarea: no pregunta nada y avisa si falla
)

$ErrorActionPreference = 'Stop'
$tarea = 'AI Stock Intelligence - respaldo'

if ($Quitar) {
    Unregister-ScheduledTask -TaskName $tarea -Confirm:$false
    Write-Host 'Ya no se respalda automaticamente. Los respaldos hechos se conservan.'
    return
}
if ($Programar) {
    if (-not [Environment]::GetEnvironmentVariable('BACKUP_KEY', 'User')) {
        throw 'La tarea necesita BACKUP_KEY en las variables de tu usuario de Windows. Sin ella, respalda a mano.'
    }
    # Windows PowerShell: su ruta no cambia con las actualizaciones (la de PowerShell 7 lleva la version)
    $shell = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
    # conhost --headless: sin el, Windows abre una ventana de consola cada vez, aunque se pida oculta.
    # No devuelve el codigo de salida: en el Programador la tarea siempre sale como correcta; si falla, avisa la notificacion.
    $consola = Join-Path $env:SystemRoot 'System32\conhost.exe'
    $accion = New-ScheduledTaskAction -Execute $consola -WorkingDirectory $PSScriptRoot `
        -Argument "--headless `"$shell`" -NoProfile -NonInteractive -ExecutionPolicy RemoteSigned -WindowStyle Hidden -File `"$PSCommandPath`" -Automatico -Destino `"$Destino`""
    $cada = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Sunday -At '12:00'
    $ajustes = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    Register-ScheduledTask -TaskName $tarea -Action $accion -Trigger $cada -Settings $ajustes -Force | Out-Null
    Write-Host "Listo: un respaldo cada domingo a las 12:00 en $Destino. Para quitarlo: .\respaldar.ps1 -Quitar"
    return
}
trap {
    if ($Automatico) { & (Join-Path $PSScriptRoot 'avisos.ps1') -Mensaje "El respaldo automatico fallo: $_" }
    break   # el error sigue su curso
}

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
        if ($Automatico) { throw 'Falta BACKUP_KEY.' }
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
