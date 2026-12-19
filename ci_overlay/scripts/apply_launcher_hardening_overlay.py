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


# Preflight the UI port before creating any child process and wrap startup in a rollback transaction.
replace_once(
    "$Runtime = Start-Process -FilePath $VenvPython -ArgumentList @('-m','platforms.runtime') -WorkingDirectory $Root -PassThru -WindowStyle Minimized\n",
    r'''$UiPort = 8765
$UiPortListeners = Get-NetTCPConnection -LocalPort $UiPort -State Listen -ErrorAction SilentlyContinue
if ($UiPortListeners) {
    foreach ($Listener in $UiPortListeners) {
        $OwnerProcess = Get-CimInstance Win32_Process -Filter "ProcessId=$($Listener.OwningProcess)" -ErrorAction SilentlyContinue
        $OwnerName = if ($OwnerProcess) { $OwnerProcess.Name } else { 'عملية غير معروفة' }
        $OwnerIsPlatforms = $OwnerProcess -and $OwnerProcess.CommandLine -and $OwnerProcess.CommandLine.Contains($Root)
        if ($OwnerIsPlatforms) {
            throw "منفذ لوحة المنصات $UiPort مستخدم بالفعل بواسطة عملية تابعة لهذا البرنامج. استخدم Stop_Platforms.bat أولاً."
        }
        throw "منفذ لوحة المنصات $UiPort مستخدم بواسطة $OwnerName خارج مجلد البرنامج. لم يتم إيقاف أي عملية خارجية."
    }
}
$RuntimeHeartbeatFile = Join-Path $DataDir 'runtime_heartbeat.json'
$PreviousRuntimeCycleId = $null
if (Test-Path $RuntimeHeartbeatFile) {
    try {
        $PreviousHeartbeat = Get-Content -LiteralPath $RuntimeHeartbeatFile -Raw | ConvertFrom-Json
        $PreviousRuntimeCycleId = [string]$PreviousHeartbeat.cycle_id
    } catch {}
}
$StartedProcesses = @()
try {
$Runtime = Start-Process -FilePath $VenvPython -ArgumentList @('-m','platforms.runtime') -WorkingDirectory $Root -PassThru -WindowStyle Minimized
''',
    "UI port preflight and startup transaction",
)

replace_once(
    "$Runtime = Start-Process -FilePath $VenvPython -ArgumentList @('-m','platforms.runtime') -WorkingDirectory $Root -PassThru -WindowStyle Minimized\nSet-Content -Path $RuntimePidFile -Value $Runtime.Id -Encoding ascii\nStart-Sleep -Seconds 2\n",
    r'''$Runtime = Start-Process -FilePath $VenvPython -ArgumentList @('-m','platforms.runtime') -WorkingDirectory $Root -PassThru -WindowStyle Minimized
$StartedProcesses += [pscustomobject]@{ Id = [int]$Runtime.Id; Kind = 'Runtime' }
Set-Content -Path $RuntimePidFile -Value $Runtime.Id -Encoding ascii
Start-Sleep -Seconds 2
if ($Runtime.HasExited) { throw "انتهت عملية Runtime أثناء بدء التشغيل (ExitCode=$($Runtime.ExitCode))." }
$RuntimeReady = $false
for ($Attempt = 0; $Attempt -lt 20; $Attempt++) {
    if ($Runtime.HasExited) { throw "توقفت عملية Runtime قبل إصدار نبضة التشغيل (ExitCode=$($Runtime.ExitCode))." }
    if (Test-Path $RuntimeHeartbeatFile) {
        try {
            $RuntimeHeartbeat = Get-Content -LiteralPath $RuntimeHeartbeatFile -Raw | ConvertFrom-Json
            $HeartbeatCycleId = [string]$RuntimeHeartbeat.cycle_id
            $HeartbeatTime = [DateTimeOffset]::Parse([string]$RuntimeHeartbeat.heartbeat_at)
            $HeartbeatAge = ([DateTimeOffset]::UtcNow - $HeartbeatTime.ToUniversalTime()).TotalSeconds
            if ($HeartbeatCycleId -and $HeartbeatCycleId -ne $PreviousRuntimeCycleId -and $HeartbeatAge -ge -2 -and $HeartbeatAge -le 5) { $RuntimeReady = $true; break }
        } catch {}
    }
    Start-Sleep -Milliseconds 500
}
if (-not $RuntimeReady) { throw 'لم يصدر Runtime نبضة جديدة بعد بدء التشغيل خلال 10 ثوانٍ.' }
''',
    "runtime heartbeat readiness",
)

replace_once(
    "$Ui = Start-Process -FilePath $VenvPython -ArgumentList @('-m','streamlit','run','ui/dashboard.py','--server.address','127.0.0.1','--server.port','8765','--server.headless','true') -WorkingDirectory $Root -PassThru -WindowStyle Minimized\nSet-Content -Path $UiPidFile -Value $Ui.Id -Encoding ascii\n",
    "$Ui = Start-Process -FilePath $VenvPython -ArgumentList @('-m','streamlit','run','ui/dashboard.py','--server.address','127.0.0.1','--server.port','8765','--server.headless','true') -WorkingDirectory $Root -PassThru -WindowStyle Minimized\n$StartedProcesses += [pscustomobject]@{ Id = [int]$Ui.Id; Kind = 'UI' }\nSet-Content -Path $UiPidFile -Value $Ui.Id -Encoding ascii\n",
    "track UI child process",
)
replace_once(
    "$Browser = Start-Process -FilePath $BrowserExe -ArgumentList $BrowserArgs -PassThru\nSet-Content -Path $BrowserPidFile -Value $Browser.Id -Encoding ascii\n",
    "$Browser = Start-Process -FilePath $BrowserExe -ArgumentList $BrowserArgs -PassThru\n$StartedProcesses += [pscustomobject]@{ Id = [int]$Browser.Id; Kind = 'Browser' }\nSet-Content -Path $BrowserPidFile -Value $Browser.Id -Encoding ascii\n",
    "track private browser process",
)
replace_once(
    "$Reader = Start-Process -FilePath $VenvPython -ArgumentList @('-m','platforms.visual_reader') -WorkingDirectory $Root -PassThru -WindowStyle Minimized\nSet-Content -Path $ReaderPidFile -Value $Reader.Id -Encoding ascii\n",
    "$ReaderStatusFile = Join-Path $DataDir 'visual_reader_status.json'\n$PreviousReaderUpdatedAt = $null\nif (Test-Path $ReaderStatusFile) {\n    try {\n        $PreviousReaderState = Get-Content -LiteralPath $ReaderStatusFile -Raw | ConvertFrom-Json\n        $PreviousReaderUpdatedAt = [string]$PreviousReaderState.updated_at\n    } catch {}\n}\n$Reader = Start-Process -FilePath $VenvPython -ArgumentList @('-m','platforms.visual_reader') -WorkingDirectory $Root -PassThru -WindowStyle Minimized\n$StartedProcesses += [pscustomobject]@{ Id = [int]$Reader.Id; Kind = 'VisualReader' }\nSet-Content -Path $ReaderPidFile -Value $Reader.Id -Encoding ascii\n",
    "track visual reader process",
)
replace_once(
    "Start-Sleep -Seconds 2\nif ($Reader.HasExited) { throw \"قارئ الشوكة توقف أثناء بدء التشغيل (ExitCode=$($Reader.ExitCode)). راجع سجل القارئ.\" }\n",
    r'''Start-Sleep -Seconds 2
if ($Reader.HasExited) { throw "قارئ الشوكة توقف أثناء بدء التشغيل (ExitCode=$($Reader.ExitCode)). راجع سجل القارئ." }
$ReaderReady = $false
for ($Attempt = 0; $Attempt -lt 20; $Attempt++) {
    if ($Reader.HasExited) { throw "قارئ الشوكة توقف أثناء انتظار الحالة (ExitCode=$($Reader.ExitCode))." }
    if (Test-Path $ReaderStatusFile) {
        try {
            $ReaderState = Get-Content -LiteralPath $ReaderStatusFile -Raw | ConvertFrom-Json
            $ReaderUpdatedAt = [string]$ReaderState.updated_at
            if (-not $ReaderUpdatedAt) { $ReaderUpdatedAt = [string]$ReaderState.captured_at }
            $ReaderTime = [DateTimeOffset]::Parse($ReaderUpdatedAt)
            $ReaderAge = ([DateTimeOffset]::UtcNow - $ReaderTime.ToUniversalTime()).TotalSeconds
            if ($ReaderUpdatedAt -and $ReaderUpdatedAt -ne $PreviousReaderUpdatedAt -and $ReaderAge -ge -2 -and $ReaderAge -le 5) { $ReaderReady = $true; break }
        } catch {}
    }
    Start-Sleep -Milliseconds 500
}
if (-not $ReaderReady) { throw 'لم ينشر قارئ الشوكة حالة جديدة بعد بدء التشغيل خلال 10 ثوانٍ؛ راجع سجل القارئ.' }
''',
    "visual reader live status readiness",
)
replace_once(
    "Write-Host 'E8 وMIR8 والتداول الحي ما زالت معطلة.'\n",
    r'''Write-Host 'E8 وMIR8 والتداول الحي ما زالت معطلة.'
} catch {
    $StartupError = $_
    for ($Index = $StartedProcesses.Count - 1; $Index -ge 0; $Index--) {
        $Entry = $StartedProcesses[$Index]
        $OwnedProcess = Get-CimInstance Win32_Process -Filter "ProcessId=$($Entry.Id)" -ErrorAction SilentlyContinue
        if ($OwnedProcess -and $OwnedProcess.CommandLine) {
            $Owned = if ($Entry.Kind -eq 'Browser') {
                $OwnedProcess.CommandLine.Contains($BrowserProfile)
            } else {
                $OwnedProcess.CommandLine.Contains($Root)
            }
            if ($Owned) {
                Stop-Process -Id $Entry.Id -Force -ErrorAction SilentlyContinue
            }
        }
        $PidFile = switch ($Entry.Kind) {
            'Runtime' { $RuntimePidFile }
            'UI' { $UiPidFile }
            'Browser' { $BrowserPidFile }
            'VisualReader' { $ReaderPidFile }
        }
        if ($PidFile -and (Test-Path $PidFile)) {
            $StoredPid = (Get-Content -LiteralPath $PidFile -Raw).Trim()
            if ($StoredPid -eq [string]$Entry.Id) {
                Remove-Item -LiteralPath $PidFile -Force -ErrorAction SilentlyContinue
            }
        }
    }
    throw $StartupError
}
''',
    "rollback startup transaction",
)

launcher_path.write_text(source, encoding="utf-8")
print("Applied idempotent requirements installation, Python 3.11 gate, safe CDP ownership handling and real UI/reader startup health checks.")
