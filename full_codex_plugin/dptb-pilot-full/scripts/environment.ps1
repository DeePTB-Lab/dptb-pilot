# Shared by the launcher, hooks, and setup. Compatible with Windows PowerShell 5.1.
function Read-DptbEditablePath {
    param([string]$Prompt, [string]$DefaultValue)
    # Read-Host cannot prefill its input buffer. Edit a real console buffer when
    # available, and retain a simple Enter-to-accept prompt for redirected input.
    if ([Console]::IsInputRedirected -or [Console]::IsOutputRedirected) {
        $value = Read-Host "$Prompt [$DefaultValue]"
        if ($value) { return $value }
        return $DefaultValue
    }
    Write-Host $Prompt
    Write-Host 'Edit with arrows/Home/End, Ctrl+A to clear, Enter to confirm.'
    $value = $DefaultValue
    $position = $value.Length
    $top = [Console]::CursorTop
    $previousLength = 0
    while ($true) {
        $width = [Console]::BufferWidth
        $rows = [Math]::Floor(([Math]::Max($value.Length, $previousLength) + 2) / $width) + 1
        if ($top + $rows -ge [Console]::BufferHeight) {
            [Console]::SetCursorPosition(0, [Console]::BufferHeight - 1)
            [Console]::WriteLine()
            $top = [Math]::Max(0, $top - 1)
        }
        [Console]::SetCursorPosition(0, $top)
        [Console]::Write('> ' + $value + (' ' * [Math]::Max(0, $previousLength - $value.Length)))
        [Console]::SetCursorPosition(($position + 2) % $width, $top + [Math]::Floor(($position + 2) / $width))
        $previousLength = $value.Length
        $key = [Console]::ReadKey($true)
        if ($key.Key -eq 'Enter') { [Console]::WriteLine(); return $value }
        if ($key.Key -eq 'A' -and ($key.Modifiers -band [ConsoleModifiers]::Control)) { $value = ''; $position = 0; continue }
        switch ($key.Key) {
            'LeftArrow' { $position = [Math]::Max(0, $position - 1) }
            'RightArrow' { $position = [Math]::Min($value.Length, $position + 1) }
            'Home' { $position = 0 }
            'End' { $position = $value.Length }
            'Backspace' { if ($position -gt 0) { $value = $value.Remove($position - 1, 1); $position-- } }
            'Delete' { if ($position -lt $value.Length) { $value = $value.Remove($position, 1) } }
            default { if (-not [char]::IsControl($key.KeyChar)) { $value = $value.Insert($position, [string]$key.KeyChar); $position++ } }
        }
    }
}

function Select-DptbWorkspace {
    param([string]$Value, [string]$CurrentDirectory, [switch]$NonInteractive)
    $defaultValue = if ($Value) { $Value } else { $CurrentDirectory }
    while ($true) {
        $raw = if ($NonInteractive) { $defaultValue } else { Read-DptbEditablePath 'Workspace directory' $defaultValue }
        try {
            if ([string]::IsNullOrWhiteSpace($raw)) { $raw = $defaultValue }
            $raw = [Environment]::ExpandEnvironmentVariables($raw.Trim().Trim('"').Trim("'"))
            if ($raw.StartsWith('~')) { $raw = Join-Path $env:USERPROFILE $raw.Substring(1).TrimStart('\', '/') }
            if (-not [IO.Path]::IsPathRooted($raw)) { $raw = Join-Path $CurrentDirectory $raw }
            $resolved = [IO.Path]::GetFullPath($raw)
            if (Test-Path -LiteralPath $resolved -PathType Leaf) { throw 'Workspace must be a directory, not a file.' }
            if ($NonInteractive) { return $resolved }
            Write-Host "Selected workspace: $resolved"
            if (-not (Test-Path -LiteralPath $resolved)) { Write-Host 'This directory will be created when saving configuration (not in check-only mode).' }
            $answer = Read-Host 'Use this workspace? [Y/n]'
            if ($answer -notmatch '^(n|no)$') { return $resolved }
            $defaultValue = $resolved
        } catch {
            if ($NonInteractive) { throw }
            Write-Host $_.Exception.Message -ForegroundColor Yellow
        }
    }
}

function Resolve-DptbPython {
    param([string]$Value, [string]$BasePath = (Get-Location).Path)
    if (-not $Value) { return $null }
    $valuePath = [Environment]::ExpandEnvironmentVariables($Value.Trim().Trim('"').Trim("'"))
    if ($valuePath.StartsWith('~')) { $valuePath = Join-Path $env:USERPROFILE $valuePath.Substring(1).TrimStart('\', '/') }
    if (-not [IO.Path]::IsPathRooted($valuePath)) { $valuePath = Join-Path $BasePath $valuePath }
    foreach ($candidate in @($valuePath, (Join-Path $valuePath 'python.exe'), (Join-Path $valuePath 'Scripts\python.exe'), (Join-Path $valuePath 'bin\python'))) {
        if (Test-Path -LiteralPath $candidate -PathType Leaf) {
            if ([IO.Path]::GetFileName($candidate) -match '^python(?:3(?:\.\d+)?)?(?:\.exe)?$') {
                return (Resolve-Path -LiteralPath $candidate).Path
            }
        }
    }
    return $null
}

function Set-DptbPythonPath {
    param([string]$Python)
    $prefix = Split-Path -Parent $Python
    if ((Split-Path -Leaf $prefix) -in @('Scripts', 'bin')) { $prefix = Split-Path -Parent $prefix }
    $directories = @($prefix, (Join-Path $prefix 'Library\bin'), (Join-Path $prefix 'Scripts'), (Join-Path $prefix 'bin')) | Where-Object { Test-Path -LiteralPath $_ -PathType Container }
    $env:PATH = ($directories -join [IO.Path]::PathSeparator) + [IO.Path]::PathSeparator + $env:PATH
}

function Get-DptbEnvironment {
    param([string]$PluginRoot)
    $workspaceValue = if ($env:DPTB_PILOT_WORKSPACE) { $env:DPTB_PILOT_WORKSPACE } elseif ($env:CODEX_WORKSPACE_ROOT) { $env:CODEX_WORKSPACE_ROOT } else { (Get-Location).Path }
    $workspace = (Resolve-Path -LiteralPath $workspaceValue).Path
    $configPath = if ($env:DPTB_PILOT_CONFIG) { $env:DPTB_PILOT_CONFIG } else { Join-Path $workspace '.dptb-pilot\config.local.json' }
    $config = $null
    if (Test-Path -LiteralPath $configPath) {
        $config = Get-Content -Raw -Encoding UTF8 -LiteralPath $configPath | ConvertFrom-Json
    }
    $python = Resolve-DptbPython $env:DPTB_PILOT_PYTHON $workspace
    if (-not $python -and $config) { $python = Resolve-DptbPython $config.python_path $workspace }
    if (-not $python) {
        $command = Get-Command python -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($command) { $python = $command.Source }
    }
    if (-not $python) { throw 'Python not configured. Run setup.bat and select your existing environment.' }
    $repo = $null
    foreach ($candidate in @($env:DPTB_PILOT_REPO_ROOT, $(if ($config) { $config.repository_root }), (Join-Path $PluginRoot '..\..'))) {
        if ($candidate -and (Test-Path -LiteralPath (Join-Path $candidate 'dptb_pilot\__init__.py'))) {
            $repo = (Resolve-Path -LiteralPath $candidate).Path
            break
        }
    }
    if (-not $repo) { throw 'DPTB repository not found. Run setup.bat for this workspace again.' }
    Set-DptbPythonPath $python
    $env:PYTHONUTF8 = '1'
    $env:PYTHONIOENCODING = 'utf-8'
    $env:PYTHONPATH = (@($PluginRoot, $repo, $env:PYTHONPATH) -join [IO.Path]::PathSeparator)
    $env:DPTB_PILOT_REPO_ROOT = $repo
    $env:DPTB_PILOT_LOCAL_MODE = '1'
    $env:DPTB_PILOT_WORKSPACE = $workspace
    return @{ Python = $python; Repository = $repo; Workspace = $workspace }
}
