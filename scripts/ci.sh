#!/usr/bin/env bash
# Continuous Integration (CI) Verification Script for Rate Limiter Gateway (Bash)
set -e

PYTHON="python"
if [ -f "./.venv/bin/python" ]; then
    PYTHON="./.venv/bin/python"
elif [ -f "./.venv/Scripts/python.exe" ]; then
    PYTHON="./.venv/Scripts/python.exe"
fi

echo "======================================================================"
echo "🚀 STARTING AUTOMATED CI BUILD & INTEGRATION SUITE"
echo "Using Python: $PYTHON"
echo "======================================================================"

echo -e "\n[CI Step 1/4] Executing Pytest Test Suite..."
$PYTHON -m pytest

echo -e "\n[CI Step 2/4] Testing PostgreSQL Database Seeding..."
$PYTHON scripts/init_db.py

echo -e "\n[CI Step 3/4] Running Redis Memory Footprint Profiler..."
$PYTHON tests/load/benchmark_memory.py

echo -e "\n[CI Step 4/4] Executing Latency Percentile & Throughput Benchmark..."
$PYTHON scripts/run_benchmarks.py

echo -e "\n======================================================================"
echo "🎉 ALL CI VERIFICATION STEPS PASSED SUCCESSFULLY!"
echo "======================================================================"
