param([switch]$OneDir, [string]$Tag)

$ErrorActionPreference = 'Stop'
$python = '.\build\venv\Scripts\python.exe'

function Invoke-BuildPython {
    & $python @args
    if ($LASTEXITCODE -ne 0) { throw "Build step failed: python $args" }
}

Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    if (-not (Test-Path $python)) {
        py -3.15 -m venv build\venv
        if ($LASTEXITCODE -ne 0) { throw 'Could not create the Python 3.15 build environment.' }
    }
    Invoke-BuildPython -c "import sys, sysconfig, tkinter; sys.exit(0 if sys.version_info[:2] == (3, 15) and sysconfig.get_platform() == 'win-amd64' else 'Expected Python 3.15 for Windows x64')"
    $versionArgs = @()
    if ($Tag) { $versionArgs = @('--tag', $Tag) }
    $version = Invoke-BuildPython scripts/release_version.py @versionArgs
    Write-Host "Building CTRE Chaos Voting $version"
    Invoke-BuildPython -m pip install --disable-pip-version-check -r requirements-build.txt
    Invoke-BuildPython -m ruff check .
    Invoke-BuildPython -m pytest -q

    $options = @('--', '--version', $version)
    $output = 'dist\CTREChaosVoting.exe'
    if ($OneDir) {
        $options += '--onedir'
        $output = 'dist\CTREChaosVoting\CTREChaosVoting.exe'
    }
    Invoke-BuildPython -m PyInstaller --noconfirm --log-level WARN --workpath build\pyinstaller packaging\chaos_voting.spec @options

    $exe = Get-Item -LiteralPath $output
    $info = $exe.VersionInfo
    if ($info.FileVersion -ne $version -or $info.ProductVersion -ne $version) {
        throw "Executable version does not match $version"
    }
    if (-not $OneDir) {
        $hash = (Get-FileHash -LiteralPath $output -Algorithm SHA256).Hash.ToLowerInvariant()
        # Use LF for sha256sum on the Linux release runner.
        "$hash  $($exe.Name)`n" | Set-Content -NoNewline -Encoding ascii -LiteralPath "$output.sha256"
        Write-Host "SHA256 $hash"
    }
    Write-Host ("{0} ({1:N2} MiB)" -f $exe.FullName, ($exe.Length / 1MB))
} finally {
    Pop-Location
}
