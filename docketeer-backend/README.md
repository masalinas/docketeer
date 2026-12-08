# Docketeer Backend

Python 3.12 (`uv`) + FastAPI ingestion API for the **Docketeer** private, horizontally scalable RAG platform.

## Architecture (Change 02: `backend-ingestion-api`)

- **Contract-first**: Strictly adheres to `../docketeer-store/contracts/openapi.yaml` (verified by `tests/test_contract_parity.py`).
- **Hexagonal Ports & Adapters**:
  - `BlobStore` -> `S3BlobStore` (`aioboto3` targeting SeaweedFS S3 locally or AWS S3 in cloud).
  - `MetadataStore` -> PostgreSQL 16 (`SQLAlchemy 2.0 async` + `asyncpg` + `Alembic`) with partial unique index for collection-scoped SHA-256 deduplication and keyset cursor pagination.
  - `QueueBackend` -> `RedisStreamQueue` (Valkey/Redis 7 `XADD stream:parse` with shared constants for Changes 03–04).
  - `EventBus` -> `RedisEventBus` (Pub/Sub `events:pipeline` + capped `events:history` stream for `Last-Event-ID` SSE replay).
  - `VectorCleanupPort` -> `QdrantVectorCleaner` (clean deletion hook wired into `DELETE /api/v1/documents/{document_id}`).

## Quick Start (Docker Compose)

```bash
cp .env.example .env
make up
```

Services started:
- FastAPI Gateway: `http://localhost:8000` (`/docs`, `/api/v1/health`)
- PostgreSQL 16: `localhost:5432`
- Valkey 7 (AOF, `noeviction`): `localhost:6379`
- SeaweedFS S3 Gateway: `http://localhost:8333`
- Qdrant (hybrid dense + sparse BM25): `http://localhost:6333` (gRPC `6334`)
- Pool 1 (`worker-parse`) & Pool 2 (`worker-embed`) horizontal worker replicas

## Local Quality Checks

```bash
uv sync
make check   # ruff check + ruff format --check + mypy + pytest
```

## Running & Scaling `worker-parse` (Pool 1)

Pool 1 consumes `stream:parse` (`workers:parse` consumer group), runs local multi-format parsing with selective OCR (`DOCLING_OCR_MODE=auto|always|never`) + structural chunking, stores `parsed/{document_id}/{document.md, document.json, chunks.jsonl}` in SeaweedFS (S3), updates PostgreSQL/SSE (`parsing -> chunking -> embedding`), and hands off to `stream:embed`.

```bash
# Scale parse/OCR workers horizontally
docker compose up --build -d --scale worker-parse=3

# Run locally (install optional Docling extra first for PDF/DOCX/PPTX/OCR)
uv sync --extra parse
make worker-parse
```

## Running & Scaling `worker-embed` (Pool 2)

Pool 2 consumes `stream:embed` (`workers:embed` consumer group), downloads `parsed/{document_id}/chunks.jsonl` from S3, computes batched dense embeddings (via Ollama or any OpenAI-compatible server: Infinity/TEI/vLLM/LiteLLM) and local CPU BM25 sparse vectors (`FastEmbedSparseEncoder`), performs atomic versioned hybrid upserts into Qdrant (`chunks_{model}_{dim}` aliased to `chunks_active`), and transitions documents `embedding -> indexing -> ready`.

```bash
# 1. Pull local embedding and chat models in Ollama (16GB CPU laptop dev)
ollama pull nomic-embed-text
ollama pull qwen2.5:3b

# 2. Scale both worker pools horizontally
docker compose up --build -d --scale worker-parse=2 --scale worker-embed=3

# 3. Run locally (install optional FastEmbed extra for Qdrant/bm25, or set SPARSE_ENCODER=hash_bm25)
uv sync --extra embed
make worker-embed
```

## Deployment Tiers (Zero Code Changes)

Docketeer selects inference and storage adapters exclusively via environment variables (`app/adapters/provider_factory.py`):

| Tier | Hardware | LLM | Embeddings | Reranker | Config |
| --- | --- | --- | --- | --- | --- |
| **Dev CPU** | 16GB Laptop | Ollama (`qwen2.5:3b`) | Ollama (`nomic-embed-text`, 768d) + BM25 | `disabled` / FlashRank | `.env.example` + `make up` |
| **On-Prem GPU** | 300GB RAM + RTX 5090 32GB | vLLM (`Qwen2.5-14B-Instruct-AWQ`) | Infinity (`BAAI/bge-m3`, 1024d) + BM25 | Infinity (`BAAI/bge-reranker-v2-m3`) | `.env.gpu.example` + `make up-gpu` |
| **AWS Cloud** | EKS + KEDA | Bedrock Converse (Claude / Nova) | Bedrock (Titan Embed v2 / Cohere) + BM25 | Bedrock (`cohere.rerank-v3-5:0`) | `.env.aws.example` + IAM/IRSA |

### On-Premises RTX 5090 GPU Quick Start

```bash
cp .env.gpu.example .env
make up-gpu
# Or scale worker pools horizontally:
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up --build -d --scale worker-parse=2 --scale worker-embed=4
```

### AWS Bedrock Least-Privilege IAM Policy

When deploying with `LLM_PROVIDER=bedrock`, `EMBEDDING_PROVIDER=bedrock`, and `RERANKER_PROVIDER=bedrock` (using IAM Role / IRSA / EKS Pod Identity — no static AWS keys), grant:

- `bedrock:InvokeModel` & `bedrock:InvokeModelWithResponseStream` on your chosen foundation model ARNs
- `bedrock:Rerank` on your Bedrock reranker model ARN (`cohere.rerank-v3-5:0` / `amazon.rerank-v1:0`)
- `bedrock:ListFoundationModels` (read-only health probe)
- `s3:GetObject`, `s3:PutObject`, `s3:DeleteObject`, `s3:ListBucket`, `s3:HeadBucket` on `arn:aws:s3:::<S3_BUCKET>` and `arn:aws:s3:::<S3_BUCKET>/*`

## cURL Walkthrough

```bash
# 1. Check health
curl -s http://localhost:8000/api/v1/health | jq .

# 2. List collections (includes built-in "default")
curl -s http://localhost:8000/api/v1/collections | jq .

# 3. Create a collection
curl -s -X POST http://localhost:8000/api/v1/collections \
  -H "Content-Type: application/json" \
  -d '{"collection_id":"legal","name":"Legal & Compliance"}' | jq .

# 4. Upload a document (returns 202 Accepted)
printf '# Policy\nRetention is 90 days.\n' > /tmp/policy.md
curl -s -X POST http://localhost:8000/api/v1/documents \
  -F "collection_id=legal" \
  -F "files=@/tmp/policy.md" | jq .

# 5. Re-upload the same file (returns deduplicated: true)
curl -s -X POST http://localhost:8000/api/v1/documents \
  -F "collection_id=legal" \
  -F "files=@/tmp/policy.md" | jq .

# 6. Stream real-time pipeline events (SSE)
curl -N "http://localhost:8000/api/v1/events?collection_id=legal"

# 7. Query indexed documents synchronously (JSON with verifiable SourceCitation)
curl -s -X POST http://localhost:8000/api/v1/query \
  -H "Content-Type: application/json" \
  -d '{"query":"What is the retention window?","collection_id":"legal","top_k":5,"stream":false}' | jq .

# 8. Query indexed documents with real-time SSE streaming (sources -> token* -> done)
curl -N -X POST http://localhost:8000/api/v1/query \
  -H "Content-Type: application/json" \
  -d '{"query":"What is the retention window?","collection_id":"legal","stream":true}'

# 9. Delete document across S3, PostgreSQL, and Qdrant
curl -i -X DELETE "http://localhost:8000/api/v1/documents/<DOCUMENT_ID>"
```
