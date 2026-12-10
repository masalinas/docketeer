# Design

## Context

See [proposal.md](file:///home/miguel/git/docketeer/docketeer-store/openspec/changes/doc-technical/proposal.md) for motivation and capability scope.

Reference style inspection (`/home/miguel/git/poc-training-k8s-cluster-kubeadm/k8s-cluster-kubeadm.pdf` and `scripts/generate_html_pdf.py`) revealed an exact, clean toolchain already installed on this machine:
- HTML5 + CSS3 print stylesheet (`@page` A4 portrait, `18mm 14mm` margins, running `@bottom-left` / `@bottom-right` footers, Inter/JetBrains Mono typography with system fallbacks, cover page with badge/title/2-column metadata grid, rounded `#f8fafc` TOC card, `#0f172a -> #1e3a8a` gradient section banners, dark `#0f172a` code blocks, slate tables, semantic callout boxes).
- `/usr/bin/google-chrome --headless --no-sandbox --disable-gpu --no-pdf-header-footer --print-to-pdf=...` producing crisp A4 PDFs with live internal anchor links and PDF named destinations (`#sec-1`, `#sec-1-1`, ...).
- `pypdf 5.9.0` post-processing resolving Chrome's `named_destinations` to exact page numbers and writing a hierarchical Document Outlines tree (`writer.add_outline_item`) for the PDF client side panel.

## Goals / Non-Goals

**Goals:**
- Generate `docketeer-store/docs/doc-technical.pdf` in Spanish (keeping exact English code identifiers, paths, and symbols) with a cohesive visual style matching `k8s-cluster-kubeadm.pdf`.
- Guarantee dual navigation: an embedded clickable `Índice General` on page 2 AND a full hierarchical bookmark tree in the PDF viewer sidebar (`PageMode = /UseOutlines`).
- Ground every table, folder tree, port/adapter listing, model schema, endpoint list, Helm/KEDA topology, and dependency version in the real repositories (`docketeer-store`, `docketeer-backend`, `docketeer-frontend`).
- Render 4 crisp, inline SVG vector architecture diagrams that never blur or clip across page boundaries.

**Non-Goals:**
- Modifying any backend/frontend application code, OpenAPI contract, or Kubernetes Helm chart.
- Depending on external online services or runtime web fonts to render cleanly (CSS uses Google Fonts `@import` matching the reference stylesheet with clean local sans-serif/monospace fallbacks so offline rendering remains sharp).
- Adding LaTeX or external Python dependencies outside standard library + already-installed system `pypdf` and `/usr/bin/google-chrome`.

## Decisions

### 1. Reproducible Single-Script Generator (`docketeer-store/docs/generate_technical_pdf.py`)
- **Decision**: Place `generate_technical_pdf.py`, generated `doc-technical.html`, and compiled `doc-technical.pdf` inside `docketeer-store/docs/`.
- **Rationale**: Keeps the cross-repo technical manual versioned inside `docketeer-store` (the central platform hub for specs, contracts, and delivery) and allows regenerating the PDF in one command (`python3 docs/generate_technical_pdf.py`) whenever the architecture evolves.
- **Alternatives considered**: Pandoc + XeLaTeX (rejected—would deviate visually from `k8s-cluster-kubeadm.pdf`'s modern HTML/CSS card & banner aesthetic); storing only a static binary PDF without source (rejected—unmaintainable).

### 2. Dual Index & Automatic Sidebar Outlines via `pypdf` + `/UseOutlines`
- **Decision**: Every chapter (`h2` inside `.section-banner` with `id="sec-N"`) and subsection (`h3` with `id="sec-N-M"`) uses deterministic anchor IDs referenced by both the embedded HTML `<ul class="toc">` and the Python `OUTLINE_STRUCTURE` tree. After Chrome writes the raw PDF, `pypdf` resolves every anchor via `reader.named_destinations`, injects nested outline items, sets `writer.page_mode = "/UseOutlines"`, and fails loudly if any anchor fails to resolve.
- **Rationale**: Chrome headless generates clickable internal links and `named_destinations` but does not populate the PDF Outline tree or set `PageMode = /UseOutlines`; `pypdf` closes both gaps deterministically with zero manual page-number hardcoding.

### 3. Inline Vector SVG Diagrams instead of Raster PNGs or Plain ASCII Boxes
- **Decision**: Embed 4 hand-crafted responsive `<svg viewBox="...">` architecture diagrams directly inside the HTML (Global Multirepo Architecture, Hexagonal Ports & Adapters, Two-Pool Ingestion + Hybrid RAG Flow, and Kubernetes + KEDA Deployment Topology) styled with the document's `#0f172a` / `#1e3a8a` / `#326ce5` / `#e0f2fe` palette, while rendering the 3-repository folder trees inside dark `#0f172a` monospace code blocks matching `k8s-cluster-kubeadm.pdf` Section 3.2.
- **Rationale**: Inline SVGs render at infinite vector sharpness in Chrome headless PDFs, require zero external image asset loading, and stay visually consistent with the blue/slate theme; dark monospace blocks give folder trees maximum readability.

### 4. Eight-Chapter Information Architecture
1. **Portada & Resumen Ejecutivo**: Badge `DOCKETEER ARCHITECTURE • DOCUMENTACIÓN TÉCNICA`, título bicolor, subtítulo, caja de resumen ejecutivo del proyecto y ficha técnica de 6 métricas clave (arquitectura, repositorios, pipeline, motor RAG, perfiles de inferencia, despliegue K8s/KEDA).
2. **Índice General (página 2)**: Tabla de contenidos embebida clicable reflejando exactamente los 8 capítulos y sus subsecciones.
3. **Cap. 1 — Resumen del Proyecto y Arquitectura Global**: Principios (contract-first OpenAPI 3.1, multirepo, hexagonal, escalado horizontal two-pool, multi-tenancy `collection_id`), Diagrama SVG 1 (Arquitectura Global) y matriz de responsabilidades de los 3 repositorios.
4. **Cap. 2 — Estructura de Carpetas del Proyecto (Folder Tree)**: Árboles comentados completos de `docketeer-store`, `docketeer-backend` y `docketeer-frontend` + tabla de convenciones y límites entre repositorios.
5. **Cap. 3 — Arquitectura Hexagonal: Ports, Adapters y Servicios**: Diagrama SVG 2 (Hexagonal Core <-> 9 Ports <-> 15 Adapters), catálogo detallado de los 9 Ports (`app/ports/`), los 15 Adapters (`app/adapters/`), `provider_factory.py` (conmutación por variables de entorno) y los 4 servicios de dominio (`app/services/`).
6. **Cap. 4 — Modelos de Dominio, Persistencia y Contrato API (OpenAPI 3.1)**: Modelos Pydantic (`app/models/`), esquema PostgreSQL + Alembic (`collections`, `documents`, índice único parcial SHA-256), ciclo de vida de 7 estados, límites operacionales (`x-limits`), tabla de los 10 endpoints `/api/v1`, contratos SSE (`/events` y `/query`) y paridad automática `test_contract_parity.py`.
7. **Cap. 5 — Pipeline de Ingesta Two-Pool y Motor RAG Híbrido**: Diagrama SVG 3 (Two-Pool + RAG Híbrido), `StreamWorker` base (`XAUTOCLAIM`, `DocumentLockLease`, DLQ, heartbeat, graceful drain), Pool 1 (`worker-parse` Docling + OCR selectivo + `HybridChunker`), Pool 2 (`worker-embed` + `FastEmbedSparseEncoder` + `QdrantVectorStore` versionado atómico) y pipeline de recuperación (`Qdrant RRF` -> Reranker -> LLM con citas verificables `SourceCitation`).
8. **Cap. 6 — Aplicación Frontend (`docketeer-frontend`)**: Arquitectura SPA React 19 + TS estricto, generación de tipos `openapi-typescript`, cliente REST/SSE con `Last-Event-ID` y `AbortController`, mapa de componentes y hooks TanStack Query, y proxy Nginx no privilegiado endurecido.
9. **Cap. 7 — Infraestructura, Perfiles Multi-Tier, Hardening y Kubernetes + KEDA**: Diagrama SVG 4 (Topología K8s + KEDA), tabla comparativa de los 3 tiers (Dev CPU 16GB / On-Prem RTX 5090 32GB / AWS EKS + Bedrock + IRSA), hardening runtime (middlewares ASGI puros, CORS, headers de seguridad, rate limiting en Valkey, `/healthz`, `/metrics`) y desglose completo del chart Helm v3 + KEDA en `docketeer-store/delivery/`.
10. **Cap. 8 — Stack Tecnológico y Matriz Completa de Dependencias**: Tablas detalladas con versiones reales de `docketeer-backend/pyproject.toml`, `docketeer-frontend/package.json` y stack de infraestructura/K8s/observabilidad.

## Risks / Trade-offs

- **[Risk] Google Fonts `@import` in headless Chrome could fall back if offline** → Mitigate by specifying clean system fallback font stacks (`'Inter', -apple-system, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif` and `'JetBrains Mono', 'DejaVu Sans Mono', monospace`) so rendering looks crisp online or offline.
- **[Risk] Large tables or SVG diagrams split awkwardly across page boundaries** → Mitigate with `break-inside: avoid` on diagram containers, callouts, and compact tables, `thead { display: table-header-group; }` on multi-page tables, and visual inspection of every rendered PDF page before completing the change.
- **[Risk] Chrome `--print-to-pdf` anchor IDs might not register if elements are hidden or inside non-block wrappers** → Mitigate by placing `id="sec-..."` directly on visible `<div>`/`<h2>`/`<h3>` elements and asserting in `generate_technical_pdf.py` that 100% of `OUTLINE_STRUCTURE` IDs resolve to valid 0-based page numbers in `pypdf`.
