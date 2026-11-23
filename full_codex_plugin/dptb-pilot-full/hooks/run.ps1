param(
  [Parameter(Mandatory = $true)]
  [ValidateSet("user-prompt", "pre-tool", "stop")]
  [string]$Mode
)
$ErrorActionPreference = "Stop"
$pluginRoot = if ($env:PLUGIN_ROOT) { $env:PLUGIN_ROOT } else { (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot "..")).Path }
. (Join-Path $pluginRoot "scripts\environment.ps1")
$runtimeEnvironment = Get-DptbEnvironment $pluginRoot
if (-not $env:PLUGIN_DATA) { $env:PLUGIN_DATA = Join-Path $runtimeEnvironment.Workspace ".dptb-pilot\hooks" }
$payload = [Console]::In.ReadToEnd()
$OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$payload | & $runtimeEnvironment.Python (Join-Path $pluginRoot "hooks\strict_science_policy.py") $Mode
exit $LASTEXITCODE

