$ErrorActionPreference = 'Stop'

Push-Location -LiteralPath $PSScriptRoot
try {
    $buildDir = Join-Path $PSScriptRoot 'build'
    $venvDir = Join-Path $buildDir 'venv'
    $python = Join-Path $venvDir 'Scripts\python.exe'
    $distDir = Join-Path $PSScriptRoot 'dist'
    $binaryName = 'FiredUpLynx Stream Chat - Configurable'

    if (-not (Test-Path -LiteralPath $python)) {
        $launcher = Get-Command py.exe -ErrorAction SilentlyContinue
        if ($launcher) {
            & $launcher.Source -3.12 -m venv $venvDir
        } else {
            $foundPython = Get-Command python.exe -ErrorAction SilentlyContinue
            if (-not $foundPython) { throw 'Install Python 3.12 for Windows to build the chat.' }
            & $foundPython.Source -c 'import sys; sys.exit(sys.version_info[:2] != (3, 12))'
            if ($LASTEXITCODE -ne 0) { throw 'The build requires Python 3.12.' }
            & $foundPython.Source -m venv $venvDir
        }
        if ($LASTEXITCODE -ne 0) { throw 'Could not create the Python 3.12 build environment.' }
    }

    & $python -c 'import sys; sys.exit(sys.version_info[:2] != (3, 12))'
    if ($LASTEXITCODE -ne 0) { throw 'The existing build environment must use Python 3.12.' }
    & $python -m pip --disable-pip-version-check install --requirement 'requirements.txt' 'pyinstaller==6.22.3'
    if ($LASTEXITCODE -ne 0) { throw 'Could not install the build dependencies.' }

    $logo = Join-Path $PSScriptRoot 'lynx-header.svg'
    $entry = Join-Path $PSScriptRoot 'chat_overlay.pyw'
    $versionFile = Join-Path $buildDir 'windows-version.txt'
    $version = & $python -B 'chat_version.py' $versionFile
    if ($LASTEXITCODE -ne 0) { throw 'Could not generate the Windows version resource.' }
    $argsForBuild = @(
        '--noconfirm', '--onefile', '--windowed',
        '--name', $binaryName,
        '--icon', (Join-Path $PSScriptRoot 'chat.ico'),
        '--version-file', $versionFile,
        '--add-data', "${logo};.",
        '--workpath', (Join-Path $buildDir 'pyinstaller'),
        '--specpath', (Join-Path $buildDir 'spec'),
        '--distpath', $distDir,
        '--hidden-import', 'PyQt6.QtSvg',
        '--recursive-copy-metadata', 'TikTokLive',
        '--copy-metadata', 'betterproto2',
        $entry
    )
    & $python -m PyInstaller @argsForBuild
    if ($LASTEXITCODE -ne 0) { throw 'PyInstaller could not build the Windows executable.' }
    $binary = Join-Path $distDir "$binaryName.exe"
    if (-not (Test-Path -LiteralPath $binary -PathType Leaf)) { throw 'The executable is missing.' }
    $properties = [Diagnostics.FileVersionInfo]::GetVersionInfo($binary)
    if ($properties.ProductVersion -ne $version -or $properties.FileVersion -ne "$version.0") {
        throw 'The packaged version does not match chat_version.py.'
    }
    $check = Start-Process -FilePath $binary -ArgumentList '--check-build' -WindowStyle Hidden -Wait -PassThru
    if ($check.ExitCode -ne 0) { throw "Packaged offline check failed ($($check.ExitCode))." }
    Write-Host "Built and verified $binary ($version)"
} finally {
    Pop-Location
}
