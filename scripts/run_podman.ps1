# ==========================================================
# BRVA Agent - Podman-Only One-Click Deployment Helper (Windows)
# Handles: clean machine check -> Podman VM init/start -> .env init
#          -> Containerfile build -> run / test / Ollama probe
# ==========================================================

param (
    [string]$Mode = "--web",
    [string]$OllamaUrl = ""
)

$ErrorActionPreference = "Stop"
$ImageName = "aeroagent:v1"
$ContainerName = "aeroagent-app"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

Write-Host "=========================================================="
Write-Host "BRVA Agent - Podman One-Click Deployment Helper (Windows)"
Write-Host "=========================================================="

# 1. Verify Podman CLI is installed
if (-not (Get-Command podman -ErrorAction SilentlyContinue)) {
    Write-Host "[ERROR] Podman CLI was not found on PATH." -ForegroundColor Red
    Write-Host "Install Podman Desktop or run: winget install RedHat.Podman" -ForegroundColor Yellow
    exit 1
}

# Helper: run native commands whose stderr is expected without terminating in PS 5.1
function Invoke-PodmanSilent {
    param([string[]]$Arguments)
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $null = & podman @Arguments 2>&1
        return $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prevEap
    }
}

# 2. Ensure Podman Linux VM is initialized and running (clean Windows machine support)
$infoExit = Invoke-PodmanSilent -Arguments @("info")
if ($infoExit -ne 0) {
    Write-Host "[INFO] Podman engine is not ready. Checking Podman VM..." -ForegroundColor Yellow
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $machines = (& podman machine list --format "{{.Name}}" 2>$null)
    } finally {
        $ErrorActionPreference = $prevEap
    }
    if (-not $machines) {
        Write-Host "[INFO] No Podman VM found. Running 'podman machine init'..." -ForegroundColor Yellow
        podman machine init
        if ($LASTEXITCODE -ne 0) {
            Write-Host "[ERROR] 'podman machine init' failed." -ForegroundColor Red
            Write-Host "If you see HCS_E_HYPERV_NOT_INSTALLED: run 'wsl.exe --install --no-distribution' as Administrator, reboot, and confirm BIOS VT-x/SVM virtualization is enabled." -ForegroundColor Yellow
            exit 1
        }
    }
    Write-Host "[INFO] Starting Podman VM ('podman machine start')..." -ForegroundColor Yellow
    podman machine start
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[ERROR] 'podman machine start' failed." -ForegroundColor Red
        exit 1
    }
}

# 3. Ensure .env exists (auto-copy from .env.example on clean clone)
if (-not (Test-Path ".env") -and (Test-Path ".env.example")) {
    Copy-Item ".env.example" ".env"
    Write-Host "[INFO] Created .env from .env.example (zero-key offline mode works out of the box)." -ForegroundColor Yellow
}

$EnvArgs = @()
if (Test-Path ".env") {
    $EnvArgs = @("--env-file", ".env")
}
$CommonRunArgs = @(
    "--add-host=host.containers.internal:host-gateway",
    "-e", "NO_PROXY=localhost,127.0.0.1,192.168.0.216,host.containers.internal"
)

function Ensure-Image {
    $existsExit = Invoke-PodmanSilent -Arguments @("image", "exists", $ImageName)
    if ($existsExit -ne 0) {
        Write-Host "[INFO] Image '$ImageName' not found. Building from Containerfile..." -ForegroundColor Yellow
        podman build -t $ImageName -f Containerfile .
        if ($LASTEXITCODE -ne 0) {
            Write-Host "[ERROR] podman build failed." -ForegroundColor Red
            exit 1
        }
    }
}

switch ($Mode) {
    "--build" {
        Write-Host "[BUILD] Building image $ImageName from Containerfile..."
        podman build -t $ImageName -f Containerfile .
        if ($LASTEXITCODE -ne 0) { exit 1 }
        Write-Host "[OK] Build completed." -ForegroundColor Green
    }
    "--cli" {
        Ensure-Image
        Write-Host "[RUN] Launching BRVA Agent CLI inside Podman..."
        podman run -it --rm @CommonRunArgs @EnvArgs $ImageName python -m src.ui.cli
    }
    "--ollama-check" {
        Ensure-Image
        $TargetUrl = if ($OllamaUrl) { $OllamaUrl } else { "http://192.168.0.216:11434" }
        Write-Host "[CHECK] Probing Ollama server ($TargetUrl) from inside Podman container..."
        podman run --rm @CommonRunArgs @EnvArgs $ImageName python scripts/verify_ollama_evidence.py --base-url $TargetUrl
    }
    "--test" {
        Ensure-Image
        Write-Host "[TEST 1/3] Offline Unit Test Suite (177 tests; live tests require RUN_LIVE_TESTS=1)..."
        podman run --rm $ImageName python -m unittest discover tests -p "test_*.py"
        if ($LASTEXITCODE -ne 0) { exit 1 }
        Write-Host "[TEST 2/3] End-to-End Demo Scenarios (14 scenarios, mocked backend)..."
        podman run --rm $ImageName python scripts/demo_test_suite.py --mock-backend
        if ($LASTEXITCODE -ne 0) { exit 1 }
        Write-Host "[TEST 3/3] Reproducible Before/After Experiment (N=20)..."
        podman run --rm $ImageName python experiments/run_experiment.py
        if ($LASTEXITCODE -ne 0) { exit 1 }
        Write-Host "[OK] All container verification suites passed." -ForegroundColor Green
    }
    "--stop" {
        $null = Invoke-PodmanSilent -Arguments @("rm", "-f", $ContainerName)
        Write-Host "[OK] Stopped and removed container '$ContainerName'." -ForegroundColor Green
    }
    Default {
        Ensure-Image
        $null = Invoke-PodmanSilent -Arguments @("rm", "-f", $ContainerName)
        Write-Host "[RUN] Starting Streamlit Web UI on http://localhost:8501 ..."
        podman run -d --name $ContainerName -p 8501:8501 @CommonRunArgs @EnvArgs $ImageName | Out-Null
        if ($LASTEXITCODE -ne 0) {
            Write-Host "[ERROR] Failed to start container '$ContainerName'." -ForegroundColor Red
            exit 1
        }
        $ready = $false
        for ($i = 0; $i -lt 20; $i++) {
            Start-Sleep -Seconds 1
            try {
                # Use 127.0.0.1 to avoid Windows PowerShell 5.1 + Podman WSL2 IPv6 localhost reset
                $resp = Invoke-WebRequest -Uri "http://127.0.0.1:8501/_stcore/health" -UseBasicParsing -TimeoutSec 2 -ErrorAction Stop
                if ($resp.StatusCode -eq 200) {
                    $ready = $true
                    break
                }
            } catch {
                # still booting
            }
        }
        if ($ready) {
            Write-Host "[OK] BRVA Agent is running at http://127.0.0.1:8501 (or http://localhost:8501)" -ForegroundColor Green
        } else {
            Write-Host "[INFO] Container started. Check logs with: podman logs -f $ContainerName" -ForegroundColor Yellow
        }
        Write-Host "Stop command: .\scripts\run_podman.ps1 --stop"
    }
}
