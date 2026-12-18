$ErrorActionPreference = 'Stop'
$RepoRoot = Split-Path -Parent $PSScriptRoot
$Parts = Get-ChildItem -LiteralPath $PSScriptRoot -Filter '*.part*.b64' -File | Sort-Object Name
if ($Parts.Count -ne 8) {
    throw "Expected 8 ordered base64 segments; found $($Parts.Count)."
}
$Builder = New-Object System.Text.StringBuilder
foreach ($Part in $Parts) {
    $Segment = (Get-Content -LiteralPath $Part.FullName -Raw).Trim()
    if ($Segment -notmatch '^[A-Za-z0-9+/=]+$') {
        throw "Invalid base64 characters in $($Part.Name)."
    }
    [void]$Builder.Append($Segment)
}
$Encoded = $Builder.ToString()
$Bytes = [Convert]::FromBase64String($Encoded)
$Archive = Join-Path $env:TEMP 'PlatformsApp_0.1.3-ci.tar.gz'
[System.IO.File]::WriteAllBytes($Archive, $Bytes)
$ExpectedSha256 = '3845800ae7203124be96ce477b0bbc621e30bb472caef7d634411d79658cbe73'
$ActualSha256 = (Get-FileHash -LiteralPath $Archive -Algorithm SHA256).Hash.ToLowerInvariant()
if ($ActualSha256 -ne $ExpectedSha256) {
    Remove-Item -LiteralPath $Archive -Force
    throw "Source archive hash mismatch. Expected $ExpectedSha256, got $ActualSha256."
}
$Tar = Get-Command tar -ErrorAction SilentlyContinue
if (-not $Tar) {
    Remove-Item -LiteralPath $Archive -Force
    throw 'Windows tar.exe was not found. Install a supported tar utility and retry.'
}
$Output = Join-Path $RepoRoot 'PlatformsApp'
if (Test-Path $Output) {
    Remove-Item -LiteralPath $Archive -Force
    throw "Output folder already exists: $Output. Move or rename it before extraction."
}
New-Item -ItemType Directory -Path $Output | Out-Null
& $Tar.Source -xzf $Archive -C $Output
if ($LASTEXITCODE -ne 0) {
    Remove-Item -LiteralPath $Output -Recurse -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $Archive -Force -ErrorAction SilentlyContinue
    throw "tar extraction failed with exit code $LASTEXITCODE."
}
Remove-Item -LiteralPath $Archive -Force
Write-Host "PlatformsApp 0.1.3-alpha source extracted to: $Output"
Write-Host 'This source bundle excludes the detailed private project task plan.'
