# Avisos de tus alertas de precio y senal como notificacion de Windows. No envia tus datos a ningun servicio:
# para las alertas de precio solo se pide la cotizacion del simbolo.
#   .\avisos.ps1             revisa ahora y avisa lo que se haya cumplido
#   .\avisos.ps1 -Probar     muestra un aviso de ejemplo
#   .\avisos.ps1 -Programar  revisa solo, cada 30 minutos mientras tengas la sesion iniciada
#   .\avisos.ps1 -Quitar     deja de revisar solo
param(
    [switch]$Probar,
    [switch]$Programar,
    [switch]$Quitar,
    [ValidateRange(5, 1440)][int]$Minutos = 30
)

$ErrorActionPreference = 'Stop'
$tarea = 'AI Stock Intelligence - avisos'

if ($Quitar) {
    Unregister-ScheduledTask -TaskName $tarea -Confirm:$false
    Write-Host 'Ya no se revisan las alertas automaticamente.'
    return
}
if ($Programar) {
    # Windows PowerShell: su ruta no cambia con las actualizaciones (la de PowerShell 7 lleva la version)
    $shell = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
    $accion = New-ScheduledTaskAction -Execute $shell -WorkingDirectory $PSScriptRoot `
        -Argument "-NoProfile -ExecutionPolicy RemoteSigned -WindowStyle Hidden -File `"$PSCommandPath`""
    $cada = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes $Minutos)
    $ajustes = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    Register-ScheduledTask -TaskName $tarea -Action $accion -Trigger $cada -Settings $ajustes -Force | Out-Null
    Write-Host "Listo: se revisaran cada $Minutos minutos. Para quitarlo: .\avisos.ps1 -Quitar"
    return
}

function Show-Aviso([string]$Titulo, [string]$Texto) {
    Add-Type -AssemblyName System.Windows.Forms, System.Drawing
    $icono = [System.Windows.Forms.NotifyIcon]::new()
    try {
        $icono.Icon = [System.Drawing.SystemIcons]::Information
        $icono.Visible = $true
        $icono.ShowBalloonTip(10000, $Titulo, $Texto, 'Info')
        Start-Sleep -Seconds 6  # el aviso desaparece si el proceso termina de inmediato
    } finally { $icono.Dispose() }
}

if ($Probar) {
    Show-Aviso 'AI Stock Intelligence' 'Asi se veran tus alertas. No es una alerta real.'
    return
}

$backend = Join-Path $PSScriptRoot 'apps\backend'
$python = Join-Path $backend '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { throw 'Faltan dependencias. Sigue la instalacion inicial del README.' }

$env:PYTHONIOENCODING = 'utf-8'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Push-Location $backend
try {
    $lineas = @(& $python manage.py evaluate_alerts --actualizar --avisos)
    if ($LASTEXITCODE -ne 0) { throw 'No se pudieron revisar las alertas.' }
} finally { Pop-Location }

foreach ($linea in $lineas) {
    $titulo, $texto = $linea -split "`t", 2
    if ($texto) {
        Write-Host "$titulo - $texto"
        Show-Aviso $titulo $texto
    }
}
if (-not $lineas) { Write-Host 'Ninguna alerta se ha cumplido.' }
