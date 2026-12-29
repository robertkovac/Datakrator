# Datakrator – signs files with a code signing certificate (Authenticode), so Windows names the publisher and
# SmartScreen can learn to trust the program.
#
#   $env:DBW_SIGN_PFX_BASE64 = the certificate (.pfx) in Base64       (the workflow: the secret WINDOWS_CERT_PFX)
#   $env:DBW_SIGN_PASSWORD   = its password                            (the secret WINDOWS_CERT_PASSWORD)
#   powershell -File tools\packaging\sign.ps1 dist\Datakrator\Datakrator.exe dist\Datakrator-Setup-1.57.0.exe
#
# Or a .pfx file: $env:DBW_SIGN_PFX = C:\path\cert.pfx. Without a certificate nothing is signed (exit 0, a notice).
# The installer is signed after Inno Setup made it (its uninstaller stays unsigned – see the user guide).
param(
  [Parameter(ValueFromRemainingArguments = $true)][string[]]$Files
)
$ErrorActionPreference = "Stop"
$Timestamp = if ($env:DBW_SIGN_TIMESTAMP) { $env:DBW_SIGN_TIMESTAMP } else { "http://timestamp.digicert.com" }

function Find-SignTool {
  $c = Get-Command signtool.exe -ErrorAction SilentlyContinue
  if ($c) { return $c.Source }
  $kits = Join-Path ${env:ProgramFiles(x86)} "Windows Kits\10\bin"
  $all = Get-ChildItem -Path $kits -Recurse -Filter signtool.exe -ErrorAction SilentlyContinue |
    Where-Object { $_.DirectoryName -match "\\x64$" } | Sort-Object FullName -Descending
  if ($all) { return $all[0].FullName }
  throw "signtool.exe is not found (Windows SDK)"
}

$pfx = $env:DBW_SIGN_PFX
$temp = $null
if (-not $pfx -and $env:DBW_SIGN_PFX_BASE64) {
  $dir = if ($env:RUNNER_TEMP) { $env:RUNNER_TEMP } else { $env:TEMP }
  $temp = Join-Path $dir ("dbw-sign-" + [guid]::NewGuid().ToString("N") + ".pfx")
  [IO.File]::WriteAllBytes($temp, [Convert]::FromBase64String($env:DBW_SIGN_PFX_BASE64))
  $pfx = $temp
}
if (-not $pfx) {
  Write-Host "No certificate (DBW_SIGN_PFX / DBW_SIGN_PFX_BASE64) – nothing is signed."
  exit 0
}
$tool = Find-SignTool
$args0 = @("sign", "/fd", "sha256", "/tr", $Timestamp, "/td", "sha256", "/f", $pfx)
if ($env:DBW_SIGN_PASSWORD) { $args0 += @("/p", $env:DBW_SIGN_PASSWORD) }
$args0 += @("/d", "Datakrator")

try {
  foreach ($f in $Files) {
    Write-Host "Signing $f"
    & $tool @args0 $f
    if ($LASTEXITCODE -ne 0) { throw "signtool failed for $f" }
    & $tool verify /pa /q $f
    if ($LASTEXITCODE -ne 0) { throw "the signature of $f is not valid" }
  }
} finally {
  if ($temp) { Remove-Item -Force $temp -ErrorAction SilentlyContinue }
}
