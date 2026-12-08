# Tasks

## 1. AWS Bedrock Hexagonal Adapters & Provider Factory (`docketeer-backend`)

- [x] 1.1 `[backend]` Extend `app/core/config.py` with `aws_region`, `bedrock_endpoint_url`, and `"bedrock"` options on `embedding_provider`, `llm_provider`, and `reranker_provider`; verify `uv run pytest tests/test_core.py` passes.
- [x] 1.2 `[backend]` Implement `BedrockLLMProvider` (`app/adapters/bedrock_llm.py` via Bedrock Converse `converse` + `converse_stream`, `ThrottlingException` -> `RateLimitedError`, service errors -> `ModelUnavailableError`, `health_check`), `BedrockEmbeddingProvider` (`app/adapters/bedrock_embeddings.py` supporting Titan Embed v2 and Cohere Embed with bounded concurrency, strict dimension checks, and transient vs permanent errors), and `BedrockRerankerProvider` (`app/adapters/bedrock_reranker.py` via `bedrock-agent-runtime` `rerank`); verify mocked AWS unit tests pass (`uv run pytest tests/test_bedrock_providers.py`).
- [x] 1.3 `[backend]` Implement unified config-driven provider factory (`app/adapters/provider_factory.py`) and wire it into both `app/main.py` and `app/workers/embed_main.py` so Dev CPU (Ollama), On-Prem GPU (vLLM + Infinity), and AWS Cloud (Bedrock) select adapters purely via environment settings; verify unit tests pass (`uv run pytest tests/test_provider_factory.py`).

## 2. On-Premises RTX 5090 GPU Overlay, Cloud Templates & Verification (`docketeer-backend`)

- [x] 2.1 `[backend]` Create composable `docker-compose.gpu.yml` overlay (`vllm` + `infinity` serving `BAAI/bge-m3` & `BAAI/bge-reranker-v2-m3`, NVIDIA GPU reservations, healthchecks, cache volumes, automatic wiring into `api`, `worker-parse`, and `worker-embed`), `.env.gpu.example`, `.env.aws.example`, `Makefile` (`up-gpu`/`down-gpu`), and update `README.md` with the 3-tier deployment guide and least-privilege AWS Bedrock IAM policy; verify `docker compose -f docker-compose.yml -f docker-compose.gpu.yml config -q` validates cleanly.
- [x] 2.2 `[backend]` Run full backend quality suite (`uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy app`, `uv run pytest -v`) and verify zero errors across lint, formatting, static types, contract parity, and all tests.
