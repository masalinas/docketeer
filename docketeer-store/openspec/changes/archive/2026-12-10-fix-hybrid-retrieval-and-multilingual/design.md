# Design

## Context

See `proposal.md` (Why) for the root-cause analysis and `specs/*/spec.md` for normative behavior changes.

Currently in `docketeer-backend`:
- `Dockerfile` installs `--extra embed` (`fastembed`) only in `builder-worker-embed`, leaving `builder-api` without `fastembed` or `flashrank`.
- `FastEmbedSparseEncoder` defaults to `fallback_to_hash=True`, causing `api` to silently fall back to `hash_bm25` (30-bit `blake2b` token hashing) even when `SPARSE_ENCODER=fastembed` is configured in both dev (`.env`) and GPU (`docker-compose.gpu.yml`) setups, while `worker-embed` indexes with `Qdrant/bm25`.
- `EmbedJobProcessor` passes `[c.text for c in batch]` to `sparse_encoder.encode_documents(...)`, omitting `c.section`.
- Default dev configuration uses `nomic-embed-text` (768d, English-centric) and `RERANKER_PROVIDER=disabled`.
- `QdrantVectorStore._ensure_alias()` never repoints `chunks_active` if it already points to an older physical collection, which makes switching embedding models in dev error-prone.

## Goals / Non-Goals

**Goals:**
- Guarantee identical sparse BM25 index spaces between `worker-embed` and `api` across both dev and GPU Compose profiles, with no silent fallback to `hash_bm25` in production/runtime.
- Index section headings into BM25 sparse vectors so exact section-title queries retrieve reliably.
- Upgrade dev defaults to multilingual retrieval (`bge-m3` 1024d embeddings + `flashrank` CPU reranker using `ms-marco-MultiBERT-L-12` with persistent cache).
- Provide an explicit, opt-in `QDRANT_AUTO_SWITCH_ALIAS` mechanism so switching embedding models updates `chunks_active` cleanly without destructive drops.

**Non-Goals:**
- Modifying `contracts/openapi.yaml` or `docketeer-frontend` (API schemas and SSE events remain unchanged).
- Adding automatic background re-indexing orchestration across all existing S3 `chunks.jsonl` artifacts (manual/CLI re-upload or re-index remains sufficient for this change).
- Changing GPU production models (`BAAI/bge-m3` + `BAAI/bge-reranker-v2-m3` via Infinity in `docker-compose.gpu.yml`).

## Decisions

### 1. Bundle `--extra embed` and `--extra rerank` in `api` target + Strict `FastEmbedSparseEncoder`
- **Decision:** Update `builder-api` in `docketeer-backend/Dockerfile` to run `uv sync --frozen --no-dev --extra embed --extra rerank`, create `/cache/fastembed` and `/cache/flashrank` owned by `appuser`, and set `FASTEMBED_CACHE_PATH=/cache/fastembed` and `FLASHRANK_CACHE_DIR=/cache/flashrank` in the `api` stage.
- **Decision:** In `app/main.py` and `app/workers/embed_main.py`, instantiate `FastEmbedSparseEncoder(mode=cfg.sparse_encoder, fallback_to_hash=False)` so a missing `fastembed` install fails explicitly (`RuntimeError` / `EmbeddingFailedError`) instead of silently switching to an incompatible hash space. Keep `fallback_to_hash: bool = True` available as an explicit constructor parameter for lightweight unit tests only.
- **Decision:** Mount `docketeer_fastembed_cache:/cache/fastembed` and `docketeer_flashrank_cache:/cache/flashrank` in `api` inside `docker-compose.yml` (and keep `SPARSE_ENCODER: ${SPARSE_ENCODER:-fastembed}` consistent in both `api` and `worker-embed`).
- **Alternatives considered:**
  - *Switch both `api` and `worker-embed` to `hash_bm25`*: Avoids installing `fastembed` in `api`, but forfeits proper stemming/tokenization from `Qdrant/bm25` and diverges from the documented architecture (`FastEmbed BM25`).

### 2. Section-Aware Sparse Text Formatting (`app/workers/embed_processor.py`)
- **Decision:** Build sparse texts as:
  ```python
  sparse_texts = [f"{c.section}\n{c.text}" if c.section else c.text for c in batch]
  ```
  rather than `c.text` alone.
- **Rationale:** Prefixing `c.section` exposes headings directly to BM25 while avoiding repeating `filename` in every sparse vector (which adds noise without helping intra-document section lookup). Dense embeddings continue using `c.contextualized_text` (which includes `filename`, `section`, and `text`).
- **Alternatives considered:**
  - *Pass `c.contextualized_text` directly to sparse BM25*: Works too, but repeats filename tokens on every chunk; `section + text` is cleaner and keeps lexical weights focused on headings and body terms.

### 3. Multilingual Dev Defaults (`bge-m3` + `FlashRank` `ms-marco-MultiBERT-L-12`)
- **Decision:** Update default dev settings in `app/core/config.py`, `docker-compose.yml`, `.env.example`, and local `.env`:
  - `EMBEDDING_MODEL=bge-m3`, `EMBEDDING_DIMENSION=1024`
  - `RERANKER_PROVIDER=flashrank`, `RERANKER_MODEL=ms-marco-MultiBERT-L-12`
  - `FLASHRANK_CACHE_DIR=/cache/flashrank` (new `Settings.flashrank_cache_dir: str | None = None` passed to `FlashRankReranker` -> `Ranker(model_name=..., cache_dir=...)` when set).
- **Rationale:** `bge-m3` (available directly via `ollama pull bge-m3`) matches the on-prem GPU model family (`BAAI/bge-m3`) and delivers strong Spanish <-> English cross-lingual dense recall. Pairing it with `ms-marco-MultiBERT-L-12` in FlashRank enables multilingual cross-encoder reranking on CPU without GPU VRAM and resolves the `System Degraded` status caused by `reranker: disabled`.
- **Alternatives considered:**
  - *Keep `nomic-embed-text` and add `search_document:` / `search_query:` prefixes*: Helps English-only queries slightly, but `nomic-embed-text` remains weak on Spanish-to-English retrieval compared to `bge-m3`.

### 4. Explicit Opt-In Qdrant Alias Switching (`QDRANT_AUTO_SWITCH_ALIAS`)
- **Decision:** Add `qdrant_auto_switch_alias: bool = False` to `Settings` (env `QDRANT_AUTO_SWITCH_ALIAS`, defaulted to `false` in `config.py` / `.env.example`, overridable to `true` during intentional model upgrades). In `QdrantVectorStore._ensure_alias()`, when the active alias already points to a different physical collection:
  - If `auto_switch_alias=False`: preserve current safe behavior (log `qdrant_alias_points_to_different_collection` warning and leave alias untouched).
  - If `auto_switch_alias=True`: atomically execute `DeleteAliasOperation` + `CreateAliasOperation` in a single `update_collection_aliases` call to point `chunks_active` to `self._physical_name` and log `qdrant_alias_switched`.
- **Rationale:** Keeps production alias swaps safe by default while eliminating the silent split-brain trap when developers upgrade from `nomic-embed-text` (768d) to `bge-m3` (1024d).

## Risks / Trade-offs

- **[Slightly larger `api` image size (~150-250 MB) from `fastembed` + `flashrank` ONNX runtime]** -> Mitigation: Both share CPU `onnxruntime` without PyTorch/CUDA, keeping the `api` image well below `worker-parse`, and weights live in named Docker volumes rather than image layers.
- **[First-query cold download of `Qdrant/bm25` and `ms-marco-MultiBERT-L-12` in `api`]** -> Mitigation: Persist both caches in named volumes (`docketeer_fastembed_cache` and `docketeer_flashrank_cache`) so subsequent restarts load from disk in <1s.
- **[Breaking dimension change from 768d (`nomic-embed-text`) to 1024d (`bge-m3`) on existing local Qdrant data]** -> Mitigation: Document exact migration steps below (`ollama pull bge-m3`, switch alias via `QDRANT_AUTO_SWITCH_ALIAS=true` or clean Qdrant collection, and re-upload/re-index existing PDFs).

## Migration Plan

1. Pull the multilingual embedding model on the host Ollama instance: `ollama pull bge-m3`.
2. Apply code, Dockerfile, Compose, and `.env` changes in `docketeer-backend` and run unit tests (`uv run pytest -v`, `ruff`, `mypy`).
3. Rebuild and restart services: `docker compose up -d --build`.
4. Switch Qdrant `chunks_active` alias to `chunks_bge_m3_1024` (either by running with `QDRANT_AUTO_SWITCH_ALIAS=true` during first re-index, or removing the old `chunks_nomic_embed_text_768` collection/alias).
5. Delete and re-upload existing documents (e.g., `Fusion_Models_v3.0.pdf`) and verify that querying `"Hazme un resumen de la sección titulada: Preprocessing, Windowing, and Feature Extraction"` retrieves section `2.2` in the Top-K results and `GET /api/v1/health` reports `status: "ok"`.
