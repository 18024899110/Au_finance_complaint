# Local Reranker Evaluation Runtime

The second-stage reranker is fixed for development evaluation as self-hosted
`BAAI/bge-reranker-v2-m3`. This container is an isolated evaluation dependency, not an Agent,
Milvus Worker, active Retrieval Service, or feature activation mechanism.

## Security Boundaries

- The runtime probe has no network. The Gold Set runner is a separate one-shot mode that joins only
  `milvus-host`; it can reach the evaluation Collection and the explicitly configured DashScope
  embedding endpoint, but not PostgreSQL, Redis, application MinIO, the API, or the normal worker
  network.
- Only evaluation-only Milvus admin/retrieval credentials and DashScope embedding credentials are
  passed to the runner. It receives no PostgreSQL, Redis, application object-storage, browser, or
  Milvus root credentials.
- The runner accepts only an `eval_retrieval_gold_*` Collection, requires `--confirm-network`, and
  never creates or switches a production Alias. Its corpus is synthetic and copied into the image.
- The runtime probe does not load a model, download weights, receive queries, or receive Case data.
- It exposes no host port, runs as a non-root user, uses a read-only root filesystem, and has no
  capability to enable a feature.
- The application reranker adapter accepts only a bounded, PostgreSQL-authoritative candidate set;
  it rejects CPU and online-provider fallback.

## Build And Probe

Run these commands from the Greenfield project root after Docker GPU passthrough has been verified:

```powershell
docker compose --profile reranker-evaluation build reranker-evaluation
docker compose --profile reranker-evaluation run --rm reranker-evaluation
```

Expected output is content-free JSON with `status=passed`, `cuda_available=true`, the fixed PyTorch
version, CUDA version, and device metadata. It is only a dependency/GPU compatibility result and
cannot activate retrieval.

## Controlled Model Provisioning

Do not set `RERANKER_MODEL_PATH` or run `run_local_reranker_probe.py --confirm-local-model` until
the image build and this runtime probe pass. The next step must record the exact Hugging Face commit,
file inventory and SHA-256 hashes in a private manifest before a read-only model directory is mounted
into the evaluation container. The runtime must use `local_files_only=True` and
`trust_remote_code=False`.

The current pinned-source manifest is `artifacts/private/reranker-model-manifest-20260830.json`.
After that, run only the synthetic reranker probe. Because the container root filesystem is read-only,
mount the host-only private result directory explicitly when retaining the JSON result:

```powershell
$modelPath = Join-Path (Get-Location) "artifacts/private/models/bge-reranker-v2-m3-953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e"
$resultPath = Join-Path (Get-Location) "artifacts/private/reranker-probes"
New-Item -ItemType Directory -Force -Path $resultPath | Out-Null
docker compose --env-file .env.example --profile reranker-evaluation run --rm `
  -e RERANKER_MODEL_ID=BAAI/bge-reranker-v2-m3 `
  -e RERANKER_MODEL_PATH=/models `
  -e RERANKER_DEVICE=cuda `
  -v "${modelPath}:/models:ro" `
  -v "${resultPath}:/results" `
  reranker-evaluation python3 scripts/evaluation/run_local_reranker_probe.py `
  --confirm-local-model --write-private-result --output-dir /results
```

The probe is still synthetic and non-activating. Retrieval Gold Set execution additionally needs
DashScope embedding, isolated Milvus collections, PostgreSQL authority validation, hard-security
tests, latency/capacity evidence and the approvals required by Plan 09.

## Controlled Retrieval Gold Set Runner

After the probe passes, mount the pinned model and a host-only result directory. The runner uses the
same image but a different command, joins only `milvus-host`, and talks to Milvus by its Compose DNS
name. The DashScope URL must be an explicitly configured OpenAI-compatible endpoint; no model or
credential is downloaded or inferred by the container.

```powershell
$modelPath = Join-Path (Get-Location) "artifacts/private/models/bge-reranker-v2-m3-953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e"
$resultPath = Join-Path (Get-Location) "artifacts/private/retrieval-goldset-runs"
New-Item -ItemType Directory -Force -Path $resultPath | Out-Null

docker compose --env-file .env --profile reranker-evaluation build reranker-evaluation
docker compose --env-file .env --profile reranker-evaluation run --rm `
  -e MILVUS_URI=http://milvus:19530 `
  -e RERANKER_MODEL_ID=BAAI/bge-reranker-v2-m3 `
  -e RERANKER_MODEL_PATH=/models `
  -e RERANKER_DEVICE=cuda `
  -v "${modelPath}:/models:ro" `
  -v "${resultPath}:/results" `
  reranker-evaluation python3 scripts/evaluation/run_retrieval_goldset_milvus.py `
  --confirm-network --partition development --partition hard_safety `
  --partition capacity --partition business_uat --output /results/retrieval-goldset-nonholdout.json
```

Only after the non-holdout hard gates pass and an approved candidate reference exists may the
locked holdout be run. Keep the holdout output separate and do not use it to tune the candidate:

```powershell
docker compose --env-file .env --profile reranker-evaluation run --rm `
  -e MILVUS_URI=http://milvus:19530 `
  -e RERANKER_MODEL_ID=BAAI/bge-reranker-v2-m3 `
  -e RERANKER_MODEL_PATH=/models `
  -e RERANKER_DEVICE=cuda `
  -v "${modelPath}:/models:ro" `
  -v "${resultPath}:/results" `
  reranker-evaluation python3 scripts/evaluation/run_retrieval_goldset_milvus.py `
  --confirm-network --partition locked_holdout `
  --approved-candidate-ref evaluation://approved-candidate-baseline-20260822 `
  --output /results/retrieval-goldset-locked-holdout.json
```

The resulting JSON is evidence only. It does not authorize a production Alias, Agent retrieval, or
feature activation. Record the image digest, model manifest hash, protocol hash, Collection name,
runtime versions, latency/capacity measurements, and any failures in the Chinese Gold Set report.
