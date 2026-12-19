from __future__ import annotations

from pathlib import Path

root = Path.cwd()
launcher_path = root / "_ci_source" / "Start_Platforms.ps1"
source = launcher_path.read_text(encoding="utf-8")


def replace_once(old: str, new: str, label: str) -> None:
    global source
    count = source.count(old)
    if count != 1:
        raise RuntimeError(f"Expected exactly one {label} anchor; found {count}")
    source = source.replace(old, new, 1)


replace_once(
    "& $VenvPython -m pip install --upgrade pip\n& $VenvPython -m pip install -r (Join-Path $Root 'requirements.txt')\n",
    r'''$PythonVersionText = & $VenvPython -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
if ($LASTEXITCODE -ne 0 -or [version]$PythonVersionText -lt [version]'3.11') {
    throw "يلزم Python 3.11 أو أحدث لتشغيل برنامج المنصات. الإصدار المكتشف: $PythonVersionText"
}
$RequirementsFile = Join-Path $Root 'requirements.txt'
$RequirementsStamp = Join-Path $Root '.venv\platforms-requirements.sha256'
$CurrentRequirementsHash = (Get-FileHash -LiteralPath $RequirementsFile -Algorithm SHA256).Hash
$InstalledRequirementsHash = if (Test-Path $RequirementsStamp) { (Get-Content $RequirementsStamp -Raw).Trim() } else { '' }
if ($CurrentRequirementsHash -ne $InstalledRequirementsHash) {
    & $VenvPython -m pip install --upgrade pip
    if ($LASTEXITCODE -ne 0) { throw 'تعذر تحديث pip داخل بيئة برنامج المنصات.' }
    & $VenvPython -m pip install -r $RequirementsFile
    if ($LASTEXITCODE -ne 0) { throw 'تعذر تثبيت اعتماديات برنامج المنصات.' }
    Set-Content -LiteralPath $RequirementsStamp -Value $CurrentRequirementsHash -Encoding ascii
}
''',
    "requirements hash and Python version gate",
)

replace_once(
    '''$DebugPort = 9229
$PortInUse = Get-NetTCPConnection -LocalPort $DebugPort -State Listen -ErrorAction SilentlyContinue
if ($PortInUse) { throw "منفذ قارئ المتصفح $DebugPort مستخدم. أوقف العملية المالكة له أو غيّر visual_reader.cdp_endpoint والمنفذ في المشغّل." }

$BrowserProfile = Join-Path $DataDir 'browser_profile'
New-Item -ItemType Directory -Force -Path $BrowserProfile | Out-Null
''',
    r'''$DebugPort = 9229
$BrowserProfile = Join-Path $DataDir 'browser_profile'
New-Item -ItemType Directory -Force -Path $BrowserProfile | Out-Null
$PortInUse = Get-NetTCPConnection -LocalPort $DebugPort -State Listen -ErrorAction SilentlyContinue
if ($PortInUse) {
    foreach ($Listener in $PortInUse) {
        $OwnerProcess = Get-CimInstance Win32_Process -Filter "ProcessId=$($Listener.OwningProcess)" -ErrorAction SilentlyContinue
        if ($OwnerProcess -and $OwnerProcess.CommandLine -and $OwnerProcess.CommandLine.Contains($BrowserProfile)) {
            Stop-Process -Id ([int]$Listener.OwningProcess) -Force -ErrorAction SilentlyContinue
            Start-Sleep -Milliseconds 700
        } else {
            $OwnerName = if ($OwnerProcess) { $OwnerProcess.Name } else { 'عملية غير معروفة' }
            throw "منفذ قارئ المتصفح $DebugPort مستخدم بواسطة $OwnerName خارج ملف برنامج المنصات. لم يتم إيقاف أي عملية ليست مملوكة لهذا البرنامج."
        }
    }
    $PortInUse = Get-NetTCPConnection -LocalPort $DebugPort -State Listen -ErrorAction SilentlyContinue
    if ($PortInUse) { throw "تعذر تحرير منفذ قارئ المتصفح $DebugPort من عملية الملف الشخصي القديم الخاصة بالمنصات." }
}
''',
    "safe browser profile ownership on CDP port",
)

replace_once(
    '''$Ui = Start-Process -FilePath $VenvPython -ArgumentList @('-m','streamlit','run','ui/dashboard.py','--server.address','127.0.0.1','--server.port','8765','--server.headless','true') -WorkingDirectory $Root -PassThru -WindowStyle Minimized
Set-Content -Path $UiPidFile -Value $Ui.Id -Encoding ascii
Start-Sleep -Seconds 3

$DashboardUrl = 'http://127.0.0.1:8765'
''',
    r'''$Ui = Start-Process -FilePath $VenvPython -ArgumentList @('-m','streamlit','run','ui/dashboard.py','--server.address','127.0.0.1','--server.port','8765','--server.headless','true') -WorkingDirectory $Root -PassThru -WindowStyle Minimized
Set-Content -Path $UiPidFile -Value $Ui.Id -Encoding ascii

$DashboardUrl = 'http://127.0.0.1:8765'
$UiHealthUrl = $DashboardUrl + '/_stcore/health'
$UiReady = $false
for ($Attempt = 0; $Attempt -lt 60; $Attempt++) {
    if ($Ui.HasExited) { throw "واجهة Streamlit توقفت أثناء بدء التشغيل (ExitCode=$($Ui.ExitCode))." }
    try {
        $Health = Invoke-WebRequest -Uri $UiHealthUrl -UseBasicParsing -TimeoutSec 2
        if ([int]$Health.StatusCode -eq 200) { $UiReady = $true; break }
    } catch {}
    Start-Sleep -Milliseconds 500
}
if (-not $UiReady) { throw 'لم تصبح واجهة برنامج المنصات جاهزة خلال 30 ثانية.' }
''',
    "wait for actual dashboard HTTP health",
)

replace_once(
    '''$Browser = Start-Process -FilePath $BrowserExe -ArgumentList $BrowserArgs -PassThru
Set-Content -Path $BrowserPidFile -Value $Browser.Id -Encoding ascii
Start-Sleep -Seconds 5

$Reader = Start-Process -FilePath $VenvPython -ArgumentList @('-m','platforms.visual_reader') -WorkingDirectory $Root -PassThru -WindowStyle Minimized
Set-Content -Path $ReaderPidFile -Value $Reader.Id -Encoding ascii

Write-Host "تم طلب بدء برنامج المنصات. Runtime PID=$($Runtime.Id) / UI PID=$($Ui.Id) / VisualReader PID=$($Reader.Id) / Browser PID=$($Browser.Id)"
''',
    r'''$Browser = Start-Process -FilePath $BrowserExe -ArgumentList $BrowserArgs -PassThru
Set-Content -Path $BrowserPidFile -Value $Browser.Id -Encoding ascii
$CdpReady = $false
for ($Attempt = 0; $Attempt -lt 60; $Attempt++) {
    if ($Browser.HasExited) { throw "متصفح برنامج المنصات توقف أثناء بدء التشغيل (ExitCode=$($Browser.ExitCode))." }
    try {
        $CdpVersion = Invoke-RestMethod -Uri "http://127.0.0.1:$DebugPort/json/version" -TimeoutSec 2
        if ($CdpVersion.webSocketDebuggerUrl) { $CdpReady = $true; break }
    } catch {}
    Start-Sleep -Milliseconds 500
}
if (-not $CdpReady) { throw "لم تصبح واجهة التحكم CDP للمتصفح جاهزة على المنفذ $DebugPort خلال 30 ثانية." }

$Reader = Start-Process -FilePath $VenvPython -ArgumentList @('-m','platforms.visual_reader') -WorkingDirectory $Root -PassThru -WindowStyle Minimized
Set-Content -Path $ReaderPidFile -Value $Reader.Id -Encoding ascii
Start-Sleep -Seconds 2
if ($Reader.HasExited) { throw "قارئ الشوكة توقف أثناء بدء التشغيل (ExitCode=$($Reader.ExitCode)). راجع سجل القارئ." }

Write-Host "تم بدء برنامج المنصات والتحقق من جاهزية الواجهة والمتصفح. Runtime PID=$($Runtime.Id) / UI PID=$($Ui.Id) / VisualReader PID=$($Reader.Id) / Browser PID=$($Browser.Id)"
''',
    "verify browser and visual reader startup",
)

launcher_path.write_text(source, encoding="utf-8")
print("Applied idempotent requirements installation, Python 3.11 gate, safe CDP ownership handling and real UI/reader startup health checks.")
