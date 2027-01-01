# Builds the Windows installer: dist\resonite-mcp-<version>-setup.exe
# Pages -> backend exe (tested over HTTP and stdio) -> app and installer.
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$RepoName = "resonite-mcp" # not the folder name: a git worktree has another one
$Triple = "x86_64-pc-windows-msvc"
$ResourceDir = "$PSScriptRoot\resources"
$DevDir = "$PSScriptRoot\binaries"
$DistDir = "$Root\dist"
$Python = "$Root\.venv\Scripts\python.exe"
New-Item -ItemType Directory -Force -Path $ResourceDir, $DevDir, $DistDir | Out-Null

$Conf = Get-Content "$PSScriptRoot\tauri.conf.json" -Raw | ConvertFrom-Json
$Version = $Conf.version
Write-Host "=== $RepoName $Version installer ===" -ForegroundColor Cyan

# Step 0: one port in the shell, the pages and the CSP, and it is not the dev port 10979.
$Port = [regex]::Match((Get-Content "$PSScriptRoot\src\backend.rs" -Raw), 'const BACKEND_PORT: u16 = (\d+);').Groups[1].Value
$ApiBase = "http://127.0.0.1:$Port"
if (-not $Port -or $Port -eq "10979") { throw "backend.rs: BACKEND_PORT is '$Port'" }
if (-not $Conf.app.security.csp.Contains($ApiBase)) { throw "The CSP in tauri.conf.json does not allow $ApiBase" }
Write-Host "  Port of the installed app: $Port"

# Step 1: pages (the build script also runs the type check)
Write-Host "-> [1/4] Pages..." -ForegroundColor Yellow
Push-Location "$Root\web_sota"
try {
    if (-not (Test-Path "node_modules")) { npm ci; if ($LASTEXITCODE -ne 0) { throw "npm ci failed" } }
    npm run build
    if ($LASTEXITCODE -ne 0) { throw "Building the pages failed" }
} finally { Pop-Location }
$baked = @(Get-ChildItem "$Root\web_sota\dist\assets" -Filter *.js | Where-Object { (Get-Content $_.FullName -Raw).Contains($ApiBase) })
if ($baked.Count -eq 0) { throw "The pages do not contain $ApiBase, every page would be dead" }

# Step 2: backend exe. PyInstaller of this project's venv, never a global one.
Write-Host "-> [2/4] Backend exe..." -ForegroundColor Yellow
$Pyi = "$Root\.venv\Scripts\pyinstaller.exe"
if (-not (Test-Path $Pyi)) { throw "$Pyi is missing: run 'uv sync'" }
$Exe = "$DistDir\$RepoName-backend.exe"
Remove-Item $Exe -Force -ErrorAction SilentlyContinue
Push-Location $Root
try {
    & $Pyi "$RepoName-backend.spec" --clean --noconfirm
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed ($LASTEXITCODE)" }
} finally { Pop-Location }

# Test it on a free port, with a data folder of its own.
$listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, 0)
$listener.Start(); $testPort = $listener.LocalEndpoint.Port; $listener.Stop()
$testDir = Join-Path ([IO.Path]::GetTempPath()) "resonite-mcp-smoke-$testPort"
New-Item -ItemType Directory -Force -Path $testDir | Out-Null
$saved = @{ MCP_PORT = $env:MCP_PORT; RESONITE_MCP_DATA_DIR = $env:RESONITE_MCP_DATA_DIR }
$env:MCP_PORT = "$testPort"; $env:RESONITE_MCP_DATA_DIR = "$testDir\data"
$proc = Start-Process $Exe -PassThru -NoNewWindow -WorkingDirectory $testDir `
    -RedirectStandardOutput "$testDir\out.log" -RedirectStandardError "$testDir\err.log"
$env:MCP_PORT = $saved.MCP_PORT; $env:RESONITE_MCP_DATA_DIR = $saved.RESONITE_MCP_DATA_DIR
$url = "http://127.0.0.1:$testPort"
$health = $null; $diag = $null; $worlds = $null
try {
    $deadline = (Get-Date).AddSeconds(120)
    while (-not $health -and -not $proc.HasExited -and (Get-Date) -lt $deadline) {
        Start-Sleep -Seconds 1
        try { $health = Invoke-RestMethod "$url/health" -TimeoutSec 3 } catch { }
    }
    if ($health) {
        $diag = Invoke-RestMethod "$url/api/v1/diagnostics" -TimeoutSec 20
        $worlds = Invoke-RestMethod "$url/api/worlds/wonderful" -TimeoutSec 20
    }
} finally {
    # The whole tree: a one-file exe is a launcher, the server is its child.
    if (-not $proc.HasExited) { & taskkill.exe /F /T /PID $proc.Id 2>$null | Out-Null }
}
if (-not $health) { throw "The backend exe never answered /health:`n$(Get-Content "$testDir\err.log" -Raw)" }
if ($diag.data.version -ne $Version) { throw "The backend exe reports version $($diag.data.version), expected $Version" }
if ($diag.data.tool_count -lt 80) { throw "The backend exe lists only $($diag.data.tool_count) tools" }
if (@($worlds.worlds).Count -lt 1) { throw "The backend exe has no curated worlds (data files missing?)" }
Write-Host "  HTTP: version $Version, $($diag.data.tool_count) tools, $(@($worlds.worlds).Count) curated worlds" -ForegroundColor Green

$probe = "D:\Dev\repos\mcp-central-docs\scripts\mcp-stdio-probe.py"
if (Test-Path $probe) {
    & $Python $probe $Exe --stdio
    if ($LASTEXITCODE -ne 0) {
        # The probe gives up after 90 s, which a start on a busy PC can take.
        Write-Host "  No answer over stdio, second and last try..." -ForegroundColor DarkYellow
        & $Python $probe $Exe --stdio
    }
    if ($LASTEXITCODE -ne 0) { throw "The backend exe does not speak MCP over stdio" }
} else {
    Write-Host "  WARNING: $probe not found, stdio not tested" -ForegroundColor DarkYellow
}
Start-Sleep -Seconds 1
Remove-Item $testDir -Recurse -Force -ErrorAction SilentlyContinue

# Step 3: into the app
Write-Host "-> [3/4] Embedding..." -ForegroundColor Yellow
Copy-Item $Exe "$ResourceDir\$RepoName-backend.exe" -Force
Copy-Item $Exe "$DevDir\$RepoName-backend-$Triple.exe" -Force
Copy-Item "$Root\.env.example" "$ResourceDir\.env.example" -Force # never .env: it holds keys
Write-Host "  Backend: $([math]::Round((Get-Item $Exe).Length / 1MB, 1)) MB"

# Step 4: app and installer
Write-Host "-> [4/4] Installer..." -ForegroundColor Yellow
$env:Path = "$env:USERPROFILE\.cargo\bin;$env:Path"
Push-Location $PSScriptRoot
try {
    if (-not (Test-Path "node_modules")) { npm ci; if ($LASTEXITCODE -ne 0) { throw "npm ci failed" } }
    npm run build -- --bundles nsis
    if ($LASTEXITCODE -ne 0) { throw "Tauri build failed ($LASTEXITCODE)" }
} finally { Pop-Location }
$shell = "$PSScriptRoot\target\release\$RepoName-native.exe"
if ([Text.Encoding]::ASCII.GetString([IO.File]::ReadAllBytes($shell)).Contains("VCRUNTIME140.dll")) {
    throw "$shell needs VCRUNTIME140.dll and would not start on a clean PC (see .cargo\config.toml)"
}
$built = Get-Item "$PSScriptRoot\target\release\bundle\nsis\$($Conf.productName)_${Version}_x64-setup.exe"
$shipped = "$DistDir\$RepoName-$Version-setup.exe"
Copy-Item $built.FullName $shipped -Force
# A backend copy next to the app would be used instead of the bundled one.
Remove-Item "$PSScriptRoot\target\release\$RepoName-backend.exe" -Force -ErrorAction SilentlyContinue

Write-Host "=== Done: $shipped ($([math]::Round((Get-Item $shipped).Length / 1MB, 1)) MB) ===" -ForegroundColor Green
Write-Host "SHA-256 $((Get-FileHash $shipped -Algorithm SHA256).Hash)"
