# Avisos de tus alertas de precio y senal como notificacion de Windows. No envia tus datos a ningun servicio:
# para las alertas de precio solo se pide la cotizacion del simbolo.
#   .\avisos.ps1             revisa ahora y avisa lo que se haya cumplido
#   .\avisos.ps1 -Probar     muestra un aviso de ejemplo
#   .\avisos.ps1 -Programar  revisa solo, cada 30 minutos con la bolsa de Nueva York abierta y tu sesion iniciada
#   .\avisos.ps1 -Quitar     deja de revisar solo
param(
    [switch]$Probar,
    [switch]$Programar,
    [switch]$Quitar,
    [switch]$Automatico,   # lo usa la tarea: solo revisa con la bolsa abierta y anota el fallo en $registro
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

# Horario normal de la bolsa de Nueva York (NYSE), en su hora: 9:30 a 16:00, o a 13:00 en visperas. Hasta las 16:05
# para que entre la revision del cierre. No conoce los cierres extraordinarios: ese dia solo se consulta de mas.
$ny = [TimeZoneInfo]::FindSystemTimeZoneById('Eastern Standard Time')
function Test-BolsaAbierta([datetime]$Utc) {
    $ahora = [TimeZoneInfo]::ConvertTimeFromUtc($Utc, $ny)
    $hoy = $ahora.Date
    $y = $hoy.Year
    if ($hoy.DayOfWeek -in 'Saturday', 'Sunday') { return $false }
    # El lunes o jueves numero $n del mes
    $dia = { param($mes, $semana, $n) $d = [datetime]::new($y, $mes, 1); $d.AddDays((([int][DayOfWeek]$semana - [int]$d.DayOfWeek + 7) % 7) + 7 * ($n - 1)) }
    # Pascua (calendario gregoriano, algoritmo de Butcher): el Viernes Santo es dos dias antes
    $a = $y % 19; $b = [math]::Floor($y / 100); $c = $y % 100
    $h = (19 * $a + $b - [math]::Floor($b / 4) - [math]::Floor(($b - [math]::Floor(($b + 8) / 25) + 1) / 3) + 15) % 30
    $l = (32 + 2 * ($b % 4) + 2 * [math]::Floor($c / 4) - $h - $c % 4) % 7
    $s = $h + $l - 7 * [math]::Floor(($a + 11 * $h + 22 * $l) / 451) + 114
    $pascua = [datetime]::new($y, [math]::Floor($s / 31), $s % 31 + 1)
    $gracias = & $dia 11 'Thursday' 4
    $finMayo = [datetime]::new($y, 5, 31)
    $festivos = @(
        (& $dia 1 'Monday' 3), (& $dia 2 'Monday' 3), $pascua.AddDays(-2),
        $finMayo.AddDays(-(([int]$finMayo.DayOfWeek + 6) % 7)), (& $dia 9 'Monday' 1), $gracias
    )
    foreach ($f in [datetime]::new($y, 1, 1), [datetime]::new($y, 6, 19), [datetime]::new($y, 7, 4), [datetime]::new($y, 12, 25)) {
        if ($f.DayOfWeek -eq 'Sunday') { $f = $f.AddDays(1) }
        elseif ($f.DayOfWeek -eq 'Saturday' -and $f.Month -ne 1) { $f = $f.AddDays(-1) }   # Ano Nuevo en sabado no se recorre
        $festivos += $f
    }
    if ($hoy -in $festivos) { return $false }
    $visperas = $gracias.AddDays(1), [datetime]::new($y, 7, 3), [datetime]::new($y, 12, 24)
    $cierre = if ($hoy -in $visperas) { '13:05' } else { '16:05' }
    return $ahora.TimeOfDay -ge [timespan]'9:30' -and $ahora.TimeOfDay -lt [timespan]$cierre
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
    # La apertura y el cierre en la hora de esta PC; cambian con el horario de verano de alla, asi que se cubren los dos
    # y cada revision comprueba la hora de Nueva York antes de consultar nada.
    $horas = foreach ($mes in 1, 7) {
        foreach ($hora in '9:30', '16:00') {
            [TimeZoneInfo]::ConvertTime([datetime]::new((Get-Date).Year, $mes, 15).Add($hora), $ny, [TimeZoneInfo]::Local).TimeOfDay
        }
    }
    $limites = $horas | Measure-Object -Property Ticks -Minimum -Maximum
    $desde = (Get-Date).Date.AddTicks($limites.Minimum)
    $dura = [timespan]::FromTicks($limites.Maximum - $limites.Minimum).Add('0:01')
    $cada = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday, Tuesday, Wednesday, Thursday, Friday -At $desde
    $cada.Repetition = (New-ScheduledTaskTrigger -Once -At $desde -RepetitionInterval (New-TimeSpan -Minutes $Minutos) -RepetitionDuration $dura).Repetition
    $ajustes = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    Register-ScheduledTask -TaskName $tarea -Action $accion -Trigger $cada -Settings $ajustes -Force | Out-Null
    Write-Host "Listo: se revisaran cada $Minutos minutos con la bolsa de Nueva York abierta. Para quitarlo: .\avisos.ps1 -Quitar"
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

if ($Automatico -and -not (Test-BolsaAbierta ([datetime]::UtcNow))) { return }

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
