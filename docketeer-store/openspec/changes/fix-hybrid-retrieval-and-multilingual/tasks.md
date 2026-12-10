# Tasks

## 1. Strict Sparse BM25 Parity & Section-Aware Lexical Indexing

- [x] 1.1 Update `docketeer-backend/app/workers/embed_processor.py` to build `sparse_texts` as `f"{c.section}\n{c.text}" if c.section else c.text`, and add/update unit tests in `tests/` verifying that section headings are included in sparse encoder inputs while chunks with `section=None` pass raw `text` (`uv run pytest -v`).
- [x] 1.2 Wire `FastEmbedSparseEncoder(mode=cfg.sparse_encoder, fallback_to_hash=False)` in `docketeer-backend/app/main.py` and `docketeer-backend/app/workers/embed_main.py`, and add unit tests confirming that `mode="fastembed"` with `fallback_to_hash=False` raises explicitly when `fastembed` is unavailable instead of silently switching to `hash_bm25` (`uv run pytest -v`).

## 2. Multilingual Dev Defaults, Cached FlashRank Reranker & Qdrant Alias Switch

- [x] 2.1 Update `docketeer-backend/app/core/config.py` defaults to `embedding_model="bge-m3"`, `embedding_dimension=1024`, `reranker_provider="flashrank"`, `reranker_model="ms-marco-MultiBERT-L-12"`, and add `flashrank_cache_dir: str | None = None` and `qdrant_auto_switch_alias: bool = False`; verify existing config tests pass and update any hardcoded default assertions (`uv run pytest -v`).
- [x] 2.2 Update `FlashRankReranker` (`app/adapters/rerankers.py`) and `build_reranker_provider` (`app/adapters/provider_factory.py`) to accept and forward `cache_dir` to `flashrank.Ranker` when configured, and verify with unit tests that `cache_dir` is passed through (`uv run pytest -v`).
- [x] 2.3 Update `QdrantVectorStore` (`app/adapters/qdrant_store.py`), `app/main.py`, and `app/workers/embed_main.py` to accept `auto_switch_alias: bool = False` and atomically repoint `chunks_active` (`DeleteAliasOperation` + `CreateAliasOperation`) when `auto_switch_alias=True` and the alias points to a different physical collection; add unit tests covering both `auto_switch_alias=False` (warning only) and `auto_switch_alias=True` (atomic alias switch) (`uv run pytest -v`).

## 3. Container Images, Docker Compose & Environment Configuration

- [x] 3.1 Update `docketeer-backend/Dockerfile` (`builder-api` and `api` stages) to install `--extra embed --extra rerank`, create `/cache/fastembed` and `/cache/flashrank` owned by `appuser`, and set `FASTEMBED_CACHE_PATH=/cache/fastembed` and `FLASHRANK_CACHE_DIR=/cache/flashrank`; verify `docker compose config` succeeds with no syntax errors.
- [x] 3.2 Update `docketeer-backend/docker-compose.yml`, `docketeer-backend/.env.example`, and local `docketeer-backend/.env` to align `SPARSE_ENCODER=fastembed` across `api` and `worker-embed`, mount `docketeer_fastembed_cache:/cache/fastembed` and `docketeer_flashrank_cache:/cache/flashrank` on `api`, configure `EMBEDDING_MODEL=bge-m3` / `EMBEDDING_DIMENSION=1024`, `RERANKER_PROVIDER=flashrank` / `RERANKER_MODEL=ms-marco-MultiBERT-L-12`, and expose `QDRANT_AUTO_SWITCH_ALIAS`; verify `docker compose config` and `docker compose -f docker-compose.yml -f docker-compose.gpu.yml config` both validate cleanly.

## 4. Verification & Re-Indexing Validation

- [x] 4.1 Run full static and unit test suite in `docketeer-backend` (`uv run ruff check .`, `uv run mypy app`, `uv run pytest -v`) and confirm zero errors or regressions.
- [x] 4.2 Pull `bge-m3` in Ollama (`ollama pull bge-m3`), rebuild and restart the Compose stack (`docker compose up -d --build`), verify `GET /api/v1/health` reports `status: "ok"` (including `reranker: ok`), confirm `chunks_active` points to `chunks_bge_m3_1024`, re-upload `Fusion_Models_v3.0.pdf`, and verify that querying `"Hazme un resumen de la sección titulada: Preprocessing, Windowing, and Feature Extraction"` retrieves section `2.2` in the Top-K sources and generates an accurate summary.

## Workflow follow-up

- Archive the change with `/openspec-archive-change` once implementation and live retrieval verification are complete.
