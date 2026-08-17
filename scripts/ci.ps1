# Continuous Integration (CI) Verification Script for Rate Limiter Gateway (PowerShell)
$ErrorActionPreference = "Stop"

$PYTHON = if (Test-Path ".\.venv\Scripts\python.exe") { ".\.venv\Scripts\python.exe" } else { "python" }

Write-Host "======================================================================" -ForegroundColor Cyan
Write-Host "STARTING AUTOMATED CI BUILD & INTEGRATION SUITE" -ForegroundColor Cyan
Write-Host "Using Python: $PYTHON" -ForegroundColor Cyan
Write-Host "======================================================================" -ForegroundColor Cyan

# Step 1: Run Pytest Test Suite
Write-Host "`n[CI Step 1/4] Executing Pytest Test Suite..." -ForegroundColor Yellow
& $PYTHON -m pytest
if ($LASTEXITCODE -ne 0) {
    Write-Host "[CI Error] Pytest suite failed!" -ForegroundColor Red
    exit 1
}
Write-Host "Pytest suite passed." -ForegroundColor Green

# Step 2: Test Database Seeding Script
Write-Host "`n[CI Step 2/4] Testing PostgreSQL Database Seeding..." -ForegroundColor Yellow
& $PYTHON scripts/init_db.py
if ($LASTEXITCODE -ne 0) {
    Write-Host "[CI Error] Database seeding failed!" -ForegroundColor Red
    exit 1
}
Write-Host "Database seeding verified." -ForegroundColor Green

# Step 3: Run Redis Memory Profiler Benchmark
Write-Host "`n[CI Step 3/4] Running Redis Memory Footprint Profiler..." -ForegroundColor Yellow
& $PYTHON tests/load/benchmark_memory.py
if ($LASTEXITCODE -ne 0) {
    Write-Host "[CI Error] Memory profiling benchmark failed!" -ForegroundColor Red
    exit 1
}
Write-Host "Memory profiling verified." -ForegroundColor Green

# Step 4: Run Latency & Throughput Benchmark Suite
Write-Host "`n[CI Step 4/4] Executing Latency Percentile & Throughput Benchmark..." -ForegroundColor Yellow
& $PYTHON scripts/run_benchmarks.py
if ($LASTEXITCODE -ne 0) {
    Write-Host "[CI Error] Throughput benchmark failed!" -ForegroundColor Red
    exit 1
}
Write-Host "Throughput benchmark verified." -ForegroundColor Green

Write-Host "`n======================================================================" -ForegroundColor Cyan
Write-Host "ALL CI VERIFICATION STEPS PASSED SUCCESSFULLY!" -ForegroundColor Cyan
Write-Host "======================================================================" -ForegroundColor Cyan
