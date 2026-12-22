<#
.SYNOPSIS
  Set Bajutsu up on Windows and run the web demo, in one command (docs/start/windows.md).

.DESCRIPTION
  Safe to run again: it installs only what is missing, and never updates or resets a checkout it
  finds. ASCII only, and no PowerShell 7 syntax, because Windows ships PowerShell 5.1.

.EXAMPLE
  irm https://raw.githubusercontent.com/bajutsu-e2e/bajutsu/main/scripts/setup_windows.ps1 | iex

.EXAMPLE
  .\scripts\setup_windows.ps1 -Route wsl
#>
param(
    [ValidateSet('native', 'wsl')]
    [string]$Route = 'native',
    # Where a native checkout goes. A run from inside a checkout uses that checkout instead.
    [string]$Directory = (Join-Path $HOME 'bajutsu'),
    # Leave the report closed, for a machine nobody is watching.
    [switch]$NoOpen,
    # The user inside Ubuntu. Empty takes the default user, and helps create one on a new Ubuntu.
    [string]$WslUser = '',
    # A branch or commit to check out inside WSL2. Empty keeps the default branch.
    [string]$Ref = ''
)

# In a function, so that a run through `iex` keeps its settings out of the caller's session.
function Install-Bajutsu {
    $ErrorActionPreference = 'Stop'
    # PowerShell 7 can turn a non-zero exit into an error, and some checks below expect one.
    $PSNativeCommandUseErrorActionPreference = $false
    $ProgressPreference = 'SilentlyContinue'
    $repository = 'https://github.com/bajutsu-e2e/bajutsu'
    $distribution = 'Ubuntu-24.04'

    function Write-Step([string]$Text) { Write-Host "`n==> $Text" -ForegroundColor Cyan }

    # PowerShell carries on after a program that exits non-zero.
    function Invoke-Checked([string]$What, [scriptblock]$Command) {
        $global:LASTEXITCODE = 0
        & $Command | Out-Host
        if ($LASTEXITCODE -ne 0) { throw "$What did not finish (exit code $LASTEXITCODE)." }
    }

    # An installer updates the saved PATH, never the one an open window already has.
    function Update-Path {
        $env:Path = @(
            $env:Path
            [Environment]::GetEnvironmentVariable('Path', 'Machine')
            [Environment]::GetEnvironmentVariable('Path', 'User')
        ) -join ';'
    }

    function Install-Tool([string]$Name, [string]$Id, [string]$Site) {
        if (Get-Command $Name -ErrorAction SilentlyContinue) { return }
        if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
            throw "$Name is missing, and so is winget. Install $Name from $Site, then run this again."
        }
        Write-Step "Installing $Name"
        Invoke-Checked "Installing $Name" {
            winget install --id $Id -e --source winget --silent `
                --accept-source-agreements --accept-package-agreements
        }
        Update-Path
        if (-not (Get-Command $Name -ErrorAction SilentlyContinue)) {
            throw "$Name is installed. Open a new PowerShell window and run this again."
        }
    }

    function Install-Native {
        Update-Path
        Install-Tool 'git' 'Git.Git' 'https://git-scm.com'
        Install-Tool 'uv' 'astral-sh.uv' 'https://docs.astral.sh/uv/'

        # $PSScriptRoot is empty when the script arrives through `iex`.
        $checkout = $Directory
        if ($PSScriptRoot -and (Test-Path (Join-Path $PSScriptRoot '..\pyproject.toml'))) {
            $checkout = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
        }
        if (-not (Test-Path (Join-Path $checkout 'pyproject.toml'))) {
            Write-Step "Cloning into $checkout"
            Invoke-Checked 'The clone' { git clone -q $repository $checkout }
        }

        Push-Location $checkout
        try {
            Write-Step 'Installing Bajutsu and Chromium'
            Invoke-Checked 'uv sync' { uv sync --extra web }
            Invoke-Checked 'The Chromium install' { uv run --no-sync playwright install chromium }
            Invoke-Demo
        }
        finally { Pop-Location }

        Write-Step 'Done'
        Write-Host "Bajutsu is in $checkout. Next: step 3 of Route A in docs/start/windows.md"
    }

    function Invoke-Demo {
        Write-Step 'Running the demo'
        $page = 'http://127.0.0.1:8787/index.html'
        $server = Start-Process uv -PassThru -WindowStyle Hidden -ArgumentList @(
            'run', '--no-sync', 'python', '-m', 'http.server', '8787',
            '--bind', '127.0.0.1', '--directory', 'demos/web/app'
        )
        try {
            $ready = $false
            foreach ($attempt in 1..60) {
                if ($server.HasExited) { throw 'The demo server stopped. Is port 8787 in use?' }
                try {
                    Invoke-WebRequest $page -UseBasicParsing -TimeoutSec 2 | Out-Null
                    $ready = $true
                    break
                }
                catch { Start-Sleep -Milliseconds 500 }
            }
            if (-not $ready) { throw "The demo server did not answer at $page." }
            Invoke-Checked 'The demo run' {
                uv run --no-sync bajutsu run --target web --backend web `
                    --config demos/web/demo.config.yaml --no-network `
                    --scenario demos/web/scenarios/smoke.yaml
            }
        }
        finally {
            # The tree, because `uv` starts Python as a child that outlives it.
            if (-not $server.HasExited) { taskkill /F /T /PID $server.Id | Out-Null }
        }
        $report = Get-ChildItem runs -Directory | Sort-Object LastWriteTime |
            Select-Object -Last 1 | ForEach-Object { Join-Path $_.FullName 'report.html' }
        Write-Host "Report: $report"
        if (-not $NoOpen) { Start-Process $report }
    }

    function Install-InWsl {
        # wsl.exe writes UTF-16 otherwise, which the comparison below would never match.
        $env:WSL_UTF8 = '1'
        if (@(wsl --list --quiet) -notcontains $distribution) {
            Write-Step "Installing $distribution in WSL2"
            Invoke-Checked 'The WSL2 install' { wsl --install $distribution --no-launch }
        }
        wsl -d $distribution -u root --exec true
        if ($LASTEXITCODE -ne 0) {
            throw 'WSL2 is installed but cannot start yet. Restart Windows, then run this again.'
        }

        $as = @()
        if ($WslUser) { $as = @('-u', $WslUser) }
        else {
            wsl -d $distribution -u root --exec id -u 1000 | Out-Null
            if ($LASTEXITCODE -ne 0) {
                Write-Step 'Create your Ubuntu user, then type: exit'
                wsl -d $distribution
                wsl -d $distribution -u root --exec id -u 1000 | Out-Null
                if ($LASTEXITCODE -ne 0) { throw 'Ubuntu has no user yet. Run this again and create one.' }
            }
        }
        # Quoted, because PowerShell 7 expands a bare ~ to the Windows home directory. No command
        # here holds a dollar sign or a double quote, which wsl.exe and PowerShell 5.1 rewrite.
        # Not named $Command: the block runs inside Invoke-Checked, whose own $Command would hide it.
        function Invoke-Linux([string]$What, [string]$Line) {
            Invoke-Checked $What { wsl -d $distribution @as --cd '~' --exec bash -c $Line }
        }

        Write-Step 'Installing the Linux tools'
        # As root through wsl.exe, which asks for no password.
        Invoke-Checked 'The package install' {
            wsl -d $distribution -u root --exec bash -c 'apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq make git curl unzip'
        }
        Invoke-Linux 'The uv install' 'test -x ~/.local/bin/uv || (set -o pipefail; curl -LsSf https://astral.sh/uv/install.sh | sh)'

        Write-Step 'Installing Bajutsu and Chromium'
        Invoke-Linux 'The clone' "test -e ~/bajutsu/pyproject.toml || git clone -q $repository ~/bajutsu"
        if ($Ref) {
            Invoke-Linux 'The checkout' "cd ~/bajutsu && git fetch -q origin $Ref && git checkout -q FETCH_HEAD"
        }
        Invoke-Linux 'uv sync' 'cd ~/bajutsu && ~/.local/bin/uv sync --extra web'
        $playwright = wsl -d $distribution @as --cd '~' --exec bash -c 'realpath bajutsu/.venv/bin/playwright'
        # Without bytecode, which root would leave in the user's environment for uv to trip over.
        Invoke-Checked 'The Chromium libraries' {
            wsl -d $distribution -u root --exec env PYTHONDONTWRITEBYTECODE=1 $playwright install-deps chromium
        }

        Write-Step 'Running the demo'
        # A login shell, for the PATH entry the uv installer added.
        Invoke-Checked 'The demo run' {
            wsl -d $distribution @as --cd '~' --exec bash -lc 'make -C bajutsu/demos/web e2e'
        }
        if (-not $NoOpen) {
            # explorer.exe reports 1 even when it opens the folder.
            wsl -d $distribution @as --cd '~' --exec bash -c 'cd bajutsu/runs && explorer.exe .'
        }

        Write-Step 'Done'
        Write-Host "Bajutsu is in ~/bajutsu inside $distribution. Open Ubuntu, then start the web UI:"
        Write-Host '  cd ~/bajutsu && make serve ARGS="--config demos/web/demo.config.yaml"'
    }

    if ($Route -eq 'wsl') { Install-InWsl } else { Install-Native }
    # A last command that exits non-zero, as explorer.exe does, is not this script's result.
    $global:LASTEXITCODE = 0
}

Install-Bajutsu
