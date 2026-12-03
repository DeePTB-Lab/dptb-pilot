param(
  [Parameter(ValueFromRemainingArguments = $true)]
  [string[]]$Arguments
)
$ErrorActionPreference = "Stop"
$pluginRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot "..")).Path
. (Join-Path $PSScriptRoot "environment.ps1")
$runtimeEnvironment = Get-DptbEnvironment $pluginRoot
& $runtimeEnvironment.Python -m runtime.cli @Arguments
exit $LASTEXITCODE

