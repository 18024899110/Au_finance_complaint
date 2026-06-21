#!/usr/bin/env bash
# AUS FinOps AI Copilot — first-time local environment setup
set -euo pipefail

echo "==> AUS FinOps AI Copilot — Local Setup"

# Check prerequisites
command -v docker &>/dev/null || { echo "ERROR: Docker not found"; exit 1; }
command -v python3 &>/dev/null || { echo "ERROR: Python 3 not found"; exit 1; }
command -v node &>/dev/null || { echo "ERROR: Node.js not found"; exit 1; }

echo "==> Starting infrastructure (PostgreSQL, Redis, MinIO)..."
cd infrastructure/docker
docker compose up -d postgres redis minio minio-init
echo "Waiting for services to be healthy..."
sleep 5
docker compose ps

echo ""
echo "==> Setting up API..."
cd ../../apps/api
if [ ! -f .env ]; then
    cp .env.example .env
    echo "  Created apps/api/.env — add your API keys before running"
fi
python3 -m venv .venv
source .venv/bin/activate
pip install -q -r requirements.txt

echo ""
echo "==> Setting up frontend..."
cd ../web
npm install --silent

echo ""
echo "==> Setting up worker..."
cd ../worker
if [ ! -f .env ]; then
    cp .env.example .env
fi

echo ""
echo "=========================================="
echo "Setup complete!"
echo ""
echo "Next steps:"
echo "  1. Edit apps/api/.env and add OPENAI_API_KEY or ANTHROPIC_API_KEY"
echo "  2. cd apps/api && source .venv/bin/activate && uvicorn app.main:app --reload"
echo "  3. cd apps/web && npm run dev"
echo "  4. Open http://localhost:3000"
echo "  5. API docs: http://localhost:8000/docs"
echo "=========================================="
