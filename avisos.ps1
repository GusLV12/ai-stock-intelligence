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
    [switch]$Automatico,   # lo usa la tarea: anota el fallo en $registro
    [string]$Mensaje,   # muestra este texto; lo usa respaldar.ps1
    [ValidateRange(5, 1440)][int]$Minutos = 30
)

$ErrorActionPreference = 'Stop'
$tarea = 'AI Stock Intelligence - avisos'
$registro = Join-Path ([System.IO.Path]::GetTempPath()) 'ai-stock-avisos-error.txt'   # solo el ultimo fallo
trap {
    if ($Automatico) { "$(Get-Date -Format 'yyyy-MM-dd HH:mm') $_" | Out-File $registro -Encoding utf8 }
    break
}

if ($Quitar) {
    Unregister-ScheduledTask -TaskName $tarea -Confirm:$false
    Write-Host 'Ya no se revisan las alertas automaticamente.'
    return
}
if ($Programar) {
    # Windows PowerShell: su ruta no cambia con las actualizaciones (la de PowerShell 7 lleva la version)
    $shell = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
    # conhost --headless: sin el, Windows abre una ventana de consola cada vez, aunque se pida oculta.
    # No devuelve el codigo de salida: en el Programador la tarea siempre sale como correcta; los fallos van a $registro.
    $consola = Join-Path $env:SystemRoot 'System32\conhost.exe'
    $accion = New-ScheduledTaskAction -Execute $consola -WorkingDirectory $PSScriptRoot `
        -Argument "--headless `"$shell`" -NoProfile -ExecutionPolicy RemoteSigned -WindowStyle Hidden -File `"$PSCommandPath`" -Automatico"
    $cada = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes $Minutos)
    $ajustes = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    Register-ScheduledTask -TaskName $tarea -Action $accion -Trigger $cada -Settings $ajustes -Force | Out-Null
    Write-Host "Listo: se revisaran cada $Minutos minutos. Para quitarlo: .\avisos.ps1 -Quitar"
    return
}

if ($PSVersionTable.PSVersion.Major -ge 6) {
    # Solo Windows PowerShell 5.1 puede mostrar notificaciones del sistema sin instalar nada
    $shell = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
    $resto = @(if ($Probar) { '-Probar' }; if ($Mensaje) { '-Mensaje', $Mensaje })
    & $shell -NoProfile -ExecutionPolicy RemoteSigned -File $PSCommandPath @resto
    exit $LASTEXITCODE
}

# La notificacion queda en el centro de notificaciones, con el nombre de Windows PowerShell.
function Show-Aviso([string]$Titulo, [string]$Texto) {
    $id = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
    [void][Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
    [void][Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime]
    $xml = [Windows.Data.Xml.Dom.XmlDocument]::new()
    $t, $d = $Titulo, $Texto | ForEach-Object { [System.Security.SecurityElement]::Escape($_) }
    $xml.LoadXml("<toast duration=`"long`"><visual><binding template=`"ToastGeneric`"><text>$t</text><text>$d</text></binding></visual></toast>")
    $canal = [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($id)
    $canal.Show([Windows.UI.Notifications.ToastNotification]::new($xml))
    if ("$($canal.Setting)" -notin '', 'Enabled') {
        Write-Warning "Windows tiene bloqueados estos avisos ($($canal.Setting)). Activalos en Configuracion > Sistema > Notificaciones."
    }
    Start-Sleep -Seconds 1  # deja que Windows la entregue antes de terminar
}

if ($Probar) {
    Show-Aviso 'AI Stock Intelligence' 'Asi se veran tus alertas. No es una alerta real.'
    return
}

if ($Mensaje) {
    Show-Aviso 'AI Stock Intelligence' $Mensaje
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
