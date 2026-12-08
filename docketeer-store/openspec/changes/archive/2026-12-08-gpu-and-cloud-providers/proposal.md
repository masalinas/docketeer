# Proposal

## Why

Docketeer currently runs end to end on a 16GB CPU laptop using Ollama, Qdrant, and FastEmbed, but scaling to production requires zero-code portability to both a private on-premises GPU server (300GB RAM + RTX 5090 32GB running vLLM + Infinity) and managed cloud inference (AWS Bedrock + Amazon S3/RDS/ElastiCache Valkey/Qdrant Cloud). Implementing AWS Bedrock adapters behind the existing Hexagonal ports, a unified configuration-driven provider factory, and a tuned RTX 5090 GPU Compose overlay delivers true three-tier portability without modifying any domain logic or API contracts.

## What Changes

- Implement Hexagonal AWS Bedrock adapters in `docketeer-backend` using `aioboto3` (already a core dependency) with native IAM Role / IRSA / EKS Pod Identity credential chain support:
  - `BedrockLLMProvider` (`app/adapters/bedrock_llm.py`): implements `LLMProvider` via Bedrock Converse (`converse` sync + `converse_stream` SSE streaming), working uniformly across Claude, Amazon Nova, Llama, and Mistral models on Bedrock, mapping throttling to `RateLimitedError` (`429`) and outages to `ModelUnavailableError` (`503`).
  - `BedrockEmbeddingProvider` (`app/adapters/bedrock_embeddings.py`): implements `EmbeddingProvider` via `bedrock-runtime` `invoke_model` supporting Amazon Titan Embed Text v2 (`amazon.titan-embed-text-v2:0`) and Cohere Embed (`cohere.embed-*`), with bounded concurrency semaphore, strict output count & dimension validation, and transient vs. permanent error classification.
  - `BedrockRerankerProvider` (`app/adapters/bedrock_reranker.py`): implements `RerankerProvider` via `bedrock-agent-runtime` `rerank` API (`cohere.rerank-v3-5:0` / `amazon.rerank-v1:0`).
- Introduce a centralized provider factory (`app/adapters/provider_factory.py`) wired into both `app/main.py` and `app/workers/embed_main.py`, selecting `openai_compatible` / `ollama` / `bedrock` (embeddings), `openai_compatible` / `bedrock` (LLM), and `disabled` / `flashrank` / `http` / `bedrock` (reranker) strictly from environment variables (`app/core/config.py`).
- Add On-Premises GPU and Cloud deployment profiles in `docketeer-backend`:
  - `docker-compose.gpu.yml` overlay tuned for an RTX 5090 32GB + 300GB RAM server running `vllm` (`Qwen/Qwen2.5-14B-Instruct-AWQ`, OpenAI-compatible) + `infinity` (`BAAI/bge-m3` 1024-dim embeddings + `BAAI/bge-reranker-v2-m3` reranker), wired automatically into `api`, `worker-parse`, and `worker-embed` (`docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d`).
  - `.env.gpu.example` and `.env.aws.example` configuration templates plus updated `Makefile` targets (`up-gpu`, `down-gpu`) and `README.md` tier-switching guide.
- **Out of scope**: Kubernetes/EKS manifests, Helm charts, KEDA autoscaling, OpenTelemetry/Prometheus instrumentation, and security hardening (Change 08). `contracts/openapi.yaml` and `docketeer-frontend` are NOT modified.

## Capabilities

### New Capabilities
- `aws-bedrock-providers`: Hexagonal AWS Bedrock adapters for LLM (Converse sync/streaming), dense embeddings (Titan Embed v2 and Cohere Embed with dimension validation), and reranking (`bedrock-agent-runtime`), plus a unified config-driven provider factory supporting IAM/IRSA credentials.
- `onprem-gpu-inference-profile`: Composable NVIDIA GPU Docker Compose overlay (`vllm` + `infinity` serving `bge-m3` and `bge-reranker-v2-m3`) tuned for a 32GB VRAM workstation alongside `.env.gpu.example` and `.env.aws.example` deployment profiles.

### Modified Capabilities
<!-- No existing capabilities in openspec/specs/ are modified; contracts/openapi.yaml stays unchanged. -->

## Impact

- **Repository (`docketeer-store`)**: Adds OpenSpec planning artifacts under `openspec/changes/gpu-and-cloud-providers/`.
- **Repository (`docketeer-backend`)**: Adds `app/adapters/bedrock_llm.py`, `app/adapters/bedrock_embeddings.py`, `app/adapters/bedrock_reranker.py`, `app/adapters/provider_factory.py`, `docker-compose.gpu.yml`, `.env.gpu.example`, `.env.aws.example`; updates `app/core/config.py`, `app/main.py`, `app/workers/embed_main.py`, `Makefile`, `README.md`, and `tests/`.
- **Runtime**: Enables switching between Dev CPU (Ollama), On-Prem RTX 5090 (vLLM + Infinity), and AWS Cloud (Bedrock + Amazon S3/RDS/Valkey/Qdrant Cloud) exclusively through environment configuration and Compose overlays.
