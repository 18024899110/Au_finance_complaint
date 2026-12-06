[CmdletBinding()]
param(
    [switch]$Force
)

$ErrorActionPreference = "Stop"
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$environmentFile = Join-Path $projectRoot ".env"

if ((Test-Path -LiteralPath $environmentFile) -and -not $Force) {
    throw "Local .env already exists. Use -Force only when replacing development credentials."
}

function New-LocalSecret {
    $bytes = [byte[]]::new(36)
    [System.Security.Cryptography.RandomNumberGenerator]::Fill($bytes)
    return [Convert]::ToBase64String($bytes).Replace("+", "A").Replace("/", "B").TrimEnd("=")
}

function New-LocalHexSecret {
    $bytes = [byte[]]::new(32)
    [System.Security.Cryptography.RandomNumberGenerator]::Fill($bytes)
    return [Convert]::ToHexString($bytes).ToLowerInvariant()
}

function New-LocalFernetKey {
    $bytes = [byte[]]::new(32)
    [System.Security.Cryptography.RandomNumberGenerator]::Fill($bytes)
    return [Convert]::ToBase64String($bytes).Replace("+", "-").Replace("/", "_")
}

$postgresPassword = New-LocalSecret
$applicationMinioPassword = New-LocalSecret
$applicationS3Secret = New-LocalSecret
$attachmentProcessingS3Secret = New-LocalSecret
$milvusPassword = New-LocalSecret
$jwtSecret = New-LocalSecret
$checkpointerWorkerPassword = New-LocalHexSecret
$officialSyncEtagKey = New-LocalFernetKey
$lines = @(
    "POSTGRES_USER=copilot",
    "POSTGRES_PASSWORD=$postgresPassword",
    "POSTGRES_DB=copilot",
    "POSTGRES_HOST_PORT=5433",
    "DATABASE_URL=postgresql+asyncpg://copilot:$postgresPassword@127.0.0.1:5433/copilot",
    "CHECKPOINTER_SETUP_DATABASE_URL=postgresql://copilot:$postgresPassword@127.0.0.1:5433/copilot",
    "CHECKPOINTER_WORKER_DATABASE_URL=postgresql://svc_langgraph_checkpoint_worker:$checkpointerWorkerPassword@127.0.0.1:5433/copilot",
    "CHECKPOINTER_WORKER_PASSWORD=$checkpointerWorkerPassword",
    "REDIS_HOST_PORT=6380",
    "APPLICATION_MINIO_HOST_PORT=9010",
    "APPLICATION_MINIO_CONSOLE_HOST_PORT=9011",
    "MILVUS_HOST_PORT=19531",
    "API_HOST_PORT=8001",
    "MINIO_ROOT_USER=local-development-admin",
    "MINIO_ROOT_PASSWORD=$applicationMinioPassword",
    "APPLICATION_S3_ENDPOINT_URL=http://127.0.0.1:9010",
    "APPLICATION_S3_BUCKET=case-attachments",
    "APPLICATION_S3_ACCESS_KEY_ID=copilot-attachment-app",
    "APPLICATION_S3_SECRET_ACCESS_KEY=$applicationS3Secret",
    "ATTACHMENT_PROCESSING_WORKER_ID=attachment-processing-worker",
    "ATTACHMENT_PROCESSING_S3_ACCESS_KEY_ID=copilot-attachment-processing-worker",
    "ATTACHMENT_PROCESSING_S3_SECRET_ACCESS_KEY=$attachmentProcessingS3Secret",
    "MILVUS_ROOT_PASSWORD=$milvusPassword",
    "JWT_SECRET=$jwtSecret",
    "OFFICIAL_SYNC_ETAG_FERNET_KEY=$officialSyncEtagKey",
    "OFFICIAL_SYNC_ETAG_KEY_REF=local-official-sync-etag-v1"
)

Set-Content -LiteralPath $environmentFile -Value $lines -Encoding ascii
Write-Output "Created ignored local environment file: $environmentFile"
Write-Output "Start infrastructure: docker compose up -d --wait"
Write-Output "Bootstrap the non-root object-storage accounts: docker compose --profile bootstrap run --rm application-minio-bootstrap"
Write-Output "Start API health service: docker compose --profile api up -d --build --wait"
