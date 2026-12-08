# Tasks

## 1. Codebase Inventory & Documentation Blueprint

- [x] 1.1 Audit exact symbol inventories across `docketeer-store`, `docketeer-backend`, and `docketeer-frontend` (folder trees, 9 ports in `app/ports/`, 15 adapters in `app/adapters/`, 4 services in `app/services/`, Pydantic & SQLAlchemy models, 10 `/api/v1` endpoints, frontend components/hooks, Helm/KEDA templates, and exact dependency versions from `pyproject.toml` and `package.json`) and confirm zero stale or missing entries before authoring the HTML generator.

## 2. Reproducible HTML/CSS + SVG Generator (`docketeer-store/docs/`)

- [x] 2.1 Create `docketeer-store/docs/generate_technical_pdf.py` with the A4 print CSS matching `k8s-cluster-kubeadm.pdf` (cover page with badge, two-tone title, executive project resume, and 2-column metadata grid; clickable embedded `Índice General`; `#0f172a -> #1e3a8a` section banners; slate tables; semantic callouts; dark `#0f172a` folder-tree/code blocks; running page footers), all 8 Spanish technical chapters, and 4 embedded vector SVG diagrams (Global Multirepo Architecture, Hexagonal Ports & Adapters, Two-Pool Ingestion & Hybrid RAG Pipeline, and Kubernetes + KEDA Topology), and verify `python3 -m py_compile docs/generate_technical_pdf.py` passes.
- [x] 2.2 Implement Chrome headless PDF compilation and `pypdf` post-processing inside `generate_technical_pdf.py` to resolve every `#sec-*` named destination, inject the full hierarchical Document Outlines tree (`reader.outline`), set `PageMode = /UseOutlines`, fail if any outline target is unresolved, and verify running `python3 docs/generate_technical_pdf.py` exits 0 and produces `docketeer-store/docs/doc-technical.html` and `docketeer-store/docs/doc-technical.pdf`.

## 3. PDF Structural & Visual Verification

- [x] 3.1 Verify `docketeer-store/docs/doc-technical.pdf` programmatically via `pdfinfo` and `pypdf` (A4 portrait page size, non-empty hierarchical outlines matching all 8 chapters and subsections, `PageMode == "/UseOutlines"`, internal link annotations on the embedded TOC page, and presence of all key architecture/port/adapter/folder-tree/dependency sections via `pdftotext`).
- [x] 3.2 Visually inspect rendered pages of `docketeer-store/docs/doc-technical.pdf` (cover, embedded index, SVG diagrams, folder trees, tables, banners, and footers) and fix any clipping, overflow, or awkward page break before completing the change.
