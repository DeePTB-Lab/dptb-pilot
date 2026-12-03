param(
    [string]$PythonPath,
    [string]$Workspace,
    [switch]$CheckOnly,
    [switch]$NonInteractive,
    [switch]$InstallDependencies,
    [switch]$SkipCodex,
    [switch]$PrepareRag,
    [string]$CodexPath,
    [string]$KnowledgeRepoUrl
)
$ErrorActionPreference = 'Stop'
$utf8 = New-Object System.Text.UTF8Encoding($false)
[Console]::InputEncoding = $utf8
[Console]::OutputEncoding = $utf8
$OutputEncoding = $utf8
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
if ($KnowledgeRepoUrl) { $env:DPTB_PILOT_KNOWLEDGE_REPO_URL = $KnowledgeRepoUrl }
. (Join-Path $PSScriptRoot 'environment.ps1')
try {
    $repo = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..\..')).Path
    if (-not (Test-Path -LiteralPath (Join-Path $repo 'pyproject.toml'))) { throw 'Keep the full repository and run its setup.bat, not a cached copy.' }
    $Workspace = Select-DptbWorkspace -Value $Workspace -CurrentDirectory (Get-Location).Path -NonInteractive:$NonInteractive
    $previous = $null
    $configFile = Join-Path $Workspace '.dptb-pilot\config.local.json'
    if (Test-Path -LiteralPath $configFile) {
        $previous = Get-Content -Raw -Encoding UTF8 -LiteralPath $configFile | ConvertFrom-Json
    }
    $defaultPython = $null
    foreach ($candidate in @($PythonPath, $(if ($previous) { $previous.python_path }), $env:DPTB_PILOT_PYTHON, $env:CONDA_PREFIX, $env:VIRTUAL_ENV, (Join-Path $repo '.venv'))) {
        $defaultPython = Resolve-DptbPython $candidate $repo
        if ($defaultPython) { break }
    }
    Write-Host ''
    Write-Host 'DPTB Pilot Full - Setup / Python environment check'
    Write-Host 'Paste an existing Conda/venv directory or python.exe path. No activation needed.'
    while ($true) {
        $chosen = if ($PythonPath) { $PythonPath } elseif ($NonInteractive) { $defaultPython } else { Read-Host "Python environment [$defaultPython]" }
        if (-not $chosen) { $chosen = $defaultPython }
        $python = Resolve-DptbPython $chosen $repo
        if ($python) {
            Set-DptbPythonPath $python
            & $python -c 'import sys; print(sys.executable); print(sys.version.split()[0]); sys.exit(0 if sys.version_info >= (3,11) else 1)'
            if ($LASTEXITCODE -eq 0) { break }
        }
        if ($NonInteractive -or $PythonPath) { throw 'Python 3.11+ is required. Supply an existing environment directory with -PythonPath.' }
        Write-Host 'Cannot run Python 3.11+ from this path. Please enter another environment.' -ForegroundColor Yellow
    }
    $arguments = @((Join-Path $PSScriptRoot 'setup.py'), '--repo-root', $repo, '--workspace', $Workspace)
    if ($CheckOnly) { $arguments += '--check-only' }
    if ($NonInteractive) { $arguments += '--non-interactive' }
    if ($InstallDependencies) { $arguments += '--install-dependencies' }
    if ($SkipCodex) { $arguments += '--skip-codex' }
    if ($PrepareRag) { $arguments += '--prepare-rag' }
    if ($CodexPath) { $arguments += @('--codex-path', $CodexPath) }
    & $python @arguments
    exit $LASTEXITCODE
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
}
