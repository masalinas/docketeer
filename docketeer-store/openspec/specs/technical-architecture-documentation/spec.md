# technical-architecture-documentation Specification

## Purpose

Defines the structure, content coverage, visual styling, navigation bookmarks, and reproducible build verification requirements for Docketeer's Spanish technical architecture manual published at `docketeer-store/docs/doc-technical.pdf`.

## Requirements

### Requirement: Publication-grade A4 PDF manual with cover, executive resume, and dual navigation index
The system SHALL generate `docketeer-store/docs/doc-technical.pdf` in Spanish (retaining exact English code identifiers) with an A4 portrait layout matching the visual palette and typography of `k8s-cluster-kubeadm.pdf`, including a dedicated cover page (badge, two-tone title, executive project resume, and 2-column technical metadata grid), an embedded clickable Table of Contents (`Índice General`), and hierarchical PDF Document Outlines (`PageMode = /UseOutlines`) for the PDF client side panel.

#### Scenario: Verifying dual index navigation in the compiled PDF
- **WHEN** `docketeer-store/docs/doc-technical.pdf` is inspected with `pypdf` and opened in a PDF client
- **THEN** the PDF MUST be A4 portrait, contain an embedded clickable `Índice General` linking to internal anchors, expose a non-empty hierarchical outline tree (`reader.outline`) matching top-level and subsection headings, and set `PageMode` to `/UseOutlines`

### Requirement: Complete codebase-grounded architectural coverage across all three repositories
The technical manual SHALL accurately document Docketeer's multirepo architecture, complete folder trees (`docketeer-store`, `docketeer-backend`, `docketeer-frontend`), hexagonal Ports and Adapters, domain and database models, core services, two-pool ingestion workers, React frontend, multi-tier infrastructure with Helm/KEDA and runtime hardening, and full dependency inventories.

#### Scenario: Auditing documented modules and inventories against actual repositories
- **WHEN** the extracted text of `docketeer-store/docs/doc-technical.pdf` is audited against the three repositories
- **THEN** every documented repository folder tree, all 9 Ports, all 15 Adapters, the 4 core services, the 10 `/api/v1` endpoints, the 7 document lifecycle states, the Helm/KEDA delivery topology, and backend/frontend dependencies MUST match the real codebase

### Requirement: Clean embedded vector diagrams and reference visual styling
The manual SHALL include clean embedded SVG vector diagrams (global multirepo architecture, hexagonal Ports & Adapters map, two-pool ingestion and hybrid RAG query pipeline, and Kubernetes/KEDA multi-tier deployment topology) styled with the reference `#0f172a` / `#1e3a8a` / `#326ce5` palette alongside dark `#0f172a` folder-tree/code blocks, gradient section banners, slate tables, callout boxes, and running page footers.

#### Scenario: Rendering and visually inspecting diagrams and page layout
- **WHEN** the compiled PDF pages are rendered and visually inspected
- **THEN** every SVG diagram, table, code/folder-tree block, banner, and callout box MUST render cleanly within A4 margins without clipping, overlapping text, or broken page headers/footers

### Requirement: Reproducible single-command documentation build in `docketeer-store/docs/`
The `docketeer-store/docs/` directory SHALL contain a self-contained generator script (`generate_technical_pdf.py`) and rendered HTML (`doc-technical.html`) that deterministically rebuilds `docketeer-store/docs/doc-technical.pdf` with Chrome headless and `pypdf` outline injection in a single command.

#### Scenario: Rebuilding `doc-technical.pdf` deterministically
- **WHEN** an operator executes `python3 docs/generate_technical_pdf.py` inside `docketeer-store`
- **THEN** the script MUST exit with status 0, write `docs/doc-technical.html` and `docs/doc-technical.pdf`, inject hierarchical PDF outlines, and verify that the output PDF is non-empty and valid
