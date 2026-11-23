param(
  [string]$CodexPluginsRoot = "$HOME\.codex\plugins",
  [switch]$Copy,
  [string]$PythonPath,
  [string]$Workspace,
  [switch]$CheckOnly,
  [switch]$NonInteractive,
  [switch]$SkipCodex
)
$ErrorActionPreference = "Stop"
$source = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$target = Join-Path $CodexPluginsRoot "dptb-pilot-full"
if ($Copy) {
  New-Item -ItemType Directory -Force -Path $CodexPluginsRoot | Out-Null
  if (Test-Path $target) { throw "Target already exists: $target" }
  Copy-Item -LiteralPath $source -Destination $target -Recurse
  Write-Output "Copied DPTB Pilot Full to $target. Run setup.bat in the original repository to configure and install."
} else {
  $setupArgs = @{}
  foreach ($name in @('PythonPath', 'Workspace', 'CheckOnly', 'NonInteractive', 'SkipCodex')) {
    if ($PSBoundParameters.ContainsKey($name)) { $setupArgs[$name] = $PSBoundParameters[$name] }
  }
  & (Join-Path $PSScriptRoot 'setup.ps1') @setupArgs
  exit $LASTEXITCODE
}
