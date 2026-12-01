<#
.SYNOPSIS
Verify that a Windows PE binary (.exe / .dll) carries an Authenticode signature.

.DESCRIPTION
Used by Desktop Build after SignPath signs autoclip-desktop.exe and the NSIS
installer. For release-signing (-RequireValid), Windows must report Status=Valid.
For test-signing (SignPath's self-signed Test certificate 2026), Windows reports
Status=UnknownError because the test root is not in the runner's Trusted Root
store; in that mode we still fail closed if the file is unsigned, has a hash
mismatch, or has no SignerCertificate.
#>
param(
  [Parameter(Mandatory = $true)][string]$Path,
  [switch]$RequireValid
)

$ErrorActionPreference = 'Stop'

if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
  throw "File not found for Authenticode verification: $Path"
}

$resolved = (Resolve-Path -LiteralPath $Path).Path
$sig = Get-AuthenticodeSignature -LiteralPath $resolved

Write-Host "==> Authenticode signature check: $resolved"
Write-Host ("    Status:        {0}" -f $sig.Status)
Write-Host ("    StatusMessage: {0}" -f $sig.StatusMessage)
if ($sig.SignerCertificate) {
  Write-Host ("    Subject:       {0}" -f $sig.SignerCertificate.Subject)
  Write-Host ("    Issuer:        {0}" -f $sig.SignerCertificate.Issuer)
  Write-Host ("    Thumbprint:    {0}" -f $sig.SignerCertificate.Thumbprint)
}
if ($sig.TimeStamperCertificate) {
  Write-Host ("    Timestamp:     {0}" -f $sig.TimeStamperCertificate.Subject)
}

if (-not $sig.SignerCertificate) {
  throw "Authenticode verification failed (no SignerCertificate; status=$($sig.Status)): $resolved"
}

if ($sig.Status -eq 'HashMismatch' -or $sig.Status -eq 'NotSigned' -or $sig.Status -eq 'NotSupportedFileFormat') {
  throw "Authenticode verification failed (status=$($sig.Status)): $resolved"
}

if ($RequireValid -and $sig.Status -ne 'Valid') {
  throw "Authenticode verification failed (release policy requires Status=Valid, got $($sig.Status): $($sig.StatusMessage)): $resolved"
}

Write-Host "OK: Authenticode signature verified ($($sig.Status))"
