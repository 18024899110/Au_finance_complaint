# OpenAI Embedding Candidate Evaluation

`text-embedding-3-large` is an approved development-evaluation candidate only. It is not an
active runtime provider and does not enable Milvus indexing, retrieval Alias activation, Agent
execution or any feature flag.

The candidate adapter accepts only an evaluated configuration version and a selected dimension of
`1024` or `3072`. The selection must be bound to the registered Plan 01 protocol, a locked-holdout
report, a provider data-processing review and the required human capability approval.

When the evaluation runner is ready to call the provider, add an evaluation-only API key to the
local Greenfield `.env` file:

```text
OPENAI_API_KEY=...
```

Do not send the key in chat, commit it, add it to `.env.example`, include it in a test fixture or
place it in an Artifact report. The worker receives the key only through its local process
environment. A missing key, mismatched configuration version, invalid response, non-finite vector
or unexpected dimension must fail closed.

## Connectivity Probe

The following command is a one-request connectivity probe, not a retrieval evaluation. It sends a
fixed synthetic sentence only after `--confirm-network`, verifies the explicitly selected candidate
dimension, and writes no vector, prompt, API key or Gold Set query to its result. It cannot enable
Milvus, retrieval, an Agent or a feature flag.

```powershell
.\.venv\Scripts\python.exe scripts\evaluation\run_openai_embedding_probe.py --dimension 1024
.\.venv\Scripts\python.exe scripts\evaluation\run_openai_embedding_probe.py --dimension 1024 --confirm-network --write-private-result
```

The first command is a dry run and must report `network_confirmation_required`. The second command
requires `OPENAI_API_KEY` in the local process environment. A successful probe establishes only
provider connectivity for that dimension; it is not a Gold Set result and does not select 1024 over
3072. Repeat the probe explicitly for `3072` if that candidate is being evaluated.

`OPENAI_BASE_URL` may be either the HTTPS relay root, such as `https://relay.example`, or its
OpenAI-compatible `https://relay.example/v1` base. The adapter always calls `/v1/embeddings`; it
rejects HTTP, query strings, fragments and arbitrary non-`/v1` paths.

The request contract follows the official OpenAI Embeddings API documentation: model ID,
`input`, `encoding_format=float`, and the evaluated `dimensions` value. See
[OpenAI Embeddings documentation](https://developers.openai.com/api/docs/guides/embeddings).
