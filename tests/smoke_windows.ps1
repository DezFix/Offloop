# Ставит собранный Offloop, запускает его и проверяет, что окно открылось и песни подобрались.
param([string]$Setup)
$ErrorActionPreference = "Stop"
$env:OFFLOOP_DATA = "$env:RUNNER_TEMP\offloop-data"
$app = "$env:RUNNER_TEMP\offloop-app"
$env:OFFLOOP_LOG = "$env:RUNNER_TEMP\offloop.log"
Start-Process $Setup -ArgumentList "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/DIR=$app" -Wait
$p = Start-Process "$app\Offloop.exe" -ArgumentList "--port", "5055" -PassThru
$url = "http://127.0.0.1:5055"
foreach ($i in 1..30) {
    Start-Sleep 1
    try { $state = Invoke-RestMethod "$url/api/state"; break } catch { if ($p.HasExited) { throw "Offloop закрылся, код $($p.ExitCode)" } }
}
if (-not $state) { throw "Сервер не ответил" }
try { $next = Invoke-RestMethod "$url/api/next" -TimeoutSec 60 -Method Post -Headers @{"X-Offloop" = "1"} -ContentType "application/json" -Body '{"now":null}' }
catch {
    Write-Output "Песня не подобралась: $_"
    Get-Content $env:OFFLOOP_LOG, "$env:OFFLOOP_LOG.stacks" -Encoding utf8 -ErrorAction SilentlyContinue | Select-Object -Last 400
    exit 1
}
if (-not $next.track.title) { throw "Песня не подобрана" }
foreach ($i in 1..20) { $p.Refresh(); if ($p.MainWindowTitle -eq "Offloop") { break }; Start-Sleep 1 }
if ($p.MainWindowTitle -ne "Offloop") { throw "Окно не открылось: '$($p.MainWindowTitle)'" }
$engine = Get-CimInstance Win32_Process -Filter "name='msedgewebview2.exe'"
if (-not $engine) { throw "Окно открылось без WebView2" }
Write-Output "Готово: версия $($state.version), окно открыто, песня подобрана"
if (-not (Invoke-RestMethod "$url/api/update").on) { throw "Обновление выключено в установленной программе" }
if (-not (Invoke-RestMethod "$url/api/window").own) { throw "Своя шапка не получилась" }
# крестик прячет окно в трей, повторный запуск возвращает его
function Hidden { $p.Refresh(); if ($p.HasExited) { Get-Content $env:OFFLOOP_LOG -Encoding utf8 -Tail 60 | Out-Host; throw "Offloop закрылся вместо трея, код $($p.ExitCode)" }; $p.MainWindowHandle -eq 0 }
# значок появляется, когда загрузится страница. Пока его нет, крестик закрывает Offloop совсем
foreach ($i in 1..60) { if ((Invoke-RestMethod "$url/api/window").tray) { break }; Start-Sleep 1 }
if (-not (Invoke-RestMethod "$url/api/window").tray) { throw "Значок в трее не появился" }
Write-Output "Значок в трее появился через $i с"
Invoke-RestMethod "$url/api/window/close" -Method Post -Headers @{"X-Offloop" = "1"} | Out-Null
foreach ($i in 1..10) { if (Hidden) { break }; Start-Sleep 1 }
if (-not (Hidden)) { throw "Окно не спряталось в трей" }
$second = Start-Process "$app\Offloop.exe" -PassThru
if (-not $second.WaitForExit(20000)) { throw "Открылся второй Offloop" }
foreach ($i in 1..10) { if (-not (Hidden)) { break }; Start-Sleep 1 }
if (Hidden) { throw "Окно не вернулось из трея" }
Write-Output "Готово: окно прячется в трей и возвращается"
Stop-Process -Id $p.Id -Force
Start-Sleep 2
# так же ставит обновление само приложение: тихо и с повторным запуском
# (-Wait здесь нельзя: он ждёт и открытый установщиком Offloop)
$s = Start-Process $Setup -ArgumentList "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/RELAUNCH=1" -PassThru
if (-not $s.WaitForExit(120000)) { throw "Обновление не закончилось за две минуты" }
foreach ($i in 1..30) { $again = Get-Process Offloop -ErrorAction SilentlyContinue; if ($again) { break }; Start-Sleep 1 }
if (-not $again) { throw "После обновления Offloop не открылся" }
$link = Get-ChildItem ([Environment]::GetFolderPath("Desktop")) -Filter Offloop.lnk
$icon = (New-Object -ComObject WScript.Shell).CreateShortcut($link.FullName).IconLocation.Split(",")[0]
if ($icon -notlike "*logo-*.ico" -or -not (Test-Path $icon)) { throw "У ярлыка нет своей картинки: '$icon'" }
Write-Output "Готово: после обновления открылся снова"
$again | Stop-Process -Force
