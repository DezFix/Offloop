# Ставит собранный Offloop, запускает его и проверяет, что окно открылось и песни подобрались.
param([string]$Setup)
$ErrorActionPreference = "Stop"
$env:OFFLOOP_DATA = "$env:RUNNER_TEMP\offloop-data"
$app = "$env:RUNNER_TEMP\offloop-app"
Start-Process $Setup -ArgumentList "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/DIR=$app" -Wait
$p = Start-Process "$app\Offloop.exe" -ArgumentList "--port", "5055" -PassThru
$url = "http://127.0.0.1:5055"
foreach ($i in 1..30) {
    Start-Sleep 1
    try { $state = Invoke-RestMethod "$url/api/state"; break } catch { if ($p.HasExited) { throw "Offloop закрылся, код $($p.ExitCode)" } }
}
if (-not $state) { throw "Сервер не ответил" }
$next = Invoke-RestMethod "$url/api/next" -Method Post -Headers @{"X-Offloop" = "1"} -ContentType "application/json" -Body '{"now":null}'
if (-not $next.track.title) { throw "Песня не подобрана" }
foreach ($i in 1..20) { $p.Refresh(); if ($p.MainWindowTitle -eq "Offloop") { break }; Start-Sleep 1 }
if ($p.MainWindowTitle -ne "Offloop") { throw "Окно не открылось: '$($p.MainWindowTitle)'" }
$engine = Get-CimInstance Win32_Process -Filter "name='msedgewebview2.exe'"
if (-not $engine) { throw "Окно открылось без WebView2" }
Write-Output "Готово: версия $($state.version), окно открыто, песня подобрана"
if (-not (Invoke-RestMethod "$url/api/update").on) { throw "Обновление выключено в установленной программе" }
if (-not (Invoke-RestMethod "$url/api/window").own) { throw "Своя шапка не получилась" }
Stop-Process -Id $p.Id -Force
Start-Sleep 2
# так же ставит обновление само приложение: тихо и с повторным запуском
# (-Wait здесь нельзя: он ждёт и открытый установщиком Offloop)
$s = Start-Process $Setup -ArgumentList "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/RELAUNCH=1" -PassThru
if (-not $s.WaitForExit(120000)) { throw "Обновление не закончилось за две минуты" }
foreach ($i in 1..30) { $again = Get-Process Offloop -ErrorAction SilentlyContinue; if ($again) { break }; Start-Sleep 1 }
if (-not $again) { throw "После обновления Offloop не открылся" }
Write-Output "Готово: после обновления открылся снова"
$again | Stop-Process -Force
