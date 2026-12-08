# Design

## Context

See `proposal.md` (Why) for motivation and `specs/*/spec.md` for normative requirements.

Changes 04 and 05 established Hexagonal ports `EmbeddingProvider`, `RerankerProvider`, and `LLMProvider` with local/OpenAI-compatible adapters (`OpenAICompatibleEmbeddingProvider`, `NoopReranker` / `FlashRankReranker` / `HttpRerankerProvider`, `OpenAICompatibleLLMProvider`), while `S3BlobStore` already supports IAM/IRSA credential chains when `S3_ENDPOINT_URL`, `S3_ACCESS_KEY`, and `S3_SECRET_KEY` are empty. Change 07 adds AWS Bedrock implementations of all three inference ports, centralizes provider instantiation in a shared factory used by both `api` and `worker-embed`, and adds a composable RTX 5090 GPU Docker Compose overlay (`vllm` + `infinity`).

## Goals / Non-Goals

**Goals:**
- Implement `BedrockLLMProvider`, `BedrockEmbeddingProvider`, and `BedrockRerankerProvider` using `aioboto3` (already a runtime dependency) with injectable session/client factories for 100% deterministic offline unit tests.
- Eliminate duplicated adapter wiring between `app/main.py` and `app/workers/embed_main.py` by introducing `app/adapters/provider_factory.py`.
- Provide a production-ready `docker-compose.gpu.yml` tuned for an RTX 5090 (32GB VRAM) + 300GB RAM server: `vllm` (~22GB VRAM at `0.70` utilization) + `infinity` (~4GB VRAM serving both `BAAI/bge-m3` and `BAAI/bge-reranker-v2-m3`) + GPU-capable `worker-parse` build arg (`TORCH_INDEX_URL=https://download.pytorch.org/whl/cu128`).
- Document complete `.env.gpu.example` and `.env.aws.example` templates aligned with `Settings`.

**Non-Goals:**
- Deploying to EKS/Kubernetes or writing KEDA ScaledObjects and Helm charts (Change 08).
- Modifying `contracts/openapi.yaml` or `docketeer-frontend` (all API contracts remain identical across tiers).
- Adding multi-provider fallback routing or cost tracking (future enhancement).

## Decisions

### 1. AWS Bedrock LLM Adapter via Converse API (`app/adapters/bedrock_llm.py`)
- **Decision:** Implement `BedrockLLMProvider` using `bedrock-runtime` `converse` (non-streaming) and `converse_stream` (streaming) instead of model-specific `invoke_model` schemas.
- **Rationale:** The Bedrock Converse API provides one uniform message/system/usage/stream contract across Anthropic Claude (`anthropic.claude-3-5-sonnet-*`, `us.anthropic.claude-*`), Amazon Nova (`amazon.nova-pro-v1:0`), Meta Llama, and Mistral models without per-vendor JSON quirks.
- **Details:**
  - Extract `role == "system"` messages into `system=[{"text": ...}]` and map remaining turns to `messages=[{"role": role, "content": [{"text": content}]}]`.
  - Pass `inferenceConfig={"temperature": temperature, "maxTokens": max_tokens}`.
  - Map Bedrock `stopReason == "max_tokens"` -> `"length"`, otherwise `"stop"`.
  - Parse `converse_stream` event iterator: `contentBlockDelta.delta.text` -> `LLMStreamChunk(delta=...)`, `messageStop.stopReason` -> `finish_reason`, `metadata.usage` (`inputTokens`, `outputTokens`, `totalTokens`).
  - Map botocore `ClientError` codes (`ThrottlingException`, `TooManyRequestsException`) -> `RateLimitedError` (`429`); all other `ClientError` / `BotoCoreError` / timeouts -> `ModelUnavailableError` (`503`).
  - `health_check()` calls `bedrock` `get_foundation_model(modelIdentifier=...)` or `list_foundation_models(byOutputModality="TEXT")` (lightweight metadata read that validates AWS credentials and regional Bedrock reachability without incurring token charges).
- **Alternatives considered:**
  - *Anthropic-only `invoke_model` payloads*: Breaks when switching to Amazon Nova or Llama 3 on Bedrock.

### 2. AWS Bedrock Embedding Adapter (`app/adapters/bedrock_embeddings.py`)
- **Decision:** Implement `BedrockEmbeddingProvider` via `bedrock-runtime` `invoke_model` supporting both major Bedrock embedding families automatically by model ID prefix:
  - **Amazon Titan Embed v2** (`amazon.titan-embed-text-v2*`, default): sends `{"inputText": text, "dimensions": dimension, "normalize": True}` per item concurrently under `asyncio.Semaphore(concurrency)`; reads `payload["embedding"]`.
  - **Cohere Embed** (`cohere.embed*`): batches up to `batch_size` (capped at 96) with `{"texts": batch, "input_type": "search_document" | "search_query"}`; reads `payload["embeddings"]`.
- **Validation & error mapping:** Strictly enforces `len(vec) == dimension` (raising permanent `EmbeddingFailedError` on mismatch) and classifies `ThrottlingException` / `ServiceUnavailableException` / `InternalServerException` / network timeouts as `EmbeddingTransientError` so `worker-embed` retries up to `MAX_ATTEMPTS`.

### 3. AWS Bedrock Reranker Adapter (`app/adapters/bedrock_reranker.py`)
- **Decision:** Implement `BedrockRerankerProvider` via `bedrock-agent-runtime` `rerank`:
  - Builds `modelArn = f"arn:aws:bedrock:{region}::foundation-model/{model_id}"` (or uses `model_id` verbatim if already an ARN).
  - Submits `queries=[{"type": "TEXT", "textQuery": {"text": query}}]`, `sources=[{"type": "INLINE", "inlineDocumentSource": {"type": "TEXT", "textDocument": {"text": c.contextualized_text}}} for c in candidates]`, and `rerankingConfiguration={"type": "BEDROCK_RERANKING_MODEL", "bedrockRerankingConfiguration": {"modelConfiguration": {"modelArn": model_arn}, "numberOfResults": min(top_k, len(candidates))}}`.
  - Maps returned `results` (`index`, `relevanceScore`) back to `RetrievedChunk` sorted descending by score.

### 4. Unified Configuration & Provider Factory (`app/core/config.py`, `app/adapters/provider_factory.py`)
- **Decision:**
  - Extend `Settings`:
    - `aws_region: str = "us-east-1"` (and optional `bedrock_endpoint_url: str | None = None` for VPC endpoints / LocalStack)
    - `embedding_provider: Literal["openai_compatible", "ollama", "bedrock"] = "openai_compatible"`
    - `llm_provider: Literal["openai_compatible", "bedrock"] = "openai_compatible"`
    - `reranker_provider: Literal["disabled", "flashrank", "http", "bedrock"] = "disabled"`
  - Centralize construction in `app/adapters/provider_factory.py`:
    - `build_embedding_provider(cfg, *, require_configured=False) -> EmbeddingProvider | None`
    - `build_llm_provider(cfg) -> LLMProvider | None`
    - `build_reranker_provider(cfg) -> RerankerProvider`
    - `close_provider(provider) -> None` (safely calls `await provider.close()` if defined).
  - Wire both `app/main.py` and `app/workers/embed_main.py` through this factory. Note: when `EMBEDDING_PROVIDER=bedrock` or `LLM_PROVIDER=bedrock`, `EMBEDDING_BASE_URL` / `LLM_BASE_URL` do NOT need to be set — Bedrock uses `AWS_REGION` + IAM/IRSA directly!

### 5. RTX 5090 On-Premises GPU Compose Overlay (`docker-compose.gpu.yml`)
- **Decision:** Provide `docker-compose.gpu.yml` overlaying `docker-compose.yml`:
  - `vllm`: `vllm/vllm-openai:v0.8.2`, model `${VLLM_MODEL:-Qwen/Qwen2.5-14B-Instruct-AWQ}`, `--gpu-memory-utilization ${VLLM_GPU_MEMORY_UTILIZATION:-0.70}`, `--max-model-len ${VLLM_MAX_MODEL_LEN:-8192}`, `--api-key ${LLM_API_KEY:-docketeer-vllm}`, `deploy.resources.reservations.devices` NVIDIA GPU, `docketeer_hf_cache:/root/.cache/huggingface`, healthcheck `GET /health`.
  - `infinity`: `michaelf34/infinity:0.0.76`, serving `--model-id ${EMBEDDING_MODEL:-BAAI/bge-m3}` and `--model-id ${RERANKER_MODEL:-BAAI/bge-reranker-v2-m3}` on port `7997` (supports both `/embeddings` OpenAI-compatible and `/rerank`!), GPU reservation (or CPU fallback via `INFINITY_DEVICE`), `docketeer_infinity_cache:/app/.cache`, healthcheck `GET /health`.
  - Override `api` and `worker-embed` env defaults to connect directly to `http://vllm:8000/v1` and `http://infinity:7997` (`EMBEDDING_DIMENSION=1024`, `RERANKER_PROVIDER=http`, `RERANKER_BASE_URL=http://infinity:7997`, `QDRANT_PREFER_GRPC=true`, higher worker concurrency).
  - Override `worker-parse` build arg `TORCH_INDEX_URL=${GPU_TORCH_INDEX_URL:-https://download.pytorch.org/whl/cu128}` and NVIDIA GPU device reservation for accelerated Docling layout & OCR.

## Risks / Trade-offs

- **[vLLM + Infinity sharing one 32GB RTX 5090 GPU]** → Mitigation: Cap vLLM at `--gpu-memory-utilization 0.70` (~22.4GB) leaving ~9.6GB for Infinity (`bge-m3` FP16 ~2.2GB + `bge-reranker-v2-m3` FP16 ~2.2GB + Docling OCR bursts), and document `INFINITY_DEVICE=cpu` option (300GB host RAM easily absorbs it if running larger 32B AWQ models on vLLM).
- **[Switching embedding model from `nomic-embed-text` (768) to `BAAI/bge-m3` (1024) or `amazon.titan-embed-text-v2:0` (1024)]** → Mitigation: Already handled cleanly by Change 04's model-versioned Qdrant collections (`chunks_baai_bge_m3_1024` vs `chunks_nomic_embed_text_768`) with active alias `chunks_active`!
- **[AWS Bedrock IAM permissions for `health_check()`]** → Mitigation: Allow `bedrock:ListFoundationModels` (or skip/configure via standard read-only IAM policy) and document the minimal least-privilege IAM policy in `README.md`.

## Migration Plan

No PostgreSQL schema migration is needed.
1. Extend `Settings` and implement `BedrockLLMProvider`, `BedrockEmbeddingProvider`, `BedrockRerankerProvider`, and `provider_factory.py` with comprehensive mocked `aioboto3` unit tests.
2. Wire `provider_factory.py` into `app/main.py` and `app/workers/embed_main.py`.
3. Add `docker-compose.gpu.yml`, `.env.gpu.example`, `.env.aws.example`, `Makefile` targets (`up-gpu`, `down-gpu`), and `README.md` tier guide, verifying `docker compose -f docker-compose.yml -f docker-compose.gpu.yml config -q` and the full backend quality suite.
