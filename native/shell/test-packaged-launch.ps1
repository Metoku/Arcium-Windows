# Run from the shell crate after cargo build --release.
$ErrorActionPreference = 'Stop'
$package = New-Item -ItemType Directory -Path 'target/package' -Force
$exe = Copy-Item 'target/release/arcium-shell.exe' $package -PassThru

# On the build runner, a debug executable could accidentally find its hard-coded
# shader paths. Simulate a machine with only the distributed executable.
$metadata = cargo +stable metadata --locked --filter-platform x86_64-pc-windows-msvc --format-version 1 | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw 'Could not locate the GPUI package.' }
$gpui = @($metadata.packages | Where-Object name -eq 'gpui')
if ($gpui.Count -ne 1) { throw 'Expected one GPUI package.' }
$shaderDir = Join-Path (Split-Path $gpui[0].manifest_path) 'src/platform/windows'
$hidden = @()
$process = $null
try {
    foreach ($name in @('color_text_raster.hlsl', 'shaders.hlsl')) {
        $shader = Join-Path $shaderDir $name
        Move-Item -LiteralPath $shader -Destination "$shader.smoke-test"
        $hidden += $shader
    }
    $process = Start-Process -FilePath $exe.FullName -WorkingDirectory $package.FullName -NoNewWindow -PassThru
    $deadline = [DateTime]::UtcNow.AddSeconds(45)
    $expectedTitle = 'Arcium · GPUI prototype'
    do {
        Start-Sleep -Milliseconds 250
        $process.Refresh()
        if ($process.HasExited) { throw "Shell exited before opening its window ($($process.ExitCode))." }
        if ($process.MainWindowTitle -eq 'Failed to launch') { throw 'GPUI displayed its startup error dialog.' }
        if ($process.MainWindowTitle -eq $expectedTitle -and $process.Responding) { break }
    } while ([DateTime]::UtcNow -lt $deadline)
    if ($process.MainWindowTitle -ne $expectedTitle -or -not $process.Responding) {
        throw "Expected the Arcium window. Observed '$($process.MainWindowTitle)'."
    }
    python ./test-web-tabs.py ($process.MainWindowHandle.ToInt64())
    if ($LASTEXITCODE -ne 0) { throw 'Packaged web tab test failed.' }
    if (-not $process.CloseMainWindow() -or -not $process.WaitForExit(10000) -or $process.ExitCode -ne 0) {
        throw 'Shell window opened but did not close cleanly.'
    }
    Write-Host 'Verified the packaged Arcium window opened and closed with no external shader sources.'
} finally {
    try {
        if ($process -and -not $process.HasExited) { $process.Kill(); $process.WaitForExit() }
    } finally {
        foreach ($shader in $hidden) { Move-Item -LiteralPath "$shader.smoke-test" -Destination $shader }
    }
}
