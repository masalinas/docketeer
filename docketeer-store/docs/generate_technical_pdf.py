#!/usr/bin/env python3
"""Genera la documentación técnica HTML y compila docketeer-store/docs/doc-technical.pdf.

Pipeline reproducible:
1. Escribe HTML5 + CSS3 print A4 (con diagramas SVG vectoriales embebidos) en docs/doc-technical.html.
2. Compila a PDF A4 mediante Google Chrome headless (--print-to-pdf).
3. Inyecta el árbol jerárquico de marcadores (Document Outlines) con pypdf resolviendo
   los destinos con nombre (#sec-*) y establece PageMode=/UseOutlines para que el
   índice lateral esté disponible y abierto en clientes PDF.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from typing import Any

DOCS_DIR = os.path.dirname(os.path.abspath(__file__))
HTML_PATH = os.path.join(DOCS_DIR, "doc-technical.html")
PDF_PATH = os.path.join(DOCS_DIR, "doc-technical.pdf")

# =============================================================================
# Diagramas SVG Vectoriales (paleta #0f172a / #1e3a8a / #326ce5 / #e0f2fe)
# =============================================================================

SVG_GLOBAL_ARCHITECTURE = r"""
<div class="svg-figure">
  <svg viewBox="0 0 760 415" width="100%" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Arquitectura Global Multirepo de Docketeer">
    <defs>
      <linearGradient id="hdrGrad1" x1="0%" y1="0%" x2="100%" y2="0%">
        <stop offset="0%" stop-color="#0f172a"/>
        <stop offset="100%" stop-color="#1e3a8a"/>
      </linearGradient>
      <marker id="arrowBlue" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
        <path d="M 0 1 L 10 5 L 0 9 z" fill="#326ce5"/>
      </marker>
      <marker id="arrowSlate" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
        <path d="M 0 1 L 10 5 L 0 9 z" fill="#475569"/>
      </marker>
    </defs>

    <!-- Fondo -->
    <rect x="0" y="0" width="760" height="415" rx="10" fill="#f8fafc" stroke="#cbd5e1" stroke-width="1.2"/>

    <!-- Banda superior: docketeer-store (Gobernanza y Contrato) -->
    <rect x="18" y="14" width="724" height="46" rx="8" fill="url(#hdrGrad1)"/>
    <text x="34" y="34" fill="#ffffff" font-family="Inter, sans-serif" font-size="11.5" font-weight="700">docketeer-store — Fuente Única de Verdad (OpenAPI 3.1 + 22 Specs OpenSpec + Helm/KEDA Delivery)</text>
    <text x="34" y="50" fill="#93c5fd" font-family="JetBrains Mono, monospace" font-size="9">contracts/openapi.yaml  |  openspec/specs/ (22)  |  delivery/helm/docketeer/  |  docs/doc-technical.pdf</text>

    <!-- Capa 1: Cliente + docketeer-frontend -->
    <rect x="18" y="80" width="165" height="145" rx="8" fill="#ffffff" stroke="#326ce5" stroke-width="1.5"/>
    <rect x="18" y="80" width="165" height="26" rx="8" fill="#e0f2fe"/>
    <text x="100" y="97" text-anchor="middle" fill="#0369a1" font-family="Inter, sans-serif" font-size="10" font-weight="700">docketeer-frontend</text>
    <text x="30" y="123" fill="#0f172a" font-family="Inter, sans-serif" font-size="9.5" font-weight="600">React 19 + TS Estricto</text>
    <text x="30" y="138" fill="#475569" font-family="Inter, sans-serif" font-size="8.5">• TanStack Query v5</text>
    <text x="30" y="152" fill="#475569" font-family="Inter, sans-serif" font-size="8.5">• schema.d.ts (OpenAPI)</text>
    <text x="30" y="166" fill="#475569" font-family="Inter, sans-serif" font-size="8.5">• Uploader + Chat SSE</text>
    <rect x="28" y="178" width="145" height="36" rx="5" fill="#0f172a"/>
    <text x="100" y="193" text-anchor="middle" fill="#38bdf8" font-family="JetBrains Mono, monospace" font-size="8.5" font-weight="600">Nginx Unprivileged :8080</text>
    <text x="100" y="206" text-anchor="middle" fill="#cbd5e1" font-family="JetBrains Mono, monospace" font-size="7.5">/api/ proxy_buffering off</text>

    <!-- Capa 2: docketeer-backend (API + Two-Pool Workers) -->
    <rect x="218" y="80" width="262" height="218" rx="8" fill="#ffffff" stroke="#1e3a8a" stroke-width="1.6"/>
    <rect x="218" y="80" width="262" height="26" rx="8" fill="#1e3a8a"/>
    <text x="349" y="97" text-anchor="middle" fill="#ffffff" font-family="Inter, sans-serif" font-size="10" font-weight="700">docketeer-backend (Python 3.12 + uv)</text>

    <!-- FastAPI Gateway -->
    <rect x="232" y="116" width="234" height="68" rx="6" fill="#eff6ff" stroke="#93c5fd" stroke-width="1"/>
    <text x="242" y="132" fill="#1e3a8a" font-family="Inter, sans-serif" font-size="9.5" font-weight="700">FastAPI Gateway (Uvicorn :8000)</text>
    <text x="242" y="146" fill="#334155" font-family="JetBrains Mono, monospace" font-size="8">10 endpoints /api/v1 + /healthz + /metrics</text>
    <text x="242" y="159" fill="#475569" font-family="Inter, sans-serif" font-size="8">ASGI: RequestID, Security Headers, RateLimit</text>
    <text x="242" y="172" fill="#475569" font-family="Inter, sans-serif" font-size="8">Services: Ingestion, RagQuery, Health, Validation</text>

    <!-- Pool 1 Worker Parse -->
    <rect x="232" y="194" width="112" height="92" rx="6" fill="#f8fafc" stroke="#64748b" stroke-width="1"/>
    <text x="288" y="210" text-anchor="middle" fill="#0f172a" font-family="Inter, sans-serif" font-size="9" font-weight="700">Pool 1: worker-parse</text>
    <text x="240" y="226" fill="#475569" font-family="JetBrains Mono, monospace" font-size="7.8">stream:parse</text>
    <text x="240" y="239" fill="#334155" font-family="Inter, sans-serif" font-size="8">• Docling + OCR auto</text>
    <text x="240" y="252" fill="#334155" font-family="Inter, sans-serif" font-size="8">• HybridChunker</text>
    <text x="240" y="265" fill="#334155" font-family="Inter, sans-serif" font-size="8">• chunks.jsonl -&gt; S3</text>
    <text x="240" y="278" fill="#0369a1" font-family="Inter, sans-serif" font-size="7.8" font-weight="600">KEDA + XAUTOCLAIM</text>

    <!-- Pool 2 Worker Embed -->
    <rect x="354" y="194" width="112" height="92" rx="6" fill="#f8fafc" stroke="#64748b" stroke-width="1"/>
    <text x="410" y="210" text-anchor="middle" fill="#0f172a" font-family="Inter, sans-serif" font-size="9" font-weight="700">Pool 2: worker-embed</text>
    <text x="362" y="226" fill="#475569" font-family="JetBrains Mono, monospace" font-size="7.8">stream:embed</text>
    <text x="362" y="239" fill="#334155" font-family="Inter, sans-serif" font-size="8">• Dense batch embed</text>
    <text x="362" y="252" fill="#334155" font-family="Inter, sans-serif" font-size="8">• BM25 FastEmbed</text>
    <text x="362" y="265" fill="#334155" font-family="Inter, sans-serif" font-size="8">• Qdrant Upsert v1</text>
    <text x="362" y="278" fill="#0369a1" font-family="Inter, sans-serif" font-size="7.8" font-weight="600">KEDA + Lock Lease</text>

    <!-- Capa 3: Backing Stores (Derecha) -->
    <rect x="515" y="80" width="227" height="218" rx="8" fill="#ffffff" stroke="#475569" stroke-width="1.3"/>
    <rect x="515" y="80" width="227" height="26" rx="8" fill="#334155"/>
    <text x="628" y="97" text-anchor="middle" fill="#ffffff" font-family="Inter, sans-serif" font-size="10" font-weight="700">Almacenamiento y Mensajería</text>

    <rect x="528" y="114" width="201" height="38" rx="5" fill="#f1f5f9" stroke="#cbd5e1"/>
    <text x="538" y="129" fill="#0f172a" font-family="Inter, sans-serif" font-size="9" font-weight="700">PostgreSQL 16 (asyncpg + Alembic)</text>
    <text x="538" y="143" fill="#475569" font-family="Inter, sans-serif" font-size="8">collections, documents, índice SHA-256</text>

    <rect x="528" y="159" width="201" height="38" rx="5" fill="#f1f5f9" stroke="#cbd5e1"/>
    <text x="538" y="174" fill="#0f172a" font-family="Inter, sans-serif" font-size="9" font-weight="700">SeaweedFS / Amazon S3 (aioboto3)</text>
    <text x="538" y="188" fill="#475569" font-family="Inter, sans-serif" font-size="8">raw/{col}/{doc}/ y parsed/{doc}/chunks.jsonl</text>

    <rect x="528" y="204" width="201" height="38" rx="5" fill="#f1f5f9" stroke="#cbd5e1"/>
    <text x="538" y="219" fill="#0f172a" font-family="Inter, sans-serif" font-size="9" font-weight="700">Valkey / Redis 7 (Streams + Pub/Sub)</text>
    <text x="538" y="233" fill="#475569" font-family="Inter, sans-serif" font-size="8">Colas, DLQ, Locks, Replay SSE, Rate Limit</text>

    <rect x="528" y="249" width="201" height="38" rx="5" fill="#f1f5f9" stroke="#cbd5e1"/>
    <text x="538" y="264" fill="#0f172a" font-family="Inter, sans-serif" font-size="9" font-weight="700">Qdrant (gRPC / REST Híbrido)</text>
    <text x="538" y="278" fill="#475569" font-family="Inter, sans-serif" font-size="8">Dense + Sparse BM25, Fusión RRF, Alias</text>

    <!-- Capa 4 (Inferior): Perfiles de Inferencia Multi-Tier -->
    <rect x="18" y="318" width="724" height="82" rx="8" fill="#ffffff" stroke="#0284c7" stroke-width="1.4"/>
    <rect x="18" y="318" width="724" height="24" rx="8" fill="#e0f2fe"/>
    <text x="380" y="334" text-anchor="middle" fill="#0369a1" font-family="Inter, sans-serif" font-size="9.5" font-weight="700">Inferencia Desacoplada vía provider_factory.py (Conmutación 100% por Variables de Entorno)</text>

    <rect x="32" y="350" width="218" height="40" rx="5" fill="#f8fafc" stroke="#cbd5e1"/>
    <text x="141" y="366" text-anchor="middle" fill="#0f172a" font-family="Inter, sans-serif" font-size="9" font-weight="700">Tier 1: Dev CPU (16 GB)</text>
    <text x="141" y="381" text-anchor="middle" fill="#475569" font-family="Inter, sans-serif" font-size="8">Ollama + FastEmbed BM25 + FlashRank</text>

    <rect x="271" y="350" width="218" height="40" rx="5" fill="#eff6ff" stroke="#93c5fd"/>
    <text x="380" y="366" text-anchor="middle" fill="#1e3a8a" font-family="Inter, sans-serif" font-size="9" font-weight="700">Tier 2: On-Prem RTX 5090 (32 GB)</text>
    <text x="380" y="381" text-anchor="middle" fill="#334155" font-family="Inter, sans-serif" font-size="8">vLLM (Qwen2.5-14B) + Infinity (bge-m3)</text>

    <rect x="510" y="350" width="218" height="40" rx="5" fill="#f0fdf4" stroke="#86efac"/>
    <text x="619" y="366" text-anchor="middle" fill="#166534" font-family="Inter, sans-serif" font-size="9" font-weight="700">Tier 3: Cloud AWS EKS + KEDA</text>
    <text x="619" y="381" text-anchor="middle" fill="#15803d" font-family="Inter, sans-serif" font-size="8">Bedrock (Claude/Titan/Cohere) + IRSA</text>

    <!-- Flechas de conexión -->
    <line x1="183" y1="150" x2="218" y2="150" stroke="#326ce5" stroke-width="2" marker-end="url(#arrowBlue)"/>
    <text x="200" y="142" text-anchor="middle" fill="#1e3a8a" font-family="JetBrains Mono, monospace" font-size="7.5">REST/SSE</text>

    <line x1="480" y1="150" x2="515" y2="150" stroke="#475569" stroke-width="1.8" marker-end="url(#arrowSlate)"/>
    <line x1="480" y1="240" x2="515" y2="240" stroke="#475569" stroke-width="1.8" marker-end="url(#arrowSlate)"/>
    <line x1="349" y1="298" x2="349" y2="318" stroke="#326ce5" stroke-width="1.8" marker-end="url(#arrowBlue)"/>

    <!-- Línea punteada de contrato desde docketeer-store -->
    <line x1="100" y1="60" x2="100" y2="80" stroke="#326ce5" stroke-width="1.3" stroke-dasharray="3,2" marker-end="url(#arrowBlue)"/>
    <line x1="349" y1="60" x2="349" y2="80" stroke="#326ce5" stroke-width="1.3" stroke-dasharray="3,2" marker-end="url(#arrowBlue)"/>
  </svg>
  <div class="figure-caption">Figura 1.1: Arquitectura global multirepo de Docketeer, separación contract-first, pipeline two-pool y conmutación multi-tier.</div>
</div>
"""

SVG_HEXAGONAL = r"""
<div class="svg-figure">
  <svg viewBox="0 0 760 365" width="100%" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Arquitectura Hexagonal Ports y Adapters">
    <defs>
      <marker id="arrowHex" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
        <path d="M 0 1 L 10 5 L 0 9 z" fill="#1e3a8a"/>
      </marker>
    </defs>

    <rect x="0" y="0" width="760" height="365" rx="10" fill="#f8fafc" stroke="#cbd5e1" stroke-width="1.2"/>

    <!-- Columna Izquierda: Driving Adapters (Entrada) -->
    <rect x="16" y="18" width="168" height="328" rx="8" fill="#ffffff" stroke="#326ce5" stroke-width="1.4"/>
    <rect x="16" y="18" width="168" height="26" rx="8" fill="#e0f2fe"/>
    <text x="100" y="35" text-anchor="middle" fill="#0369a1" font-family="Inter, sans-serif" font-size="9.5" font-weight="700">Driving (Entrada)</text>

    <rect x="28" y="56" width="144" height="58" rx="6" fill="#eff6ff" stroke="#93c5fd"/>
    <text x="100" y="73" text-anchor="middle" fill="#1e3a8a" font-family="Inter, sans-serif" font-size="9" font-weight="700">API REST / SSE</text>
    <text x="100" y="87" text-anchor="middle" fill="#334155" font-family="JetBrains Mono, monospace" font-size="7.5">app/api/v1/*</text>
    <text x="100" y="101" text-anchor="middle" fill="#475569" font-family="Inter, sans-serif" font-size="7.8">10 endpoints + /healthz</text>

    <rect x="28" y="128" width="144" height="58" rx="6" fill="#f8fafc" stroke="#94a3b8"/>
    <text x="100" y="145" text-anchor="middle" fill="#0f172a" font-family="Inter, sans-serif" font-size="9" font-weight="700">Pool 1: Parse Worker</text>
    <text x="100" y="159" text-anchor="middle" fill="#334155" font-family="JetBrains Mono, monospace" font-size="7.5">ParseJobProcessor</text>
    <text x="100" y="173" text-anchor="middle" fill="#475569" font-family="Inter, sans-serif" font-size="7.8">StreamWorker (parse)</text>

    <rect x="28" y="200" width="144" height="58" rx="6" fill="#f8fafc" stroke="#94a3b8"/>
    <text x="100" y="217" text-anchor="middle" fill="#0f172a" font-family="Inter, sans-serif" font-size="9" font-weight="700">Pool 2: Embed Worker</text>
    <text x="100" y="231" text-anchor="middle" fill="#334155" font-family="JetBrains Mono, monospace" font-size="7.5">EmbedJobProcessor</text>
    <text x="100" y="245" text-anchor="middle" fill="#475569" font-family="Inter, sans-serif" font-size="7.8">StreamWorker (embed)</text>

    <rect x="28" y="272" width="144" height="60" rx="6" fill="#0f172a"/>
    <text x="100" y="290" text-anchor="middle" fill="#38bdf8" font-family="Inter, sans-serif" font-size="8.8" font-weight="700">ASGI Hardening</text>
    <text x="100" y="305" text-anchor="middle" fill="#e2e8f0" font-family="JetBrains Mono, monospace" font-size="7.3">RequestObservability</text>
    <text x="100" y="319" text-anchor="middle" fill="#e2e8f0" font-family="JetBrains Mono, monospace" font-size="7.3">RateLimit + CORS</text>

    <!-- Columna Centro: Core Services + Ports -->
    <rect x="210" y="18" width="236" height="328" rx="8" fill="#ffffff" stroke="#0f172a" stroke-width="1.7"/>
    <rect x="210" y="18" width="236" height="26" rx="8" fill="#0f172a"/>
    <text x="328" y="35" text-anchor="middle" fill="#ffffff" font-family="Inter, sans-serif" font-size="9.5" font-weight="700">Núcleo de Dominio + 9 Ports</text>

    <rect x="222" y="54" width="212" height="72" rx="6" fill="#eff6ff" stroke="#326ce5"/>
    <text x="328" y="70" text-anchor="middle" fill="#1e3a8a" font-family="Inter, sans-serif" font-size="9" font-weight="700">Servicios de Aplicación (app/services/)</text>
    <text x="232" y="85" fill="#0f172a" font-family="JetBrains Mono, monospace" font-size="7.8">• IngestionService   • RagQueryService</text>
    <text x="232" y="99" fill="#0f172a" font-family="JetBrains Mono, monospace" font-size="7.8">• HealthService      • validation.py</text>
    <text x="232" y="114" fill="#475569" font-family="Inter, sans-serif" font-size="7.8">Repositorios ORM: Collection &amp; Document</text>

    <!-- Lista de 9 módulos de Ports / 10 Protocols -->
    <rect x="222" y="136" width="212" height="198" rx="6" fill="#f8fafc" stroke="#1e3a8a" stroke-dasharray="4,2"/>
    <text x="328" y="152" text-anchor="middle" fill="#1e3a8a" font-family="Inter, sans-serif" font-size="8.8" font-weight="700">Puertos / Protocolos (app/ports/)</text>
    <text x="232" y="170" fill="#0f172a" font-family="JetBrains Mono, monospace" font-size="8">1. BlobStore</text>
    <text x="232" y="186" fill="#0f172a" font-family="JetBrains Mono, monospace" font-size="8">2. QueueBackend</text>
    <text x="232" y="202" fill="#0f172a" font-family="JetBrains Mono, monospace" font-size="8">3. EventBus</text>
    <text x="232" y="218" fill="#0f172a" font-family="JetBrains Mono, monospace" font-size="8">4. DocumentParser</text>
    <text x="232" y="234" fill="#0f172a" font-family="JetBrains Mono, monospace" font-size="8">5. EmbeddingProvider</text>
    <text x="232" y="250" fill="#0f172a" font-family="JetBrains Mono, monospace" font-size="8">6. SparseEncoder</text>
    <text x="232" y="266" fill="#0f172a" font-family="JetBrains Mono, monospace" font-size="8">7. VectorStore</text>
    <text x="232" y="282" fill="#0f172a" font-family="JetBrains Mono, monospace" font-size="8">8. VectorCleanupPort</text>
    <text x="232" y="298" fill="#0f172a" font-family="JetBrains Mono, monospace" font-size="8">9. RerankerProvider</text>
    <text x="232" y="314" fill="#0f172a" font-family="JetBrains Mono, monospace" font-size="8">10. LLMProvider</text>

    <!-- Columna Derecha: Driven Adapters -->
    <rect x="472" y="18" width="272" height="328" rx="8" fill="#ffffff" stroke="#0284c7" stroke-width="1.4"/>
    <rect x="472" y="18" width="272" height="26" rx="8" fill="#1e3a8a"/>
    <text x="608" y="35" text-anchor="middle" fill="#ffffff" font-family="Inter, sans-serif" font-size="9.5" font-weight="700">Driven Adapters (app/adapters/)</text>

    <rect x="484" y="54" width="248" height="72" rx="6" fill="#f1f5f9" stroke="#cbd5e1"/>
    <text x="494" y="69" fill="#0f172a" font-family="Inter, sans-serif" font-size="8.6" font-weight="700">Infraestructura &amp; Parsing</text>
    <text x="494" y="83" fill="#334155" font-family="JetBrains Mono, monospace" font-size="7.5">S3BlobStore  |  RedisStreamQueue</text>
    <text x="494" y="96" fill="#334155" font-family="JetBrains Mono, monospace" font-size="7.5">RedisEventBus  |  DoclingParser</text>
    <text x="494" y="109" fill="#334155" font-family="JetBrains Mono, monospace" font-size="7.5">QdrantVectorStore | QdrantVectorCleaner</text>
    <text x="494" y="121" fill="#334155" font-family="JetBrains Mono, monospace" font-size="7.5">FastEmbedSparseEncoder (BM25)</text>

    <rect x="484" y="136" width="248" height="86" rx="6" fill="#eff6ff" stroke="#93c5fd"/>
    <text x="494" y="151" fill="#1e3a8a" font-family="Inter, sans-serif" font-size="8.6" font-weight="700">OpenAI-Compatible / HTTP / Local</text>
    <text x="494" y="166" fill="#334155" font-family="JetBrains Mono, monospace" font-size="7.5">OpenAICompatibleEmbeddingProvider</text>
    <text x="494" y="180" fill="#334155" font-family="JetBrains Mono, monospace" font-size="7.5">OpenAICompatibleLLMProvider</text>
    <text x="494" y="194" fill="#334155" font-family="JetBrains Mono, monospace" font-size="7.5">HttpRerankerProvider (Infinity/TEI)</text>
    <text x="494" y="208" fill="#334155" font-family="JetBrains Mono, monospace" font-size="7.5">FlashRankReranker | NoopReranker</text>

    <rect x="484" y="232" width="248" height="62" rx="6" fill="#f0fdf4" stroke="#86efac"/>
    <text x="494" y="247" fill="#166534" font-family="Inter, sans-serif" font-size="8.6" font-weight="700">AWS Bedrock (IAM / IRSA)</text>
    <text x="494" y="262" fill="#14532d" font-family="JetBrains Mono, monospace" font-size="7.5">BedrockLLMProvider (Converse)</text>
    <text x="494" y="275" fill="#14532d" font-family="JetBrains Mono, monospace" font-size="7.5">BedrockEmbeddingProvider (Titan/Cohere)</text>
    <text x="494" y="288" fill="#14532d" font-family="JetBrains Mono, monospace" font-size="7.5">BedrockRerankerProvider (AgentRuntime)</text>

    <rect x="484" y="302" width="248" height="32" rx="6" fill="#0f172a"/>
    <text x="608" y="321" text-anchor="middle" fill="#38bdf8" font-family="JetBrains Mono, monospace" font-size="8" font-weight="600">provider_factory.py (Selección por ENV)</text>

    <!-- Flechas -->
    <line x1="184" y1="90" x2="210" y2="90" stroke="#1e3a8a" stroke-width="1.8" marker-end="url(#arrowHex)"/>
    <line x1="184" y1="160" x2="210" y2="160" stroke="#1e3a8a" stroke-width="1.8" marker-end="url(#arrowHex)"/>
    <line x1="184" y1="230" x2="210" y2="230" stroke="#1e3a8a" stroke-width="1.8" marker-end="url(#arrowHex)"/>

    <line x1="446" y1="90" x2="472" y2="90" stroke="#1e3a8a" stroke-width="1.8" marker-end="url(#arrowHex)"/>
    <line x1="446" y1="180" x2="472" y2="180" stroke="#1e3a8a" stroke-width="1.8" marker-end="url(#arrowHex)"/>
    <line x1="446" y1="265" x2="472" y2="265" stroke="#1e3a8a" stroke-width="1.8" marker-end="url(#arrowHex)"/>
  </svg>
  <div class="figure-caption">Figura 3.1: Arquitectura Hexagonal de docketeer-backend: desacoplamiento total del dominio mediante 9 módulos de Ports (10 Protocols) y 15 Adapters.</div>
</div>
"""

SVG_PIPELINE_AND_RAG = r"""
<div class="svg-figure">
  <svg viewBox="0 0 760 330" width="100%" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Pipeline Two-Pool de Ingesta y Flujo RAG Híbrido">
    <defs>
      <marker id="arrowP" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
        <path d="M 0 1 L 10 5 L 0 9 z" fill="#326ce5"/>
      </marker>
      <marker id="arrowG" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
        <path d="M 0 1 L 10 5 L 0 9 z" fill="#059669"/>
      </marker>
    </defs>

    <rect x="0" y="0" width="760" height="330" rx="10" fill="#f8fafc" stroke="#cbd5e1" stroke-width="1.2"/>

    <!-- Carril A: Pipeline de Ingesta Asíncrono -->
    <rect x="14" y="14" width="732" height="156" rx="8" fill="#ffffff" stroke="#1e3a8a" stroke-width="1.3"/>
    <rect x="14" y="14" width="732" height="24" rx="8" fill="#1e3a8a"/>
    <text x="26" y="30" fill="#ffffff" font-family="Inter, sans-serif" font-size="9.5" font-weight="700">A. Pipeline de Ingesta Asíncrono Two-Pool (7 estados: queued -&gt; parsing -&gt; chunking -&gt; embedding -&gt; indexing -&gt; ready | failed)</text>

    <!-- Paso 1 -->
    <rect x="26" y="50" width="122" height="74" rx="6" fill="#eff6ff" stroke="#326ce5"/>
    <text x="87" y="66" text-anchor="middle" fill="#1e3a8a" font-family="Inter, sans-serif" font-size="8.8" font-weight="700">1. Upload API</text>
    <text x="87" y="80" text-anchor="middle" fill="#334155" font-family="JetBrains Mono, monospace" font-size="7.4">POST /documents</text>
    <text x="87" y="94" text-anchor="middle" fill="#475569" font-family="Inter, sans-serif" font-size="7.6">Magic bytes + SHA-256</text>
    <text x="87" y="107" text-anchor="middle" fill="#475569" font-family="Inter, sans-serif" font-size="7.6">S3 raw/ + Postgres</text>
    <text x="87" y="119" text-anchor="middle" fill="#0369a1" font-family="Inter, sans-serif" font-size="7.5" font-weight="600">202 Accepted</text>

    <!-- Paso 2 -->
    <rect x="170" y="50" width="110" height="74" rx="6" fill="#fffbeb" stroke="#f59e0b"/>
    <text x="225" y="66" text-anchor="middle" fill="#92400e" font-family="Inter, sans-serif" font-size="8.6" font-weight="700">Valkey Stream 1</text>
    <text x="225" y="82" text-anchor="middle" fill="#78350f" font-family="JetBrains Mono, monospace" font-size="7.8">stream:parse</text>
    <text x="225" y="97" text-anchor="middle" fill="#92400e" font-family="JetBrains Mono, monospace" font-size="7.3">workers:parse</text>
    <text x="225" y="112" text-anchor="middle" fill="#b45309" font-family="Inter, sans-serif" font-size="7.4">DLQ: :parse:dead</text>

    <!-- Paso 3 -->
    <rect x="302" y="50" width="132" height="74" rx="6" fill="#f8fafc" stroke="#0f172a"/>
    <text x="368" y="66" text-anchor="middle" fill="#0f172a" font-family="Inter, sans-serif" font-size="8.6" font-weight="700">2. worker-parse</text>
    <text x="368" y="80" text-anchor="middle" fill="#334155" font-family="Inter, sans-serif" font-size="7.6">Docling + OCR selectivo</text>
    <text x="368" y="93" text-anchor="middle" fill="#334155" font-family="Inter, sans-serif" font-size="7.6">HybridChunker (512 tok)</text>
    <text x="368" y="106" text-anchor="middle" fill="#0369a1" font-family="JetBrains Mono, monospace" font-size="7.3">parsed/{id}/chunks.jsonl</text>
    <text x="368" y="119" text-anchor="middle" fill="#475569" font-family="Inter, sans-serif" font-size="7.3">Lock Lease + Heartbeat</text>

    <!-- Paso 4 -->
    <rect x="456" y="50" width="110" height="74" rx="6" fill="#fffbeb" stroke="#f59e0b"/>
    <text x="511" y="66" text-anchor="middle" fill="#92400e" font-family="Inter, sans-serif" font-size="8.6" font-weight="700">Valkey Stream 2</text>
    <text x="511" y="82" text-anchor="middle" fill="#78350f" font-family="JetBrains Mono, monospace" font-size="7.8">stream:embed</text>
    <text x="511" y="97" text-anchor="middle" fill="#92400e" font-family="JetBrains Mono, monospace" font-size="7.3">workers:embed</text>
    <text x="511" y="112" text-anchor="middle" fill="#b45309" font-family="Inter, sans-serif" font-size="7.4">DLQ: :embed:dead</text>

    <!-- Paso 5 -->
    <rect x="588" y="50" width="144" height="74" rx="6" fill="#f0fdf4" stroke="#16a34a"/>
    <text x="660" y="66" text-anchor="middle" fill="#166534" font-family="Inter, sans-serif" font-size="8.6" font-weight="700">3. worker-embed</text>
    <text x="660" y="80" text-anchor="middle" fill="#14532d" font-family="Inter, sans-serif" font-size="7.6">Dense Batch + BM25</text>
    <text x="660" y="93" text-anchor="middle" fill="#14532d" font-family="Inter, sans-serif" font-size="7.6">Qdrant Atomic Upsert</text>
    <text x="660" y="106" text-anchor="middle" fill="#15803d" font-family="JetBrains Mono, monospace" font-size="7.3">chunks_active alias</text>
    <text x="660" y="119" text-anchor="middle" fill="#166534" font-family="Inter, sans-serif" font-size="7.5" font-weight="700">status = ready</text>

    <!-- Barra SSE Eventos -->
    <rect x="26" y="134" width="706" height="26" rx="5" fill="#0f172a"/>
    <text x="379" y="151" text-anchor="middle" fill="#38bdf8" font-family="JetBrains Mono, monospace" font-size="8">Bus SSE Tiempo Real: Pub/Sub events:pipeline + Replay events:history (Last-Event-ID) -&gt; GET /api/v1/events</text>

    <line x1="148" y1="87" x2="170" y2="87" stroke="#326ce5" stroke-width="1.8" marker-end="url(#arrowP)"/>
    <line x1="280" y1="87" x2="302" y2="87" stroke="#326ce5" stroke-width="1.8" marker-end="url(#arrowP)"/>
    <line x1="434" y1="87" x2="456" y2="87" stroke="#326ce5" stroke-width="1.8" marker-end="url(#arrowP)"/>
    <line x1="566" y1="87" x2="588" y2="87" stroke="#326ce5" stroke-width="1.8" marker-end="url(#arrowP)"/>

    <!-- Carril B: Pipeline de Recuperación RAG Híbrido -->
    <rect x="14" y="186" width="732" height="130" rx="8" fill="#ffffff" stroke="#059669" stroke-width="1.3"/>
    <rect x="14" y="186" width="732" height="24" rx="8" fill="#065f46"/>
    <text x="26" y="202" fill="#ffffff" font-family="Inter, sans-serif" font-size="9.5" font-weight="700">B. Motor de Consulta RAG Híbrido con Citas Verificables (POST /api/v1/query — JSON o SSE Streaming)</text>

    <rect x="26" y="224" width="122" height="76" rx="6" fill="#f0fdf4" stroke="#10b981"/>
    <text x="87" y="241" text-anchor="middle" fill="#065f46" font-family="Inter, sans-serif" font-size="8.6" font-weight="700">1. Query Encoding</text>
    <text x="87" y="256" text-anchor="middle" fill="#334155" font-family="Inter, sans-serif" font-size="7.6">Dense Vector (Provider)</text>
    <text x="87" y="269" text-anchor="middle" fill="#334155" font-family="Inter, sans-serif" font-size="7.6">+ Sparse BM25 Vector</text>
    <text x="87" y="283" text-anchor="middle" fill="#047857" font-family="JetBrains Mono, monospace" font-size="7.2">collection_id + doc_ids</text>

    <rect x="172" y="224" width="144" height="76" rx="6" fill="#eff6ff" stroke="#326ce5"/>
    <text x="244" y="241" text-anchor="middle" fill="#1e3a8a" font-family="Inter, sans-serif" font-size="8.6" font-weight="700">2. Qdrant Hybrid RRF</text>
    <text x="244" y="256" text-anchor="middle" fill="#334155" font-family="Inter, sans-serif" font-size="7.6">Prefetch Dense + Sparse</text>
    <text x="244" y="269" text-anchor="middle" fill="#334155" font-family="Inter, sans-serif" font-size="7.6">Fusion.RRF nativo</text>
    <text x="244" y="283" text-anchor="middle" fill="#1e40af" font-family="JetBrains Mono, monospace" font-size="7.2">oversample = top_k x 4</text>

    <rect x="340" y="224" width="126" height="76" rx="6" fill="#f8fafc" stroke="#64748b"/>
    <text x="403" y="241" text-anchor="middle" fill="#0f172a" font-family="Inter, sans-serif" font-size="8.6" font-weight="700">3. Cross-Encoder</text>
    <text x="403" y="256" text-anchor="middle" fill="#334155" font-family="Inter, sans-serif" font-size="7.6">Noop / FlashRank /</text>
    <text x="403" y="269" text-anchor="middle" fill="#334155" font-family="Inter, sans-serif" font-size="7.6">HTTP Infinity / Bedrock</text>
    <text x="403" y="283" text-anchor="middle" fill="#475569" font-family="Inter, sans-serif" font-size="7.3">Fallback seguro ante error</text>

    <rect x="490" y="224" width="114" height="76" rx="6" fill="#f8fafc" stroke="#0f172a"/>
    <text x="547" y="241" text-anchor="middle" fill="#0f172a" font-family="Inter, sans-serif" font-size="8.6" font-weight="700">4. Prompt + LLM</text>
    <text x="547" y="256" text-anchor="middle" fill="#334155" font-family="Inter, sans-serif" font-size="7.6">Contexto citado [1..N]</text>
    <text x="547" y="269" text-anchor="middle" fill="#334155" font-family="Inter, sans-serif" font-size="7.6">+ Historial multi-turno</text>
    <text x="547" y="283" text-anchor="middle" fill="#0369a1" font-family="Inter, sans-serif" font-size="7.3">Zero-hit safe fallback</text>

    <rect x="624" y="224" width="108" height="76" rx="6" fill="#0f172a"/>
    <text x="678" y="241" text-anchor="middle" fill="#38bdf8" font-family="Inter, sans-serif" font-size="8.6" font-weight="700">5. Respuesta</text>
    <text x="678" y="256" text-anchor="middle" fill="#e2e8f0" font-family="JetBrains Mono, monospace" font-size="7.3">event: sources</text>
    <text x="678" y="269" text-anchor="middle" fill="#e2e8f0" font-family="JetBrains Mono, monospace" font-size="7.3">event: token*</text>
    <text x="678" y="282" text-anchor="middle" fill="#86efac" font-family="JetBrains Mono, monospace" font-size="7.3">event: done</text>

    <line x1="148" y1="262" x2="172" y2="262" stroke="#059669" stroke-width="1.8" marker-end="url(#arrowG)"/>
    <line x1="316" y1="262" x2="340" y2="262" stroke="#059669" stroke-width="1.8" marker-end="url(#arrowG)"/>
    <line x1="466" y1="262" x2="490" y2="262" stroke="#059669" stroke-width="1.8" marker-end="url(#arrowG)"/>
    <line x1="604" y1="262" x2="624" y2="262" stroke="#059669" stroke-width="1.8" marker-end="url(#arrowG)"/>
  </svg>
  <div class="figure-caption">Figura 5.1: Flujo asíncrono de ingesta en dos pools independientes (A) y pipeline de recuperación híbrida RRF con streaming SSE (B).</div>
</div>
"""

SVG_K8S_KEDA = r"""
<div class="svg-figure">
  <svg viewBox="0 0 760 355" width="100%" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Topología de Despliegue Kubernetes y KEDA">
    <defs>
      <marker id="arrowK8s" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
        <path d="M 0 1 L 10 5 L 0 9 z" fill="#326ce5"/>
      </marker>
    </defs>

    <rect x="0" y="0" width="760" height="355" rx="10" fill="#f8fafc" stroke="#cbd5e1" stroke-width="1.2"/>

    <!-- Marco Namespace Kubernetes -->
    <rect x="16" y="14" width="526" height="326" rx="8" fill="#ffffff" stroke="#326ce5" stroke-width="1.6" stroke-dasharray="6,3"/>
    <rect x="16" y="14" width="526" height="26" rx="8" fill="#0f172a"/>
    <text x="28" y="31" fill="#ffffff" font-family="Inter, sans-serif" font-size="9.5" font-weight="700">Kubernetes Namespace: docketeer (Helm v3 Chart — Non-Root, PDB, NetworkPolicy)</text>

    <!-- Ingress SSE -->
    <rect x="30" y="54" width="112" height="62" rx="6" fill="#e0f2fe" stroke="#0284c7"/>
    <text x="86" y="71" text-anchor="middle" fill="#0369a1" font-family="Inter, sans-serif" font-size="8.8" font-weight="700">Ingress (Nginx)</text>
    <text x="86" y="85" text-anchor="middle" fill="#075985" font-family="JetBrains Mono, monospace" font-size="7.2">buffering: off</text>
    <text x="86" y="98" text-anchor="middle" fill="#075985" font-family="JetBrains Mono, monospace" font-size="7.2">timeout: 600s</text>
    <text x="86" y="110" text-anchor="middle" fill="#075985" font-family="JetBrains Mono, monospace" font-size="7.2">body: 512m</text>

    <!-- Frontend Deployment + HPA -->
    <rect x="164" y="54" width="152" height="62" rx="6" fill="#f8fafc" stroke="#326ce5"/>
    <text x="240" y="70" text-anchor="middle" fill="#0f172a" font-family="Inter, sans-serif" font-size="8.8" font-weight="700">Deployment: frontend</text>
    <text x="240" y="84" text-anchor="middle" fill="#475569" font-family="JetBrains Mono, monospace" font-size="7.4">UID 101 | /healthz</text>
    <text x="240" y="98" text-anchor="middle" fill="#1e3a8a" font-family="Inter, sans-serif" font-size="7.6" font-weight="600">HPA (2..6) + PDB (min 1)</text>
    <text x="240" y="110" text-anchor="middle" fill="#64748b" font-family="Inter, sans-serif" font-size="7.2">Service :80 -&gt; :8080</text>

    <!-- API Deployment + HPA + ServiceMonitor -->
    <rect x="342" y="54" width="184" height="84" rx="6" fill="#eff6ff" stroke="#1e3a8a" stroke-width="1.3"/>
    <text x="434" y="70" text-anchor="middle" fill="#1e3a8a" font-family="Inter, sans-serif" font-size="8.8" font-weight="700">Deployment: api (Uvicorn)</text>
    <text x="434" y="84" text-anchor="middle" fill="#334155" font-family="JetBrains Mono, monospace" font-size="7.4">UID 1000 | liveness /healthz</text>
    <text x="434" y="97" text-anchor="middle" fill="#334155" font-family="JetBrains Mono, monospace" font-size="7.4">readiness /api/v1/health</text>
    <text x="434" y="110" text-anchor="middle" fill="#0369a1" font-family="Inter, sans-serif" font-size="7.6" font-weight="600">HPA (2..12) + PDB + /metrics</text>
    <text x="434" y="125" text-anchor="middle" fill="#475569" font-family="Inter, sans-serif" font-size="7.3">ServiceMonitor (Prometheus)</text>

    <!-- Alembic Hook Job -->
    <rect x="30" y="134" width="286" height="44" rx="6" fill="#fffbeb" stroke="#f59e0b"/>
    <text x="173" y="151" text-anchor="middle" fill="#92400e" font-family="Inter, sans-serif" font-size="8.6" font-weight="700">Helm Hook Job: pre-install, pre-upgrade</text>
    <text x="173" y="167" text-anchor="middle" fill="#78350f" font-family="JetBrains Mono, monospace" font-size="7.8">alembic upgrade head (sin race conditions entre réplicas API)</text>

    <!-- KEDA Autoscaling Box -->
    <rect x="30" y="194" width="496" height="132" rx="6" fill="#f8fafc" stroke="#0f172a" stroke-width="1.2"/>
    <text x="44" y="212" fill="#0f172a" font-family="Inter, sans-serif" font-size="9" font-weight="700">KEDA Autoscaling (keda.sh/v1alpha1) — TriggerAuthentication (Valkey Secret)</text>

    <rect x="44" y="224" width="224" height="88" rx="6" fill="#ffffff" stroke="#326ce5"/>
    <text x="156" y="240" text-anchor="middle" fill="#1e3a8a" font-family="Inter, sans-serif" font-size="8.8" font-weight="700">ScaledObject: worker-parse</text>
    <text x="156" y="254" text-anchor="middle" fill="#334155" font-family="JetBrains Mono, monospace" font-size="7.4">redis-streams: stream:parse</text>
    <text x="156" y="267" text-anchor="middle" fill="#475569" font-family="JetBrains Mono, monospace" font-size="7.3">group: workers:parse | lag &gt;= 2</text>
    <text x="156" y="281" text-anchor="middle" fill="#0369a1" font-family="Inter, sans-serif" font-size="7.6">0..16 réplicas | Grace 60s</text>
    <text x="156" y="295" text-anchor="middle" fill="#64748b" font-family="Inter, sans-serif" font-size="7.3">On-Prem: nvidia.com/gpu: 1</text>

    <rect x="288" y="224" width="224" height="88" rx="6" fill="#ffffff" stroke="#059669"/>
    <text x="400" y="240" text-anchor="middle" fill="#065f46" font-family="Inter, sans-serif" font-size="8.8" font-weight="700">ScaledObject: worker-embed</text>
    <text x="400" y="254" text-anchor="middle" fill="#334155" font-family="JetBrains Mono, monospace" font-size="7.4">redis-streams: stream:embed</text>
    <text x="400" y="267" text-anchor="middle" fill="#475569" font-family="JetBrains Mono, monospace" font-size="7.3">group: workers:embed | lag &gt;= 5</text>
    <text x="400" y="281" text-anchor="middle" fill="#047857" font-family="Inter, sans-serif" font-size="7.6">0..20 réplicas | Grace 60s</text>
    <text x="400" y="295" text-anchor="middle" fill="#64748b" font-family="Inter, sans-serif" font-size="7.3">Heartbeat exec liveness probe</text>

    <!-- Columna Derecha: Servicios Gestionados / Externos -->
    <rect x="562" y="14" width="182" height="326" rx="8" fill="#ffffff" stroke="#475569" stroke-width="1.3"/>
    <rect x="562" y="14" width="182" height="26" rx="8" fill="#334155"/>
    <text x="653" y="31" text-anchor="middle" fill="#ffffff" font-family="Inter, sans-serif" font-size="9.2" font-weight="700">Servicios Externos / Cloud</text>

    <rect x="574" y="54" width="158" height="46" rx="5" fill="#f1f5f9" stroke="#cbd5e1"/>
    <text x="653" y="71" text-anchor="middle" fill="#0f172a" font-family="Inter, sans-serif" font-size="8.5" font-weight="700">RDS PostgreSQL 16</text>
    <text x="653" y="86" text-anchor="middle" fill="#475569" font-family="JetBrains Mono, monospace" font-size="7.2">TCP :5432</text>

    <rect x="574" y="110" width="158" height="46" rx="5" fill="#f1f5f9" stroke="#cbd5e1"/>
    <text x="653" y="127" text-anchor="middle" fill="#0f172a" font-family="Inter, sans-serif" font-size="8.5" font-weight="700">ElastiCache Valkey</text>
    <text x="653" y="142" text-anchor="middle" fill="#475569" font-family="JetBrains Mono, monospace" font-size="7.2">TCP :6379 (TLS en EKS)</text>

    <rect x="574" y="166" width="158" height="46" rx="5" fill="#f1f5f9" stroke="#cbd5e1"/>
    <text x="653" y="183" text-anchor="middle" fill="#0f172a" font-family="Inter, sans-serif" font-size="8.5" font-weight="700">Amazon S3 / SeaweedFS</text>
    <text x="653" y="198" text-anchor="middle" fill="#475569" font-family="JetBrains Mono, monospace" font-size="7.2">IRSA (:443) o S3 (:8333)</text>

    <rect x="574" y="222" width="158" height="46" rx="5" fill="#f1f5f9" stroke="#cbd5e1"/>
    <text x="653" y="239" text-anchor="middle" fill="#0f172a" font-family="Inter, sans-serif" font-size="8.5" font-weight="700">Qdrant Cloud / Cluster</text>
    <text x="653" y="254" text-anchor="middle" fill="#475569" font-family="JetBrains Mono, monospace" font-size="7.2">REST :6333 / gRPC :6334</text>

    <rect x="574" y="278" width="158" height="48" rx="5" fill="#f0fdf4" stroke="#16a34a"/>
    <text x="653" y="295" text-anchor="middle" fill="#166534" font-family="Inter, sans-serif" font-size="8.5" font-weight="700">AWS Bedrock / vLLM</text>
    <text x="653" y="310" text-anchor="middle" fill="#15803d" font-family="JetBrains Mono, monospace" font-size="7.2">HTTPS :443 o :8000/:7997</text>

    <!-- Flechas internas y externas -->
    <line x1="142" y1="85" x2="164" y2="85" stroke="#326ce5" stroke-width="1.8" marker-end="url(#arrowK8s)"/>
    <line x1="316" y1="85" x2="342" y2="85" stroke="#326ce5" stroke-width="1.8" marker-end="url(#arrowK8s)"/>
    <line x1="526" y1="95" x2="562" y2="95" stroke="#326ce5" stroke-width="1.6" marker-end="url(#arrowK8s)"/>
    <line x1="526" y1="255" x2="562" y2="255" stroke="#326ce5" stroke-width="1.6" marker-end="url(#arrowK8s)"/>
  </svg>
  <div class="figure-caption">Figura 7.1: Topología de despliegue del chart Helm v3 de Docketeer con HPA, KEDA Redis Streams, migraciones por hook y NetworkPolicy.</div>
</div>
"""

# =============================================================================
# Documento HTML Completo (Estilo visual alineado con k8s-cluster-kubeadm.pdf)
# =============================================================================

HTML_CONTENT = f"""<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="UTF-8">
  <title>Arquitectura Técnica de Docketeer — Plataforma RAG Privada y Escalable</title>
  <style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700;800&family=JetBrains+Mono:wght@400;500;700&display=swap');

    @page {{
      size: A4 portrait;
      margin: 18mm 14mm 18mm 14mm;
      @bottom-right {{
        content: "Página " counter(page);
        font-family: 'Inter', -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
        font-size: 8pt;
        color: #64748b;
      }}
      @bottom-left {{
        content: "Docketeer RAG Platform — Documentación Técnica de Arquitectura";
        font-family: 'Inter', -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
        font-size: 8pt;
        color: #64748b;
      }}
    }}

    * {{
      box-sizing: border-box;
    }}

    body {{
      font-family: 'Inter', -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
      font-size: 9.6pt;
      line-height: 1.52;
      color: #1e293b;
      background-color: #ffffff;
      margin: 0;
      padding: 0;
    }}

    /* Portada */
    .cover {{
      page-break-after: always;
      display: flex;
      flex-direction: column;
      justify-content: center;
      min-height: 92vh;
      padding: 28px 14px;
    }}

    .badge-doc {{
      display: inline-block;
      align-self: flex-start;
      background-color: #e0f2fe;
      color: #0369a1;
      font-weight: 700;
      font-size: 8.8pt;
      padding: 6px 14px;
      border-radius: 9999px;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      margin-bottom: 20px;
    }}

    .cover h1 {{
      font-size: 27pt;
      font-weight: 800;
      line-height: 1.15;
      color: #0f172a;
      margin: 0 0 14px 0;
    }}

    .cover h1 span {{
      color: #326ce5;
    }}

    .cover .subtitle {{
      font-size: 12.5pt;
      font-weight: 400;
      color: #475569;
      margin-bottom: 26px;
      line-height: 1.45;
    }}

    .cover-resume {{
      background-color: #f8fafc;
      border: 1px solid #e2e8f0;
      border-left: 4px solid #326ce5;
      border-radius: 8px;
      padding: 16px 18px;
      margin-bottom: 28px;
    }}

    .cover-resume-title {{
      font-size: 8.5pt;
      font-weight: 700;
      color: #1e3a8a;
      text-transform: uppercase;
      letter-spacing: 0.06em;
      margin-bottom: 8px;
    }}

    .cover-resume p {{
      font-size: 9.4pt;
      color: #334155;
      margin: 0 0 8px 0;
      line-height: 1.5;
    }}

    .cover-resume p:last-child {{
      margin-bottom: 0;
    }}

    .cover-meta {{
      border-top: 2px solid #e2e8f0;
      padding-top: 20px;
      margin-top: 8px;
      display: grid;
      grid-template-columns: repeat(2, 1fr);
      gap: 14px 20px;
    }}

    .meta-item {{
      font-size: 9.2pt;
    }}

    .meta-label {{
      color: #64748b;
      font-weight: 600;
      text-transform: uppercase;
      font-size: 7.8pt;
      letter-spacing: 0.05em;
    }}

    .meta-val {{
      color: #0f172a;
      font-weight: 600;
      margin-top: 2px;
    }}

    /* Índice General embebido */
    .toc {{
      background-color: #f8fafc;
      border: 1px solid #e2e8f0;
      border-radius: 8px;
      padding: 16px 22px;
      margin-bottom: 20px;
      page-break-after: always;
      font-size: 8.6pt;
    }}

    .toc h2 {{
      margin-top: 0;
      font-size: 14pt;
      margin-bottom: 12px;
      padding-bottom: 6px;
      border-bottom: 2px solid #cbd5e1;
      color: #0f172a;
    }}

    .toc ul {{
      list-style: none;
      padding-left: 0;
      margin: 0;
    }}

    .toc > ul > li {{
      margin-bottom: 6px;
    }}

    .toc > ul > li > a {{
      font-weight: 700;
      color: #1e3a8a;
      text-decoration: none;
      font-size: 9pt;
    }}

    .toc ul ul {{
      padding-left: 16px;
      margin-top: 2px;
      margin-bottom: 4px;
    }}

    .toc ul ul li {{
      margin-bottom: 2px;
    }}

    .toc ul ul li a {{
      font-weight: 400;
      color: #334155;
      text-decoration: none;
      font-size: 8.4pt;
    }}

    .toc-note {{
      margin-top: 12px;
      padding-top: 10px;
      border-top: 1px solid #e2e8f0;
      font-size: 8pt;
      color: #64748b;
    }}

    /* Títulos y Banners de Sección */
    h2 {{
      font-size: 15.5pt;
      font-weight: 700;
      color: #0f172a;
      border-bottom: 2px solid #e2e8f0;
      padding-bottom: 6px;
      margin-top: 24px;
      margin-bottom: 12px;
      page-break-after: avoid;
    }}

    .section-banner {{
      background: linear-gradient(135deg, #0f172a 0%, #1e3a8a 100%);
      color: #ffffff;
      padding: 14px 18px;
      border-radius: 8px;
      margin-top: 22px;
      margin-bottom: 16px;
      page-break-after: avoid;
    }}

    .section-banner h2 {{
      color: #ffffff;
      border: none;
      padding: 0;
      margin: 0;
      font-size: 15pt;
    }}

    .section-banner p {{
      color: #93c5fd;
      margin: 4px 0 0 0;
      font-size: 8.8pt;
    }}

    h3 {{
      font-size: 11.5pt;
      font-weight: 700;
      color: #1e3a8a;
      margin-top: 18px;
      margin-bottom: 8px;
      page-break-after: avoid;
    }}

    h4 {{
      font-size: 10pt;
      font-weight: 600;
      color: #334155;
      margin-top: 12px;
      margin-bottom: 6px;
      page-break-after: avoid;
    }}

    p {{
      margin-top: 0;
      margin-bottom: 9px;
    }}

    ul, ol {{
      margin-top: 0;
      margin-bottom: 10px;
      padding-left: 20px;
    }}

    li {{
      margin-bottom: 4px;
    }}

    /* Bloques de código y árboles de carpetas */
    pre {{
      background-color: #0f172a;
      color: #f8fafc;
      font-family: 'JetBrains Mono', 'DejaVu Sans Mono', monospace;
      font-size: 7.4pt;
      line-height: 1.42;
      padding: 11px 14px;
      border-radius: 6px;
      border-left: 4px solid #38bdf8;
      margin: 8px 0 14px 0;
      page-break-inside: avoid;
      white-space: pre-wrap;
      word-wrap: break-word;
      overflow-wrap: anywhere;
    }}

    pre.tree-block {{
      font-size: 7.2pt;
      line-height: 1.38;
      white-space: pre;
      page-break-inside: auto;
    }}

    code {{
      font-family: 'JetBrains Mono', 'DejaVu Sans Mono', monospace;
      font-size: 8.2pt;
      background-color: #f1f5f9;
      color: #0f172a;
      padding: 1.5px 4.5px;
      border-radius: 4px;
      border: 1px solid #e2e8f0;
      overflow-wrap: anywhere;
    }}

    pre code {{
      background-color: transparent;
      color: inherit;
      padding: 0;
      border: none;
      font-size: inherit;
    }}

    /* Cajas de Alerta */
    .alert {{
      padding: 11px 14px;
      border-radius: 6px;
      margin: 12px 0;
      font-size: 8.8pt;
      page-break-inside: avoid;
      border-left: 4px solid;
    }}

    .alert-note {{
      background-color: #f0f9ff;
      border-color: #0284c7;
      color: #075985;
    }}

    .alert-warning {{
      background-color: #fffbeb;
      border-color: #f59e0b;
      color: #92400e;
    }}

    .alert-important {{
      background-color: #fef2f2;
      border-color: #ef4444;
      color: #991b1b;
    }}

    .alert-title {{
      font-weight: 700;
      margin-bottom: 4px;
      text-transform: uppercase;
      font-size: 7.8pt;
      letter-spacing: 0.05em;
    }}

    /* Tablas */
    table {{
      width: 100%;
      border-collapse: collapse;
      margin: 10px 0 14px 0;
      font-size: 8.3pt;
      page-break-inside: auto;
    }}

    thead {{
      display: table-header-group;
    }}

    tr {{
      page-break-inside: avoid;
    }}

    th, td {{
      border: 1px solid #cbd5e1;
      padding: 6.5px 8.5px;
      text-align: left;
      vertical-align: top;
    }}

    th {{
      background-color: #1e293b;
      color: #ffffff;
      font-weight: 600;
    }}

    tr:nth-child(even) {{
      background-color: #f8fafc;
    }}

    /* Figuras SVG */
    .svg-figure {{
      margin: 12px 0 16px 0;
      page-break-inside: avoid;
      text-align: center;
    }}

    .svg-figure svg {{
      max-width: 100%;
      height: auto;
      display: block;
      margin: 0 auto;
    }}

    .figure-caption {{
      margin-top: 6px;
      font-size: 8.2pt;
      color: #64748b;
      font-style: italic;
      text-align: center;
    }}

    .page-break {{
      page-break-before: always;
    }}

    .compact-table td:nth-child(1) code,
    .compact-table td:nth-child(2) code,
    .compact-table td:nth-child(3) code {{
      font-size: 7.3pt;
      white-space: nowrap;
      word-break: normal;
      overflow-wrap: normal;
    }}

    .adapters-table td:nth-child(1) code,
    .adapters-table td:nth-child(2) code {{
      font-size: 7.3pt;
      white-space: nowrap;
      word-break: normal;
      overflow-wrap: normal;
    }}

    table.keep-together {{
      page-break-inside: avoid;
    }}

    .pill {{
      display: inline-block;
      background-color: #e0f2fe;
      color: #0369a1;
      font-family: 'JetBrains Mono', monospace;
      font-size: 7.5pt;
      font-weight: 600;
      padding: 1px 6px;
      border-radius: 4px;
    }}

    .pill-dark {{
      display: inline-block;
      background-color: #1e293b;
      color: #f8fafc;
      font-family: 'JetBrains Mono', monospace;
      font-size: 7.5pt;
      font-weight: 600;
      padding: 1px 6px;
      border-radius: 4px;
    }}
  </style>
</head>
<body>

<!-- ======================================================================= -->
<!-- PORTADA Y RESUMEN EJECUTIVO                                             -->
<!-- ======================================================================= -->
<div class="cover" id="sec-cover">
  <div class="badge-doc">DOCKETEER RAG PLATFORM &bull; DOCUMENTACIÓN TÉCNICA</div>
  <h1>Arquitectura Técnica de <span>Docketeer</span></h1>
  <div class="subtitle">
    Plataforma RAG Privada y Escalable Horizontalmente: Diseño Contract-First (OpenAPI 3.1),
    Arquitectura Hexagonal, Ingesta Asíncrona Two-Pool, Recuperación Híbrida RRF y Entrega en Kubernetes + KEDA
  </div>

  <div class="cover-resume">
    <div class="cover-resume-title">Resumen Ejecutivo del Proyecto</div>
    <p>
      <strong>Docketeer</strong> es una plataforma de Generación Aumentada por Recuperación (<em>RAG</em>) privada,
      modular y preparada para producción, diseñada para ingerir colecciones documentales heterogéneas
      (<code>PDF</code>, <code>DOCX</code>, <code>PPTX</code>, <code>TXT</code>, <code>MD</code>, <code>PNG</code>, <code>JPG</code>)
      y responder consultas multi-turno con <strong>citas verificables</strong> y streaming en tiempo real (SSE).
    </p>
    <p>
      Su arquitectura separa estrictamente el gobierno de especificaciones, contratos y entrega
      (<code>docketeer-store</code>), el núcleo de API y workers en Python 3.12 bajo arquitectura hexagonal
      (<code>docketeer-backend</code>) y la interfaz web React 19 con tipado estricto derivado del contrato OpenAPI
      (<code>docketeer-frontend</code>). Conmuta sin cambios de código entre desarrollo CPU local (<strong>Ollama</strong>),
      inferencia privada On-Premise en GPU (<strong>vLLM + Infinity en RTX 5090</strong>) y nube pública
      (<strong>AWS EKS + Bedrock + IRSA + KEDA</strong>).
    </p>
  </div>

  <div class="cover-meta">
    <div class="meta-item">
      <div class="meta-label">Organización Multirepo</div>
      <div class="meta-val">docketeer-store &bull; docketeer-backend &bull; docketeer-frontend</div>
    </div>
    <div class="meta-item">
      <div class="meta-label">Patrón Arquitectónico</div>
      <div class="meta-val">Contract-First (OpenAPI 3.1) + Hexagonal (9 Ports / 15 Adapters)</div>
    </div>
    <div class="meta-item">
      <div class="meta-label">Pipeline de Ingesta</div>
      <div class="meta-val">Two-Pool Redis Streams (worker-parse + worker-embed)</div>
    </div>
    <div class="meta-item">
      <div class="meta-label">Motor de Recuperación</div>
      <div class="meta-val">Qdrant Híbrido (Dense + BM25 FastEmbed + Fusión RRF)</div>
    </div>
    <div class="meta-item">
      <div class="meta-label">Perfiles de Inferencia</div>
      <div class="meta-val">Ollama (CPU) &bull; vLLM + Infinity (GPU) &bull; AWS Bedrock</div>
    </div>
    <div class="meta-item">
      <div class="meta-label">Despliegue y Escalado</div>
      <div class="meta-val">Docker Compose (CPU/GPU) &bull; Helm v3 + HPA + KEDA</div>
    </div>
  </div>
</div>

<!-- ======================================================================= -->
<!-- ÍNDICE GENERAL EMBEBIDO (CLICABLE)                                      -->
<!-- ======================================================================= -->
<div class="toc" id="sec-toc">
  <h2>Índice General</h2>
  <ul>
    <li><a href="#sec-1">1. Resumen del Proyecto y Arquitectura Global</a>
      <ul>
        <li><a href="#sec-1-1">1.1 Principios Arquitectónicos y Separación Multirepo</a></li>
        <li><a href="#sec-1-2">1.2 Diagrama de Arquitectura Global</a></li>
        <li><a href="#sec-1-3">1.3 Matriz de Responsabilidades por Repositorio</a></li>
      </ul>
    </li>
    <li><a href="#sec-2">2. Estructura de Carpetas del Proyecto (Folder Tree)</a>
      <ul>
        <li><a href="#sec-2-1">2.1 Repositorio docketeer-store (Gobierno, Contrato, Delivery y Docs)</a></li>
        <li><a href="#sec-2-2">2.2 Repositorio docketeer-backend (FastAPI, Hexagonal y Workers)</a></li>
        <li><a href="#sec-2-3">2.3 Repositorio docketeer-frontend (React 19, Vite y Nginx)</a></li>
      </ul>
    </li>
    <li><a href="#sec-3">3. Arquitectura Hexagonal: Ports, Adapters y Servicios</a>
      <ul>
        <li><a href="#sec-3-1">3.1 Mapa Hexagonal (Driving, Core, Ports y Driven Adapters)</a></li>
        <li><a href="#sec-3-2">3.2 Catálogo de Puertos y Protocolos (app/ports/)</a></li>
        <li><a href="#sec-3-3">3.3 Catálogo de Adaptadores y Provider Factory (app/adapters/)</a></li>
        <li><a href="#sec-3-4">3.4 Servicios de Dominio (app/services/)</a></li>
      </ul>
    </li>
    <li><a href="#sec-4">4. Modelos de Dominio, Persistencia y Contrato API (OpenAPI 3.1)</a>
      <ul>
        <li><a href="#sec-4-1">4.1 Modelos Pydantic v2 (app/models/) y Ciclo de Vida de 7 Estados</a></li>
        <li><a href="#sec-4-2">4.2 Esquema Relacional PostgreSQL 16 y Migraciones Alembic</a></li>
        <li><a href="#sec-4-3">4.3 Contrato OpenAPI 3.1, Límites x-limits y Streaming SSE</a></li>
      </ul>
    </li>
    <li><a href="#sec-5">5. Pipeline de Ingesta Two-Pool y Motor RAG Híbrido</a>
      <ul>
        <li><a href="#sec-5-1">5.1 Diagrama de Flujo End-to-End (Ingesta y Consulta RAG)</a></li>
        <li><a href="#sec-5-2">5.2 Runtime Compartido de Workers (StreamWorker y DocumentLockLease)</a></li>
        <li><a href="#sec-5-3">5.3 Pool 1 (worker-parse) y Pool 2 (worker-embed)</a></li>
        <li><a href="#sec-5-4">5.4 Recuperación Híbrida RRF, Reranking y Citas Verificables</a></li>
      </ul>
    </li>
    <li><a href="#sec-6">6. Aplicación Frontend (docketeer-frontend)</a>
      <ul>
        <li><a href="#sec-6-1">6.1 Tipado Derivado de OpenAPI, Cliente HTTP y Streaming SSE</a></li>
        <li><a href="#sec-6-2">6.2 Componentes UI, Hooks TanStack Query y Proxy Nginx Seguro</a></li>
      </ul>
    </li>
    <li><a href="#sec-7">7. Infraestructura, Despliegue Multi-Tier, Hardening y K8s + KEDA</a>
      <ul>
        <li><a href="#sec-7-1">7.1 Matriz de Perfiles de Despliegue (CPU, On-Prem GPU y AWS Cloud)</a></li>
        <li><a href="#sec-7-2">7.2 Hardening Runtime, Rate Limiting en Valkey y Observabilidad</a></li>
        <li><a href="#sec-7-3">7.3 Chart Helm v3, KEDA Autoscaling y Topología Kubernetes</a></li>
      </ul>
    </li>
    <li><a href="#sec-8">8. Stack Tecnológico y Matriz Completa de Dependencias</a>
      <ul>
        <li><a href="#sec-8-1">8.1 Dependencias del Backend (docketeer-backend/pyproject.toml)</a></li>
        <li><a href="#sec-8-2">8.2 Dependencias del Frontend (docketeer-frontend/package.json)</a></li>
        <li><a href="#sec-8-3">8.3 Infraestructura, Contenedores y Calidad Verificada</a></li>
      </ul>
    </li>
  </ul>
  <div class="toc-note">
    <strong>Navegación dual:</strong> Todos los elementos de este índice son enlaces clicables internos. Además, este PDF incorpora un árbol completo de marcadores (<em>Document Outlines</em>) accesible directamente en el panel lateral de tu visor PDF.
  </div>
</div>

<!-- ======================================================================= -->
<!-- CAPÍTULO 1                                                              -->
<!-- ======================================================================= -->
<div class="section-banner" id="sec-1">
  <h2>1. Resumen del Proyecto y Arquitectura Global</h2>
  <p>Visión de conjunto: estrategia contract-first, aislamiento multirepo, escalado horizontal two-pool y portabilidad multi-tier.</p>
</div>

<h3 id="sec-1-1">1.1 Principios Arquitectónicos y Separación Multirepo</h3>
<p>
  <strong>Docketeer</strong> resuelve el despliegue privado de búsqueda semántica y generación aumentada (RAG)
  sobre documentación corporativa evitando el acoplamiento a un único proveedor de modelos o infraestructura.
  La arquitectura se apoya en cinco decisiones estructurales:
</p>
<ul>
  <li><strong>Gobernanza Contract-First (OpenAPI 3.1):</strong> El archivo <code>docketeer-store/contracts/openapi.yaml</code> es la fuente única de verdad para todos los endpoints <code>/api/v1</code>, esquemas de error, límites operacionales (<code>x-limits</code>) y contratos SSE. El backend valida paridad automática en CI (<code>tests/test_contract_parity.py</code>) y el frontend genera sus tipos estrictos con <code>openapi-typescript</code>.</li>
  <li><strong>Arquitectura Hexagonal (Ports &amp; Adapters):</strong> Toda dependencia externa —almacenamiento de objetos, colas, bus de eventos, parser de documentos, embeddings densos, encoder disperso BM25, base vectorial, reranker y LLM— se consume exclusivamente a través de <code>Protocol</code> en <code>app/ports/</code> e implementaciones intercambiables en <code>app/adapters/</code>.</li>
  <li><strong>Ingesta Asíncrona Two-Pool:</strong> El procesamiento pesado de CPU/GPU (parsing Docling + OCR selectivo en <code>worker-parse</code>) se separa por completo de la vectorización e indexación (<code>worker-embed</code>) mediante dos streams independientes en Valkey/Redis, permitiendo escalar cada pool de forma autónoma con KEDA.</li>
  <li><strong>Multi-Tenancy Ligero y Deduplicación Determinista:</strong> Todas las entidades se segmentan por <code>collection_id</code> (con colección <code>default</code> presembrada). Un índice único parcial en PostgreSQL sobre <code>(collection_id, sha256) WHERE status != 'failed'</code> garantiza deduplicación idempotente sin bloquear reintentos tras fallos.</li>
  <li><strong>Borrado Limpio Cross-Store:</strong> Eliminar un documento purga coordinadamente el registro en PostgreSQL, los blobs <code>raw/</code> y <code>parsed/</code> en S3 y los vectores asociados en Qdrant.</li>
</ul>

<h3 id="sec-1-2">1.2 Diagrama de Arquitectura Global</h3>
{SVG_GLOBAL_ARCHITECTURE}

<h3 id="sec-1-3">1.3 Matriz de Responsabilidades por Repositorio</h3>
<table>
  <thead>
    <tr>
      <th style="width:20%">Repositorio</th>
      <th style="width:28%">Contenido Autorizado</th>
      <th style="width:32%">Responsabilidad Principal</th>
      <th style="width:20%">Restricción Clave</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <td><code>docketeer-store</code></td>
      <td><code>openspec/</code>, <code>contracts/openapi.yaml</code>, <code>delivery/helm/docketeer/</code>, <code>docs/</code></td>
      <td>Gobernanza OpenSpec (22 specs principales y 8 cambios archivados), contrato OpenAPI 3.1, chart Helm v3 + KEDA y documentación técnica.</td>
      <td>Cero código de aplicación o tests runtime.</td>
    </tr>
    <tr>
      <td><code>docketeer-backend</code></td>
      <td><code>app/</code>, <code>alembic/</code>, <code>tests/</code>, <code>Dockerfile</code>, <code>docker-compose*.yml</code></td>
      <td>API FastAPI, persistencia PostgreSQL, workers Pool 1/2, motor RAG híbrido Qdrant, adaptadores Ollama/vLLM/Infinity/Bedrock y hardening ASGI.</td>
      <td>Paridad 100% con <code>contracts/openapi.yaml</code>.</td>
    </tr>
    <tr>
      <td><code>docketeer-frontend</code></td>
      <td><code>src/</code>, <code>nginx.conf.template</code>, <code>Dockerfile</code>, <code>docker-compose.yml</code></td>
      <td>SPA React 19 + TS estricto, carga drag-and-drop con progreso SSE, chat RAG con citas interactivas y proxy inverso Nginx sin buffering.</td>
      <td>Tipos generados desde <code>openapi.yaml</code> (sin duplicar modelos a mano).</td>
    </tr>
  </tbody>
</table>

<!-- ======================================================================= -->
<!-- CAPÍTULO 2                                                              -->
<!-- ======================================================================= -->
<div class="section-banner page-break" id="sec-2">
  <h2>2. Estructura de Carpetas del Proyecto (Folder Tree)</h2>
  <p>Mapa exacto de directorios y archivos en los tres repositorios hermanos bajo /home/miguel/git/docketeer/.</p>
</div>

<h3 id="sec-2-1">2.1 Repositorio docketeer-store (Gobierno, Contrato, Delivery y Docs)</h3>
<p>
  Actúa como repositorio central de arquitectura, especificaciones, contrato de interfaz y despliegue declarativo en Kubernetes:
</p>
<pre class="tree-block"><code>docketeer-store/
├── .openspec-store/
│   └── store.yaml                             # Identificador del store standalone (--store docketeer-store)
├── contracts/
│   └── openapi.yaml                           # Contrato autoritativo OpenAPI 3.1 (10 endpoints, 30 esquemas, x-limits)
├── delivery/
│   ├── README.md                              # Runbook operativo de despliegue EKS / On-Prem GPU y rollback
│   └── helm/docketeer/                        # Chart Helm v3 completo para producción
│       ├── Chart.yaml                         # Metadatos del chart v1.0.0
│       ├── values.yaml                        # Valores base endurecidos (non-root, rate limit, KEDA, PDB, NetPol)
│       ├── values-aws-eks.yaml                # Overlay Cloud AWS EKS (Bedrock + IRSA S3 + ElastiCache TLS)
│       ├── values-onprem-gpu.yaml             # Overlay On-Premises GPU (vLLM + Infinity + nvidia.com/gpu)
│       └── templates/
│           ├── _helpers.tpl                   # Helpers de nombres, etiquetas, ServiceAccount y secretos
│           ├── serviceaccount.yaml            # ServiceAccount con anotaciones IRSA / EKS Pod Identity
│           ├── configmap.yaml                 # Variables de configuración no sensibles
│           ├── secret.yaml                    # Secreto opcional (en prod se recomienda secrets.existingSecret)
│           ├── job-migrations.yaml            # Helm Hook pre-install,pre-upgrade: alembic upgrade head
│           ├── deployment-api.yaml            # FastAPI/Uvicorn non-root UID 1000 (/healthz y /api/v1/health)
│           ├── service-api.yaml               # ClusterIP :8000
│           ├── deployment-frontend.yaml       # Nginx unprivileged UID 101 (/healthz)
│           ├── service-frontend.yaml          # ClusterIP :80 -> :8080
│           ├── deployment-worker-parse.yaml   # Pool 1 Docling (probe por heartbeat file, grace 60s)
│           ├── deployment-worker-embed.yaml   # Pool 2 Embeddings/Qdrant (probe por heartbeat file, grace 60s)
│           ├── hpa.yaml                       # HorizontalPodAutoscaler (autoscaling/v2) para api y frontend
│           ├── keda-scaledobjects.yaml        # TriggerAuthentication + ScaledObjects (stream:parse y stream:embed)
│           ├── pdb.yaml                       # PodDisruptionBudgets para api y frontend
│           ├── networkpolicy.yaml             # Default-deny ingress + egress explícito (DNS, stores, HTTPS)
│           ├── ingress.yaml                   # Ingress Nginx SSE-safe (buffering off, 600s, 512m)
│           └── servicemonitor.yaml            # ServiceMonitor Prometheus Operator (/metrics)
├── docs/
│   ├── generate_technical_pdf.py              # Script generador reproducible HTML + SVG + Chrome + pypdf Outlines
│   ├── doc-technical.html                     # Fuente HTML5/CSS3 generada
│   └── doc-technical.pdf                      # Manual técnico final A4 con doble índice
└── openspec/
    ├── config.yaml                            # Contexto de proyecto y schema spec-driven
    ├── specs/                                 # 22 especificaciones maestras validadas (--strict)
    └── changes/archive/                       # 8 cambios del roadmap completados y archivados</code></pre>

<h3 id="sec-2-2" class="page-break">2.2 Repositorio docketeer-backend (FastAPI, Hexagonal y Workers)</h3>
<p>
  Implementa el servidor API, los dos pools de workers asíncronos, las migraciones de base de datos, los adaptadores multi-tier y la suite completa de 121 pruebas automatizadas:
</p>
<pre class="tree-block"><code>docketeer-backend/
├── pyproject.toml                             # Dependencias Python 3.12 (uv), extras parse/embed/rerank, ruff, mypy
├── uv.lock                                    # Lockfile determinista de 186 paquetes
├── Dockerfile                                 # Multi-stage non-root (targets: api, worker-parse, worker-embed)
├── docker-compose.yml                         # Stack Dev CPU (Postgres, Valkey, SeaweedFS, Qdrant, API, Workers)
├── docker-compose.gpu.yml                     # Overlay On-Prem RTX 5090 (vLLM + Infinity + worker-parse CUDA)
├── Makefile                                   # Atajos operativos (up, down, up-gpu, down-gpu, lint, test)
├── .env.example / .env.gpu.example / .env.aws.example
├── alembic.ini &amp; alembic/
│   ├── env.py                                 # Runner asíncrono SQLAlchemy 2.0 + asyncpg
│   └── versions/0001_initial_collections_and_documents.py
├── infra/seaweedfs/                           # Configuración de almacenamiento S3 local
├── app/
│   ├── main.py                                # Factory create_app(), lifespan DI, middlewares ASGI y OpenAPI
│   ├── api/
│   │   ├── deps.py                            # Dependencias FastAPI (sesión DB, servicios desde app.state)
│   │   ├── ops.py                             # Infraestructura: GET /healthz y GET /metrics (fuera de OpenAPI)
│   │   └── v1/                                # Routers: collections, documents, events, query, health, router
│   ├── core/                                  # config, constants, contract, exceptions, logging, metrics, middleware
│   │                                          # y rate_limit (Valkey ventana fija)
│   ├── db/                                    # models.py (ORM), repositories.py, session.py
│   ├── models/                                # Esquemas Pydantic v2: common, collections, documents, events, health, query
│   ├── ports/                                 # 9 módulos de puertos (10 Protocols): blob_store, embeddings, event_bus, llm,
│   │                                          # parser, queue, reranker, vector_cleanup, vector_store
│   ├── adapters/                              # 14 módulos (15 adaptadores) + provider_factory.py
│   ├── services/                              # ingestion.py, rag_query.py, health.py, validation.py
│   └── workers/                               # base.py (StreamWorker + Lock), parse_main/processor, embed_main/processor
└── tests/                                     # 24 módulos de test (121 tests: unidad, integración, E2E, paridad OpenAPI)</code></pre>

<h3 id="sec-2-3">2.3 Repositorio docketeer-frontend (React 19, Vite y Nginx)</h3>
<p>
  Aplicación SPA en TypeScript estricto servida por un contenedor Nginx no privilegiado que actúa además como proxy inverso SSE hacia el backend:
</p>
<pre class="tree-block"><code>docketeer-frontend/
├── package.json &amp; package-lock.json           # React 19.1, Vite 6.2, TS 5.8, Tailwind 4.1, TanStack Query 5, Vitest
├── tsconfig.json &amp; vite.config.ts &amp; eslint.config.js
├── Dockerfile                                 # Multi-stage Node 22 build -&gt; nginxinc/nginx-unprivileged:1.27-alpine
├── docker-compose.yml                         # Servicio frontend :3000 -&gt; :8080 conectado al backend
├── nginx.conf.template                        # Proxy /api/ sin buffering SSE, /healthz y cabeceras de seguridad
├── index.html &amp; .env.example &amp; README.md
└── src/
    ├── main.tsx &amp; App.tsx &amp; index.css         # Entrada React 19, QueryClientProvider y layout principal
    ├── api/
    │   ├── schema.d.ts                        # Tipos autogenerados desde docketeer-store/contracts/openapi.yaml
    │   ├── types.ts                           # Re-exports ergonómicos y tipos de eventos SSE
    │   ├── client.ts                          # Cliente REST tipado + normalización del sobre Error
    │   ├── sse.ts                             # Parser SSE incremental con soporte Last-Event-ID
    │   ├── events.ts                          # Suscripción a GET /api/v1/events con reconexión automática
    │   ├── queryStream.ts                     # Streaming fetch POST /api/v1/query con AbortController
    │   └── api.test.ts                        # Pruebas de cliente HTTP, parser SSE y streaming
    ├── hooks/                                 # useCollections, useDocuments, useHealth, usePipelineEvents
    ├── components/                            # Shell (Header, Sidebar, HealthBadge, CreateCollectionModal),
    │                                          # Biblioteca (DocumentUploadZone, DocumentTable),
    │                                          # Chat RAG (ChatWorkspace, CitationList) + tests RTL
    └── utils/uploadValidation.ts              # Validación cliente (10 archivos, 50 MiB, extensiones permitidas)</code></pre>

<!-- ======================================================================= -->
<!-- CAPÍTULO 3                                                              -->
<!-- ======================================================================= -->
<div class="section-banner page-break" id="sec-3">
  <h2>3. Arquitectura Hexagonal: Ports, Adapters y Servicios</h2>
  <p>Aislamiento de la lógica de negocio respecto a motores de almacenamiento, colas, parsers y proveedores de IA.</p>
</div>

<h3 id="sec-3-1">3.1 Mapa Hexagonal (Driving, Core, Ports y Driven Adapters)</h3>
{SVG_HEXAGONAL}

<h3 id="sec-3-2">3.2 Catálogo de Puertos y Protocolos (app/ports/)</h3>
<p>
  Todos los puertos están declarados como <code>typing.Protocol</code> asíncronos (sin acoplarse a herencia rígida),
  facilitando tanto la inyección en tiempo de arranque (<code>lifespan</code>) como los dobles ligeros en memoria en los tests:
</p>
<table>
  <thead>
    <tr>
      <th style="width:20%">Módulo</th>
      <th style="width:22%">Protocol / DTOs</th>
      <th style="width:58%">Contrato Funcional</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <td><code>blob_store.py</code></td>
      <td><code>BlobStore</code></td>
      <td>Operaciones S3: <code>ensure_bucket</code>, <code>put_object</code>, <code>get_object</code>, <code>delete_object</code>, <code>delete_prefix</code> y <code>health_check</code>.</td>
    </tr>
    <tr>
      <td><code>queue.py</code></td>
      <td><code>QueueBackend</code></td>
      <td>Publicación de trabajos en streams Valkey/Redis (<code>enqueue_parse</code>, <code>enqueue_embed</code>) y comprobación de conectividad.</td>
    </tr>
    <tr>
      <td><code>event_bus.py</code></td>
      <td><code>EventBus</code>, <code>SSEMessage</code></td>
      <td>Emisión de eventos de pipeline en tiempo real (Pub/Sub + stream acotado de historial) y suscripción con replay por <code>Last-Event-ID</code>.</td>
    </tr>
    <tr>
      <td><code>parser.py</code></td>
      <td><code>DocumentParser</code>, <code>ParseResult</code>, <code>ParsedChunk</code></td>
      <td>Extracción estructurada de documentos y chunking semántico con metadatos de página, sección y orden de chunk.</td>
    </tr>
    <tr>
      <td><code>embeddings.py</code></td>
      <td><code>EmbeddingProvider</code>, <code>SparseEncoder</code>, <code>SparseVector</code></td>
      <td>Generación de vectores densos por lotes (con validación de dimensión) y codificación dispersa léxica BM25 en CPU local.</td>
    </tr>
    <tr>
      <td><code>vector_store.py</code></td>
      <td><code>VectorStore</code>, <code>ChunkPoint</code>, <code>RetrievedChunk</code></td>
      <td>Gestión de colecciones versionadas con alias, <code>upsert_document_chunks</code> atómico por documento y búsqueda híbrida <code>hybrid_search</code> (RRF).</td>
    </tr>
    <tr>
      <td><code>vector_cleanup.py</code></td>
      <td><code>VectorCleanupPort</code></td>
      <td>Puerto ligero de purga de vectores por <code>document_id</code> y diagnóstico de salud para el flujo <code>DELETE /documents/{{id}}</code>.</td>
    </tr>
    <tr>
      <td><code>reranker.py</code></td>
      <td><code>RerankerProvider</code></td>
      <td>Reordenación cross-encoder de candidatos recuperados devolviendo hasta <code>top_k</code> en orden descendente de relevancia.</td>
    </tr>
    <tr>
      <td><code>llm.py</code></td>
      <td><code>LLMProvider</code>, <code>ChatMessage</code>, <code>LLMResult</code>, <code>LLMStreamChunk</code></td>
      <td>Generación síncrona (<code>generate</code>) y streaming incremental de tokens (<code>stream</code>) con conteo de uso y diagnóstico <code>health_check</code>.</td>
    </tr>
  </tbody>
</table>

<h3 id="sec-3-3">3.3 Catálogo de Adaptadores y Provider Factory (app/adapters/)</h3>
<table class="adapters-table">
  <thead>
    <tr>
      <th style="width:31%">Adaptador</th>
      <th style="width:18%">Puerto</th>
      <th style="width:51%">Tecnología y Detalles de Implementación</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <td><code>S3BlobStore</code></td>
      <td><code>BlobStore</code></td>
      <td><code>aioboto3</code>. Modo path-style para SeaweedFS cuando <code>S3_ENDPOINT_URL</code> existe; cadena IAM/IRSA nativa cuando está vacío (Amazon S3).</td>
    </tr>
    <tr>
      <td><code>RedisStreamQueue</code></td>
      <td><code>QueueBackend</code></td>
      <td><code>redis.asyncio</code> <code>XADD</code> sobre <code>stream:parse</code> y <code>stream:embed</code> con metadatos de documento y colección.</td>
    </tr>
    <tr>
      <td><code>RedisEventBus</code></td>
      <td><code>EventBus</code></td>
      <td>Publica simultáneamente en Pub/Sub (<code>events:pipeline</code>) y stream acotado (<code>events:history</code>, <code>MAXLEN ~ 1000</code>) para replay SSE.</td>
    </tr>
    <tr>
      <td><code>DoclingParser</code></td>
      <td><code>DocumentParser</code></td>
      <td>Docling + <code>HybridChunker</code> + inspección <code>pypdfium2</code> de densidad textual para OCR selectivo (<code>auto</code> / <code>always</code> / <code>never</code>); bypass directo para <code>txt</code>/<code>md</code>.</td>
    </tr>
    <tr>
      <td><code>FastEmbedSparseEncoder</code></td>
      <td><code>SparseEncoder</code></td>
      <td>Encoder BM25 local CPU (<code>Qdrant/bm25</code> vía FastEmbed) con modo ligero <code>hash_bm25</code> para entornos sin descarga de modelos.</td>
    </tr>
    <tr>
      <td><code>QdrantVectorStore</code></td>
      <td><code>VectorStore</code></td>
      <td><code>AsyncQdrantClient</code> (REST/gRPC), colecciones versionadas <code>chunks_{{slug}}_{{dim}}</code>, alias <code>chunks_active</code>, índices payload, upsert atómico y <code>Fusion.RRF</code>.</td>
    </tr>
    <tr>
      <td><code>QdrantVectorCleaner</code></td>
      <td><code>VectorCleanupPort</code></td>
      <td>Eliminación filtrada por <code>document_id</code> en Qdrant durante <code>DELETE /api/v1/documents/{{id}}</code> (no-op seguro si Qdrant no está configurado).</td>
    </tr>
    <tr>
      <td><code>OpenAICompatibleEmbeddingProvider</code></td>
      <td><code>EmbeddingProvider</code></td>
      <td>Cliente <code>httpx.AsyncClient</code> contra <code>/v1/embeddings</code> (Ollama, Infinity, TEI, vLLM) con concurrencia acotada y validación estricta de dimensión.</td>
    </tr>
    <tr>
      <td><code>OpenAICompatibleLLMProvider</code></td>
      <td><code>LLMProvider</code></td>
      <td>Cliente <code>httpx.AsyncClient</code> contra <code>/v1/chat/completions</code> (sync y SSE streaming) con mapeo de errores 429/5xx a <code>RATE_LIMITED</code> y <code>MODEL_UNAVAILABLE</code>.</td>
    </tr>
    <tr>
      <td><code>NoopReranker</code><br/><code>FlashRankReranker</code><br/><code>HttpRerankerProvider</code></td>
      <td><code>RerankerProvider</code></td>
      <td>Tres estrategias: passthrough sin coste (<code>disabled</code>), cross-encoder ONNX en CPU (<code>flashrank</code>) y cliente HTTP compatible con Infinity/TEI (<code>http</code>).</td>
    </tr>
    <tr>
      <td><code>BedrockLLMProvider</code></td>
      <td><code>LLMProvider</code></td>
      <td>AWS Bedrock Converse API (<code>converse</code> y <code>converse_stream</code>), separación automática de mensajes <code>system</code> y autenticación vía cadena IAM/IRSA.</td>
    </tr>
    <tr>
      <td><code>BedrockEmbeddingProvider</code></td>
      <td><code>EmbeddingProvider</code></td>
      <td>Soporte nativo para <strong>Amazon Titan Embed Text v2</strong> y <strong>Cohere Embed</strong> con semáforo de concurrencia, validación de dimensión y reintentos.</td>
    </tr>
    <tr>
      <td><code>BedrockRerankerProvider</code></td>
      <td><code>RerankerProvider</code></td>
      <td>AWS <code>bedrock-agent-runtime</code> <code>rerank</code> con construcción automática de ARN regional (<code>build_bedrock_model_arn</code>).</td>
    </tr>
  </tbody>
</table>

<div class="alert alert-note">
  <div class="alert-title">Fábrica Unificada: app/adapters/provider_factory.py</div>
  Tanto el gateway FastAPI (<code>app/main.py</code>) como el Pool 2 (<code>app/workers/embed_main.py</code>) construyen los adaptadores de inferencia mediante <code>build_embedding_provider(cfg)</code>, <code>build_llm_provider(cfg)</code> y <code>build_reranker_provider(cfg)</code>, y cierran limpiamente clientes HTTP/SDK mediante <code>close_if_closable()</code>. Cambiar de Ollama a vLLM/Infinity o AWS Bedrock requiere únicamente modificar variables de entorno.
</div>

<h3 id="sec-3-4">3.4 Servicios de Dominio (app/services/)</h3>
<ul>
  <li><strong><code>validation.py</code> (<code>validate_and_read_uploads</code>):</strong> Valida lote (máx. 10 archivos), tamaño (máx. 50 MiB), extensión permitida, lectura en streaming con cálculo SHA-256, detección de <em>magic bytes</em> anti-spoofing y rechazo de PDFs cifrados (<code>ENCRYPTED_DOCUMENT</code>).</li>
  <li><strong><code>IngestionService</code> (<code>ingestion.py</code>):</strong> Orquesta la ingesta: verifica existencia de colección, deduplica por <code>(collection_id, sha256)</code>, sube raw a S3, inserta fila en PostgreSQL, encola trabajo en <code>stream:parse</code> y emite evento SSE <code>document.status_changed</code>; también implementa el borrado coordinado (Qdrant + S3 + Postgres).</li>
  <li><strong><code>RagQueryService</code> (<code>rag_query.py</code>):</strong> Ejecuta el flujo completo de consulta: valida colección, calcula vector denso + BM25 disperso, consulta Qdrant RRF, aplica reranking con fallback seguro, construye el prompt fundamentado con historial multi-turno (<code>build_rag_messages</code>), maneja respuestas seguras cuando no hay contexto (<em>zero-hit fallback</em>) y entrega JSON o eventos SSE.</li>
  <li><strong><code>HealthService</code> (<code>health.py</code>):</strong> Sondea en paralelo con timeout acotado las 7 dependencias (<code>postgres</code>, <code>redis</code>, <code>s3</code>, <code>qdrant</code>, <code>embeddings</code>, <code>llm</code>, <code>reranker</code>) devolviendo estado global <code>ok</code> (200), <code>degraded</code> (200) o <code>unhealthy</code> (503).</li>
</ul>

<!-- ======================================================================= -->
<!-- CAPÍTULO 4                                                              -->
<!-- ======================================================================= -->
<div class="section-banner page-break" id="sec-4">
  <h2>4. Modelos de Dominio, Persistencia y Contrato API (OpenAPI 3.1)</h2>
  <p>Esquemas Pydantic v2, tablas PostgreSQL 16 con Alembic y contrato HTTP/SSE compartido entre backend y frontend.</p>
</div>

<h3 id="sec-4-1">4.1 Modelos Pydantic v2 (app/models/) y Ciclo de Vida de 7 Estados</h3>
<p>
  Los modelos Pydantic de <code>app/models/</code> reflejan 1 a 1 los 30 esquemas definidos en <code>contracts/openapi.yaml</code>:
</p>
<table>
  <thead>
    <tr>
      <th style="width:20%">Módulo</th>
      <th style="width:40%">Modelos Principales</th>
      <th style="width:40%">Propósito</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <td><code>common.py</code></td>
      <td><code>Error</code>, <code>ErrorCode</code> (16 códigos), <code>DocumentStatus</code></td>
      <td>Sobre unificado de errores 4xx/5xx y enumeración de los 7 estados del ciclo de vida documental.</td>
    </tr>
    <tr>
      <td><code>collections.py</code></td>
      <td><code>Collection</code>, <code>CollectionCreateRequest</code>, <code>CollectionListResponse</code></td>
      <td>Multi-tenancy ligero por <code>collection_id</code> (regex <code>^[a-z0-9][a-z0-9_-]{{0,62}}$</code>).</td>
    </tr>
    <tr>
      <td><code>documents.py</code></td>
      <td><code>DocumentUploadResponse</code>, <code>DocumentListResponse</code>, <code>DocumentDetail</code>, <code>DocumentStatusResponse</code></td>
      <td>Respuesta 202 con flag <code>deduplicated</code>, paginación por cursor opaco y sondeo de progreso.</td>
    </tr>
    <tr>
      <td><code>events.py</code></td>
      <td><code>DocumentStatusChangedEvent</code>, <code>DocumentProgressEvent</code>, <code>HeartbeatEvent</code></td>
      <td>Payloads tipados del stream SSE de pipeline en <code>GET /api/v1/events</code>.</td>
    </tr>
    <tr>
      <td><code>query.py</code></td>
      <td><code>QueryRequest</code>, <code>QueryResponse</code>, <code>SourceCitation</code>, <code>QueryUsage</code>, eventos SSE <code>Query*Event</code></td>
      <td>Petición RAG (historial, <code>top_k</code>, filtro <code>document_ids</code>) y citas verificables con página/sección/extracto.</td>
    </tr>
    <tr>
      <td><code>health.py</code></td>
      <td><code>HealthResponse</code>, <code>HealthDependencies</code>, <code>DependencyHealth</code></td>
      <td>Diagnóstico agregado y por componente con latencia en milisegundos.</td>
    </tr>
  </tbody>
</table>

<p>
  <strong>Ciclo de vida de 7 estados:</strong>
  <span class="pill">queued</span> &rarr;
  <span class="pill">parsing</span> &rarr;
  <span class="pill">chunking</span> &rarr;
  <span class="pill">embedding</span> &rarr;
  <span class="pill">indexing</span> &rarr;
  <span class="pill-dark">ready</span> (o <span class="pill">failed</span> con detalle estructurado en <code>error_json</code>).
</p>

<h3 id="sec-4-2">4.2 Esquema Relacional PostgreSQL 16 y Migraciones Alembic</h3>
<p>
  Gestionado con SQLAlchemy 2.0 asíncrono (<code>asyncpg</code>) y migración inicial <code>alembic/versions/0001_initial_collections_and_documents.py</code>:
</p>
<table>
  <thead>
    <tr>
      <th style="width:18%">Tabla</th>
      <th style="width:46%">Columnas Clave</th>
      <th style="width:36%">Índices y Reglas de Integridad</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <td><code>collections</code></td>
      <td><code>collection_id</code> (PK, String 63), <code>name</code> (String 100), <code>description</code> (String 500), <code>created_at</code> (TZ)</td>
      <td>Semilla automática idempotente de la colección <code>default</code> en el arranque (<code>CollectionRepository.ensure_default</code>).</td>
    </tr>
    <tr>
      <td><code>documents</code></td>
      <td><code>id</code> (UUID PK), <code>collection_id</code> (FK RESTRICT), <code>filename</code>, <code>content_type</code>, <code>file_size_bytes</code> (BigInt), <code>sha256</code> (64), <code>s3_key</code>, <code>status</code>, <code>progress</code>, <code>page_count</code>, <code>chunk_count</code>, <code>error_json</code> (JSONB), <code>created_at</code>, <code>updated_at</code>, <code>completed_at</code></td>
      <td>
        <strong>Índice único parcial:</strong> <code>uq_documents_collection_sha256_active</code> sobre <code>(collection_id, sha256) WHERE status != 'failed'</code>.<br/>
        <strong>Paginación keyset:</strong> <code>ix_documents_created_id</code>.<br/>
        <strong>Filtrado:</strong> <code>ix_documents_collection_status</code>.
      </td>
    </tr>
  </tbody>
</table>

<h3 id="sec-4-3" class="page-break">4.3 Contrato OpenAPI 3.1, Límites x-limits y Streaming SSE</h3>
<table class="compact-table">
  <thead>
    <tr>
      <th style="width:8%">Método</th>
      <th style="width:36%">Ruta</th>
      <th style="width:20%">operationId</th>
      <th style="width:36%">Comportamiento y Códigos</th>
    </tr>
  </thead>
  <tbody>
    <tr><td><code>GET</code></td><td><code>/api/v1/collections</code></td><td><code>listCollections</code></td><td>Lista colecciones ordenadas (siempre incluye <code>default</code>).</td></tr>
    <tr><td><code>POST</code></td><td><code>/api/v1/collections</code></td><td><code>createCollection</code></td><td>Crea colección (<code>201</code>) o devuelve <code>409 COLLECTION_ALREADY_EXISTS</code>.</td></tr>
    <tr><td><code>POST</code></td><td><code>/api/v1/documents</code></td><td><code>uploadDocuments</code></td><td>Subida multipart (hasta 10 archivos &times; 50 MiB), deduplicación SHA-256, <code>202</code>.</td></tr>
    <tr><td><code>GET</code></td><td><code>/api/v1/documents</code></td><td><code>listDocuments</code></td><td>Listado con filtros (<code>collection_id</code>, <code>status</code>) y cursor keyset (20..100).</td></tr>
    <tr><td><code>GET</code></td><td><code>/api/v1/documents/{{document_id}}</code></td><td><code>getDocument</code></td><td>Detalle completo del documento con métricas de páginas/chunks y error.</td></tr>
    <tr><td><code>DELETE</code></td><td><code>/api/v1/documents/{{document_id}}</code></td><td><code>deleteDocument</code></td><td>Borrado limpio coordinado en Qdrant, S3 (<code>raw/</code> y <code>parsed/</code>) y Postgres (<code>204</code>).</td></tr>
    <tr><td><code>GET</code></td><td><code>/api/v1/documents/{{document_id}}/status</code></td><td><code>getDocumentStatus</code></td><td>Sondeo ligero de estado/progreso con cabecera <code>Retry-After: 2</code>.</td></tr>
    <tr><td><code>GET</code></td><td><code>/api/v1/events</code></td><td><code>streamPipelineEvents</code></td><td>SSE de ingesta con <code>Last-Event-ID</code> replay y <code>heartbeat</code> cada 15s.</td></tr>
    <tr><td><code>POST</code></td><td><code>/api/v1/query</code></td><td><code>executeRagQuery</code></td><td>Consulta RAG híbrida (JSON síncrono o SSE <code>sources &rarr; token* &rarr; done | error</code>).</td></tr>
    <tr><td><code>GET</code></td><td><code>/api/v1/health</code></td><td><code>getHealth</code></td><td>Diagnóstico de las 7 dependencias (<code>200 ok/degraded</code> o <code>503 unhealthy</code>).</td></tr>
  </tbody>
</table>

<div class="alert alert-warning">
  <div class="alert-title">Paridad Estricta del Contrato y Endpoints Operacionales</div>
  <code>tests/test_contract_parity.py</code> compara en cada ejecución de CI el conjunto exacto de rutas, verbos, <code>operationId</code>, tags, códigos HTTP y 28 esquemas núcleo generados por FastAPI contra <code>docketeer-store/contracts/openapi.yaml</code>. Por ello, los endpoints de infraestructura (<code>GET /healthz</code> y <code>GET /metrics</code>) se montan con <code>include_in_schema=False</code> para preservar la paridad al 100%.
</div>

<!-- ======================================================================= -->
<!-- CAPÍTULO 5                                                              -->
<!-- ======================================================================= -->
<div class="section-banner page-break" id="sec-5">
  <h2>5. Pipeline de Ingesta Two-Pool y Motor RAG Híbrido</h2>
  <p>Procesamiento resiliente con Redis Streams, Docling selectivo, indexación atómica en Qdrant y generación con citas.</p>
</div>

<h3 id="sec-5-1">5.1 Diagrama de Flujo End-to-End (Ingesta y Consulta RAG)</h3>
{SVG_PIPELINE_AND_RAG}

<h3 id="sec-5-2">5.2 Runtime Compartido de Workers (StreamWorker y DocumentLockLease)</h3>
<p>
  Ambos pools heredan la misma infraestructura de ejecución distribuida en <code>app/workers/base.py</code>,
  diseñada para tolerar caídas repentinas de pods y escalado dinámico con KEDA:
</p>
<ul>
  <li><strong>Consumer Groups de Valkey/Redis:</strong> Lectura concurrente acotada por semáforo (<code>XREADGROUP</code>) con nombres de consumidor únicos (<code>prefix-host-pid-uuid</code>).</li>
  <li><strong>Recuperación de Huérfanos (<code>XAUTOCLAIM</code>):</strong> Un bucle periódico reclama mensajes atascados en el PEL tras superar <code>claim_idle_ms</code> (60s por defecto). Si los reintentos alcanzan <code>max_attempts</code> (3), el mensaje se mueve a la cola de mensajes muertos (<code>stream:parse:dead</code> o <code>stream:embed:dead</code>) y el documento pasa a <code>failed</code>.</li>
  <li><strong>Lock Distribuido con Renovación (<code>DocumentLockLease</code>):</strong> Adquiere <code>SET doc:lock:{{pool}}:{{doc_id}} NX EX 30</code> y renueva periódicamente tanto el TTL del lock como el tiempo idle del PEL mientras el documento se procesa, liberando mediante script Lua atómico al finalizar.</li>
  <li><strong>Heartbeat y Apagado Elegante:</strong> Actualiza cada 5s <code>/tmp/worker_*_heartbeat</code> (usado por los liveness probes de Kubernetes) y ante <code>SIGTERM</code> deja de consumir nuevos trabajos drenando los en curso hasta <code>shutdown_grace_seconds</code> (45s &lt; 60s de K8s).</li>
</ul>

<h3 id="sec-5-3" class="page-break">5.3 Pool 1 (worker-parse) y Pool 2 (worker-embed)</h3>
<table class="keep-together">
  <thead>
    <tr>
      <th style="width:18%">Pool</th>
      <th style="width:22%">Entrada / Salida</th>
      <th style="width:60%">Responsabilidad y Persistencia</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <td><strong>Pool 1</strong><br/><code>worker-parse</code></td>
      <td>Lee <code>stream:parse</code><br/>Publica <code>stream:embed</code></td>
      <td><code>ParseJobProcessor</code> descarga el binario desde S3 (<code>raw/...</code>), decide OCR por página con <code>pypdfium2</code> (umbral 25 chars/página en modo <code>auto</code>), ejecuta <code>DoclingParser</code> + <code>HybridChunker</code> (máx. 512 tokens), persiste <code>document.md</code>, <code>document.json</code> y <code>chunks.jsonl</code> en S3 (<code>parsed/{{doc_id}}/</code>) y actualiza Postgres + SSE.</td>
    </tr>
    <tr>
      <td><strong>Pool 2</strong><br/><code>worker-embed</code></td>
      <td>Lee <code>stream:embed</code><br/>Indexa en Qdrant</td>
      <td><code>EmbedJobProcessor</code> lee <code>chunks.jsonl</code> de S3, calcula embeddings densos en lotes concurrentes y vectores dispersos BM25 (<code>FastEmbedSparseEncoder</code>), verifica colecciones versionadas (<code>chunks_{{model}}_{{dim}}</code> con alias <code>chunks_active</code>), ejecuta <code>upsert_document_chunks</code> atómico (borra chunks obsoletos e inserta nuevos con IDs deterministas) y marca el documento <code>ready</code>.</td>
    </tr>
  </tbody>
</table>

<h3 id="sec-5-4">5.4 Recuperación Híbrida RRF, Reranking y Citas Verificables</h3>
<p>
  Al recibir <code>POST /api/v1/query</code>, <code>RagQueryService</code> combina recuperación semántica y léxica con verificación estricta de fuentes:
</p>
<ol>
  <li><strong>Codificación Dual:</strong> Vectoriza la pregunta simultáneamente con <code>EmbeddingProvider</code> (denso) y <code>SparseEncoder</code> (disperso BM25).</li>
  <li><strong>Búsqueda Híbrida Nativa en Qdrant:</strong> Ejecuta dos consultas <code>prefetch</code> con filtros obligatorios por <code>collection_id</code> (y opcionalmente <code>document_ids</code>) sobremuestreando <code>top_k &times; 4</code> (máx. 50 candidatos) y combinando ambos rankings mediante <strong>Reciprocal Rank Fusion (<code>Fusion.RRF</code>)</strong>.</li>
  <li><strong>Reranking Cross-Encoder con Fallback:</strong> Pasa los candidatos por <code>RerankerProvider</code> (<code>Noop</code>, <code>FlashRank</code>, <code>HTTP Infinity/TEI</code> o <code>Bedrock</code>). Si el reranker falla y <code>RERANKER_FALLBACK_ON_ERROR=true</code>, degrada limpiamente al ranking RRF original.</li>
  <li><strong>Generación Fundamentada y Zero-Hit Safe Fallback:</strong> Si no existen chunks relevantes, responde de forma segura sin invocar el LLM ni alucinar. Con contexto, construye el prompt con citas numeradas <code>[1..N]</code> y devuelve JSON o streaming SSE (<code>sources</code> &rarr; <code>token*</code> &rarr; <code>done</code> con telemetría de tokens y latencia).</li>
</ol>

<!-- ======================================================================= -->
<!-- CAPÍTULO 6                                                              -->
<!-- ======================================================================= -->
<div class="section-banner page-break" id="sec-6">
  <h2>6. Aplicación Frontend (docketeer-frontend)</h2>
  <p>Interfaz React 19 en TypeScript estricto sincronizada con OpenAPI 3.1 y servida por Nginx endurecido.</p>
</div>

<h3 id="sec-6-1">6.1 Tipado Derivado de OpenAPI, Cliente HTTP y Streaming SSE</h3>
<ul>
  <li><strong>Cero Deriva de Tipos:</strong> El comando <code>npm run generate:types</code> ejecuta <code>openapi-typescript</code> directamente sobre <code>../docketeer-store/contracts/openapi.yaml</code> generando <code>src/api/schema.d.ts</code>. Toda petición y respuesta REST/SSE se valida en compilación con <code>tsc --noEmit</code> (<code>strict: true</code> y <code>noUncheckedIndexedAccess: true</code>).</li>
  <li><strong>Cliente REST Tipado (<code>src/api/client.ts</code>):</strong> Centraliza llamadas a <code>/api/v1/*</code>, normaliza los errores de contrato <code>Error(code, message, details)</code> y soporta subidas multipart.</li>
  <li><strong>Streaming SSE Robusto (<code>src/api/sse.ts</code>, <code>events.ts</code>, <code>queryStream.ts</code>):</strong> Implementa lectura incremental sobre <code>fetch</code> + <code>ReadableStream</code> (soportando <code>POST /api/v1/query</code> y reconexión con cabecera <code>Last-Event-ID</code> en <code>GET /api/v1/events</code>) con cancelación inmediata mediante <code>AbortController</code>.</li>
</ul>

<h3 id="sec-6-2">6.2 Componentes UI, Hooks TanStack Query y Proxy Nginx Seguro</h3>
<table>
  <thead>
    <tr>
      <th style="width:24%">Área</th>
      <th style="width:34%">Módulos</th>
      <th style="width:42%">Funcionalidad Clave</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <td><strong>Shell y Colecciones</strong></td>
      <td><code>Header.tsx</code>, <code>Sidebar.tsx</code>, <code>CreateCollectionModal.tsx</code>, <code>HealthBadge.tsx</code>, <code>useCollections.ts</code>, <code>useHealth.ts</code></td>
      <td>Selector multi-colección, creación con validación de slug e indicador en vivo de salud expandible con las 7 dependencias del backend.</td>
    </tr>
    <tr>
      <td><strong>Biblioteca Documental</strong></td>
      <td><code>DocumentUploadZone.tsx</code>, <code>DocumentTable.tsx</code>, <code>uploadValidation.ts</code>, <code>useDocuments.ts</code>, <code>usePipelineEvents.ts</code></td>
      <td>Drag-and-drop con validación local (10 archivos / 50 MiB), badges de deduplicación SHA-256, barras de progreso en tiempo real vía SSE, paginación por cursor, selección de subconjunto para chat y borrado confirmado.</td>
    </tr>
    <tr>
      <td><strong>Chat RAG y Citas</strong></td>
      <td><code>ChatWorkspace.tsx</code>, <code>CitationList.tsx</code></td>
      <td>Conversación multi-turno en streaming con botón Stop (<code>AbortController</code>) y tarjetas interactivas <code>SourceCitation</code> mostrando archivo, página, sección, índice de chunk, score y extracto.</td>
    </tr>
    <tr>
      <td><strong>Proxy Nginx Unprivileged</strong></td>
      <td><code>nginx.conf.template</code>, <code>Dockerfile</code> (UID 101, puerto 8080)</td>
      <td><code>server_tokens off</code>, cabeceras defensivas (<code>X-Content-Type-Options</code>, <code>X-Frame-Options</code>, <code>Referrer-Policy</code>, <code>Permissions-Policy</code>), endpoint local <code>GET /healthz</code> y proxy <code>/api/</code> con <code>proxy_buffering off</code>, timeouts de <code>600s</code> y <code>client_max_body_size 512M</code>.</td>
    </tr>
  </tbody>
</table>

<!-- ======================================================================= -->
<!-- CAPÍTULO 7                                                              -->
<!-- ======================================================================= -->
<div class="section-banner page-break" id="sec-7">
  <h2>7. Infraestructura, Despliegue Multi-Tier, Hardening y K8s + KEDA</h2>
  <p>Tres perfiles operativos (CPU, On-Prem RTX 5090 y AWS EKS), seguridad runtime y chart Helm v3 listo para producción.</p>
</div>

<h3 id="sec-7-1">7.1 Matriz de Perfiles de Despliegue (CPU, On-Prem GPU y AWS Cloud)</h3>
<table>
  <thead>
    <tr>
      <th style="width:17%">Componente</th>
      <th style="width:27%">Tier 1: Dev CPU (16 GB)</th>
      <th style="width:28%">Tier 2: On-Prem GPU (RTX 5090 32 GB)</th>
      <th style="width:28%">Tier 3: Cloud AWS EKS + KEDA</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <td><strong>LLM</strong></td>
      <td>Ollama (<code>qwen2.5:3b</code>)</td>
      <td>vLLM (<code>Qwen2.5-14B-Instruct-AWQ</code>)</td>
      <td>AWS Bedrock Converse (Claude 3.5 Sonnet)</td>
    </tr>
    <tr>
      <td><strong>Embeddings</strong></td>
      <td>Ollama (<code>nomic-embed-text</code>, 768d)</td>
      <td>Infinity CUDA (<code>BAAI/bge-m3</code>, 1024d)</td>
      <td>AWS Bedrock (Titan Embed v2 / Cohere, 1024d)</td>
    </tr>
    <tr>
      <td><strong>BM25 Disperso</strong></td>
      <td>FastEmbed CPU (<code>Qdrant/bm25</code>)</td>
      <td>FastEmbed CPU (<code>Qdrant/bm25</code>)</td>
      <td>FastEmbed CPU (<code>Qdrant/bm25</code>)</td>
    </tr>
    <tr>
      <td><strong>Reranker</strong></td>
      <td><code>disabled</code> o FlashRank ONNX</td>
      <td>Infinity HTTP (<code>bge-reranker-v2-m3</code>)</td>
      <td>AWS Bedrock Rerank (<code>cohere.rerank-v3-5</code>)</td>
    </tr>
    <tr>
      <td><strong>Almacenamiento</strong></td>
      <td>Postgres + SeaweedFS + Valkey + Qdrant (Compose)</td>
      <td>Compose + <code>docker-compose.gpu.yml</code> o K8s On-Prem</td>
      <td>RDS + Amazon S3 (IRSA) + ElastiCache Valkey TLS + Qdrant Cloud</td>
    </tr>
    <tr>
      <td><strong>Arranque</strong></td>
      <td><code>docker compose up --build -d</code></td>
      <td><code>make up-gpu</code> o <code>values-onprem-gpu.yaml</code></td>
      <td><code>helm upgrade --install -f values-aws-eks.yaml</code></td>
    </tr>
  </tbody>
</table>

<h3 id="sec-7-2">7.2 Hardening Runtime, Rate Limiting en Valkey y Observabilidad</h3>
<p>
  La capa de hardening de <code>docketeer-backend</code> está implementada sobre <strong>middlewares ASGI puros</strong>
  (evitando <code>BaseHTTPMiddleware</code> para no interferir ni bufferizar los streams SSE):
</p>
<ul>
  <li><strong>Correlación y Logging Estructurado (<code>app/core/middleware.py</code>):</strong> Sanea o genera <code>X-Request-ID</code> (regex <code>^[A-Za-z0-9._-]{{1,128}}$</code>), lo vincula a <code>structlog.contextvars</code> y lo devuelve en todas las respuestas junto a logs JSON con latencia y ruta normalizada.</li>
  <li><strong>Seguridad HTTP y CORS:</strong> Adjunta <code>X-Content-Type-Options: nosniff</code>, <code>X-Frame-Options: DENY</code>, <code>Referrer-Policy: strict-origin-when-cross-origin</code> y <code>Cache-Control: no-store</code> en <code>/api/*</code>, además de <code>CORSMiddleware</code> condicional por <code>CORS_ALLOWED_ORIGINS</code>.</li>
  <li><strong>Rate Limiting Distribuido (<code>app/core/rate_limit.py</code>):</strong> Contadores por ventana fija en Valkey/Redis sobre <code>POST /api/v1/documents</code> (30 req/min por defecto) y <code>POST /api/v1/query</code> (60 req/min). Emite <code>X-RateLimit-*</code>, devuelve <code>429</code> con el sobre de contrato <code>Error(code="RATE_LIMITED")</code> + <code>Retry-After</code> y soporta modo <em>fail-open</em> ante caídas transitorias de Redis.</li>
  <li><strong>Probes y Métricas Prometheus (<code>app/api/ops.py</code>, <code>app/core/metrics.py</code>):</strong> <code>GET /healthz</code> responde <code>200 {{"status":"ok"}}</code> en local sin consultar stores externos; <code>GET /metrics</code> expone <code>docketeer_http_requests_total</code>, <code>docketeer_http_request_duration_seconds</code>, <code>docketeer_sse_active_connections</code>, <code>docketeer_rate_limit_rejected_total</code> y <code>docketeer_rag_queries_total</code> con etiquetas normalizadas por plantilla de ruta.</li>
</ul>

<h3 id="sec-7-3">7.3 Chart Helm v3, KEDA Autoscaling y Topología Kubernetes</h3>
{SVG_K8S_KEDA}

<ul>
  <li><strong>Migraciones Seguras sin Condiciones de Carrera:</strong> <code>job-migrations.yaml</code> ejecuta <code>alembic upgrade head</code> en un hook Helm <code>pre-install,pre-upgrade</code> antes del rollout; los pods <code>api</code> arrancan directamente con <code>uvicorn --proxy-headers</code>.</li>
  <li><strong>Autoescalado Basado en Cola (KEDA):</strong> <code>keda-scaledobjects.yaml</code> escala <code>worker-parse</code> (<code>stream:parse</code> / <code>workers:parse</code>) y <code>worker-embed</code> (<code>stream:embed</code> / <code>workers:embed</code>) incluso desde 0 réplicas, con <code>terminationGracePeriodSeconds: 60</code> (&gt; 45s de drenaje interno) para no truncar documentos en vuelo.</li>
  <li><strong>Seguridad de Pods y Red:</strong> Todos los contenedores corren sin privilegios (<code>runAsNonRoot: true</code>, <code>allowPrivilegeEscalation: false</code>, <code>capabilities.drop: [ALL]</code>, <code>seccompProfile: RuntimeDefault</code>), protegidos por <code>PodDisruptionBudget</code> y <code>NetworkPolicy</code> (default-deny ingress + egress acotado).</li>
</ul>

<!-- ======================================================================= -->
<!-- CAPÍTULO 8                                                              -->
<!-- ======================================================================= -->
<div class="section-banner page-break" id="sec-8">
  <h2>8. Stack Tecnológico y Matriz Completa de Dependencias</h2>
  <p>Inventario exacto de librerías, extras opcionales, imágenes base y herramientas de verificación en los 3 repositorios.</p>
</div>

<h3 id="sec-8-1">8.1 Dependencias del Backend (docketeer-backend/pyproject.toml)</h3>
<table>
  <thead>
    <tr>
      <th style="width:24%">Paquete</th>
      <th style="width:16%">Versión Mín.</th>
      <th style="width:18%">Grupo / Extra</th>
      <th style="width:42%">Función en Docketeer</th>
    </tr>
  </thead>
  <tbody>
    <tr><td><code>fastapi</code> + <code>uvicorn[standard]</code></td><td><code>&gt;=0.115.0</code> / <code>&gt;=0.32.0</code></td><td>Core</td><td>Gateway HTTP asíncrono OpenAPI 3.1 y servidor ASGI.</td></tr>
    <tr><td><code>pydantic</code> + <code>pydantic-settings</code></td><td><code>&gt;=2.10.0</code> / <code>&gt;=2.6.0</code></td><td>Core</td><td>Validación estricta de contratos y configuración por entorno.</td></tr>
    <tr><td><code>sqlalchemy[asyncio]</code> + <code>asyncpg</code> + <code>alembic</code></td><td><code>&gt;=2.0.36</code> / <code>&gt;=0.30.0</code> / <code>&gt;=1.14.0</code></td><td>Core</td><td>ORM asíncrono PostgreSQL 16 y migraciones versionadas.</td></tr>
    <tr><td><code>aioboto3</code></td><td><code>&gt;=13.2.0</code></td><td>Core</td><td>Cliente S3 asíncrono (SeaweedFS/AWS S3) y SDK AWS Bedrock (Converse/Embed/Rerank).</td></tr>
    <tr><td><code>redis</code></td><td><code>&gt;=5.2.0</code></td><td>Core</td><td>Valkey/Redis 7 Streams, Pub/Sub SSE, locks distribuidos y rate limiting.</td></tr>
    <tr><td><code>qdrant-client</code></td><td><code>&gt;=1.12.0</code></td><td>Core</td><td>Cliente Qdrant REST/gRPC con soporte híbrido denso + disperso RRF.</td></tr>
    <tr><td><code>httpx</code> + <code>sse-starlette</code></td><td><code>&gt;=0.28.0</code> / <code>&gt;=2.2.0</code></td><td>Core</td><td>Clientes HTTP/SSE hacia Ollama/vLLM/Infinity y emisor SSE en FastAPI.</td></tr>
    <tr><td><code>pypdfium2</code> + <code>python-multipart</code> + <code>pyyaml</code></td><td><code>&gt;=4.30.0</code> / <code>&gt;=0.0.18</code> / <code>&gt;=6.0.2</code></td><td>Core</td><td>Inspección PDF para OCR selectivo, uploads multipart y carga del contrato OpenAPI.</td></tr>
    <tr><td><code>structlog</code><br/><code>prometheus-client</code></td><td><code>&gt;=24.4.0</code> / <code>&gt;=0.21.0</code></td><td>Core</td><td>Logging JSON correlacionado por <code>request_id</code> y métricas <code>/metrics</code>.</td></tr>
    <tr><td><code>docling</code> + <code>docling-core</code></td><td><code>&gt;=2.25.0</code> / <code>&gt;=2.20.0</code></td><td>Extra <code>parse</code></td><td>Parsing avanzado de PDF/Office/imágenes, OCR selectivo y <code>HybridChunker</code>.</td></tr>
    <tr><td><code>fastembed</code></td><td><code>&gt;=0.5.0</code></td><td>Extra <code>embed</code></td><td>Encoder léxico disperso <code>Qdrant/bm25</code> en CPU local.</td></tr>
    <tr><td><code>flashrank</code></td><td><code>&gt;=0.2.10</code></td><td>Extra <code>rerank</code></td><td>Reranker cross-encoder ONNX ligero para entorno Dev CPU.</td></tr>
    <tr><td><code>pytest</code>, <code>pytest-asyncio</code>, <code>fakeredis</code>, <code>aiosqlite</code>, <code>ruff</code>, <code>mypy</code></td><td>Ver <code>pyproject.toml</code></td><td>Dev</td><td>Suite de 121 pruebas offline sin servicios externos, linting y tipado estático.</td></tr>
  </tbody>
</table>

<h3 id="sec-8-2">8.2 Dependencias del Frontend (docketeer-frontend/package.json)</h3>
<table>
  <thead>
    <tr>
      <th style="width:28%">Paquete</th>
      <th style="width:16%">Versión</th>
      <th style="width:14%">Ámbito</th>
      <th style="width:42%">Función en Docketeer</th>
    </tr>
  </thead>
  <tbody>
    <tr><td><code>react</code> + <code>react-dom</code></td><td><code>^19.1.0</code></td><td>Runtime</td><td>Motor UI SPA con soporte concurrente y hooks modernos.</td></tr>
    <tr><td><code>@tanstack/react-query</code></td><td><code>^5.71.0</code></td><td>Runtime</td><td>Caché asíncrona, invalidación reactiva tras eventos SSE y mutaciones.</td></tr>
    <tr><td><code>lucide-react</code></td><td><code>^0.487.0</code></td><td>Runtime</td><td>Iconografía SVG ligera para biblioteca documental, salud y citas.</td></tr>
    <tr><td><code>typescript</code> + <code>vite</code></td><td><code>^5.8.2</code> / <code>^6.2.5</code></td><td>Build</td><td>Compilación estricta (<code>strict</code> + <code>noUncheckedIndexedAccess</code>) y bundling.</td></tr>
    <tr><td><code>tailwindcss</code> + <code>@tailwindcss/vite</code></td><td><code>^4.1.0</code></td><td>Estilos</td><td>Sistema de utilidades CSS v4 integrado en el pipeline Vite.</td></tr>
    <tr><td><code>openapi-typescript</code></td><td><code>^7.6.1</code></td><td>Contrato</td><td>Generación de <code>src/api/schema.d.ts</code> desde <code>contracts/openapi.yaml</code>.</td></tr>
    <tr><td><code>vitest</code> + <code>@testing-library/react</code> + <code>jsdom</code></td><td><code>^3.1.1</code> / <code>^16.3.0</code></td><td>Testing</td><td>Pruebas unitarias e integración de UI y streaming SSE (16 tests).</td></tr>
    <tr><td><code>eslint</code> + <code>typescript-eslint</code></td><td><code>^9.23.0</code> / <code>^8.28.0</code></td><td>Calidad</td><td>Reglas estrictas de React Hooks, React Refresh y TypeScript.</td></tr>
  </tbody>
</table>

<h3 id="sec-8-3">8.3 Infraestructura, Contenedores y Calidad Verificada</h3>
<table>
  <thead>
    <tr>
      <th style="width:24%">Capa / Herramienta</th>
      <th style="width:30%">Tecnología / Imagen</th>
      <th style="width:46%">Estado y Verificación Automatizada</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <td><strong>Contenedores Backend</strong></td>
      <td><code>python:3.12-slim</code> + <code>uv</code> (UID 1000)</td>
      <td>3 targets independientes (<code>api</code>, <code>worker-parse</code>, <code>worker-embed</code>) con <code>TORCH_INDEX_URL</code> configurable para CPU o CUDA 12.8.</td>
    </tr>
    <tr>
      <td><strong>Contenedor Frontend</strong></td>
      <td><code>nginxinc/nginx-unprivileged:1.27-alpine</code></td>
      <td>Build estático Node 22 + runtime non-root UID 101 en puerto 8080, cabeceras de seguridad y <code>/healthz</code>.</td>
    </tr>
    <tr>
      <td><strong>Orquestación y Delivery</strong></td>
      <td>Helm v3 + Kubernetes 1.29+ + KEDA 2.14+</td>
      <td>Validado con <code>helm lint</code> (0 fallos) y verificación YAML sobre 22 manifiestos (<code>default</code>), 21 (<code>aws-eks</code>) y 22 (<code>onprem-gpu</code>).</td>
    </tr>
    <tr>
      <td><strong>Batería de Calidad</strong></td>
      <td>OpenSpec + pytest + Vitest + ruff + mypy + ESLint</td>
      <td>22/22 specs OpenSpec estrictas, 121 tests backend (0 warnings), 16 tests frontend (0 warnings ESLint) y paridad OpenAPI 3.1 verificada.</td>
    </tr>
  </tbody>
</table>

<div class="alert alert-note">
  <div class="alert-title">Regeneración de este Manual Técnico</div>
  Este documento se genera de forma determinista desde <code>docketeer-store/docs/generate_technical_pdf.py</code> ejecutando <code>python3 docs/generate_technical_pdf.py</code>. El script compila <code>docs/doc-technical.html</code> a PDF A4 mediante Google Chrome headless e inyecta el árbol completo de marcadores laterales mediante <code>pypdf</code>.
</div>

</body>
</html>
"""

# =============================================================================
# Estructura Jerárquica de Marcadores (Document Outlines del Panel Lateral PDF)
# =============================================================================

OUTLINE_STRUCTURE: list[dict[str, Any]] = [
    {"title": "Portada y Resumen Ejecutivo", "page": 0},
    {"title": "Índice General", "page": 1},
    {
        "title": "1. Resumen del Proyecto y Arquitectura Global",
        "id": "sec-1",
        "children": [
            {"title": "1.1 Principios Arquitectónicos y Separación Multirepo", "id": "sec-1-1"},
            {"title": "1.2 Diagrama de Arquitectura Global", "id": "sec-1-2"},
            {"title": "1.3 Matriz de Responsabilidades por Repositorio", "id": "sec-1-3"},
        ],
    },
    {
        "title": "2. Estructura de Carpetas del Proyecto (Folder Tree)",
        "id": "sec-2",
        "children": [
            {"title": "2.1 Repositorio docketeer-store", "id": "sec-2-1"},
            {"title": "2.2 Repositorio docketeer-backend", "id": "sec-2-2"},
            {"title": "2.3 Repositorio docketeer-frontend", "id": "sec-2-3"},
        ],
    },
    {
        "title": "3. Arquitectura Hexagonal: Ports, Adapters y Servicios",
        "id": "sec-3",
        "children": [
            {"title": "3.1 Mapa Hexagonal (Driving, Core, Ports y Driven Adapters)", "id": "sec-3-1"},
            {"title": "3.2 Catálogo de Puertos y Protocolos (app/ports/)", "id": "sec-3-2"},
            {"title": "3.3 Catálogo de Adaptadores y Provider Factory (app/adapters/)", "id": "sec-3-3"},
            {"title": "3.4 Servicios de Dominio (app/services/)", "id": "sec-3-4"},
        ],
    },
    {
        "title": "4. Modelos de Dominio, Persistencia y Contrato API (OpenAPI 3.1)",
        "id": "sec-4",
        "children": [
            {"title": "4.1 Modelos Pydantic v2 y Ciclo de Vida de 7 Estados", "id": "sec-4-1"},
            {"title": "4.2 Esquema Relacional PostgreSQL 16 y Migraciones Alembic", "id": "sec-4-2"},
            {"title": "4.3 Contrato OpenAPI 3.1, Límites x-limits y Streaming SSE", "id": "sec-4-3"},
        ],
    },
    {
        "title": "5. Pipeline de Ingesta Two-Pool y Motor RAG Híbrido",
        "id": "sec-5",
        "children": [
            {"title": "5.1 Diagrama de Flujo End-to-End (Ingesta y Consulta RAG)", "id": "sec-5-1"},
            {"title": "5.2 Runtime Compartido de Workers (StreamWorker y Lock)", "id": "sec-5-2"},
            {"title": "5.3 Pool 1 (worker-parse) y Pool 2 (worker-embed)", "id": "sec-5-3"},
            {"title": "5.4 Recuperación Híbrida RRF, Reranking y Citas Verificables", "id": "sec-5-4"},
        ],
    },
    {
        "title": "6. Aplicación Frontend (docketeer-frontend)",
        "id": "sec-6",
        "children": [
            {"title": "6.1 Tipado Derivado de OpenAPI, Cliente HTTP y Streaming SSE", "id": "sec-6-1"},
            {"title": "6.2 Componentes UI, Hooks TanStack Query y Proxy Nginx Seguro", "id": "sec-6-2"},
        ],
    },
    {
        "title": "7. Infraestructura, Despliegue Multi-Tier, Hardening y K8s + KEDA",
        "id": "sec-7",
        "children": [
            {"title": "7.1 Matriz de Perfiles de Despliegue (CPU, GPU y AWS Cloud)", "id": "sec-7-1"},
            {"title": "7.2 Hardening Runtime, Rate Limiting y Observabilidad", "id": "sec-7-2"},
            {"title": "7.3 Chart Helm v3, KEDA Autoscaling y Topología Kubernetes", "id": "sec-7-3"},
        ],
    },
    {
        "title": "8. Stack Tecnológico y Matriz Completa de Dependencias",
        "id": "sec-8",
        "children": [
            {"title": "8.1 Dependencias del Backend (pyproject.toml)", "id": "sec-8-1"},
            {"title": "8.2 Dependencias del Frontend (package.json)", "id": "sec-8-2"},
            {"title": "8.3 Infraestructura, Contenedores y Calidad Verificada", "id": "sec-8-3"},
        ],
    },
]


def add_pdf_bookmarks_and_metadata(pdf_path: str) -> int:
    """Inyecta marcadores jerárquicos (Document Outlines), PageMode=/UseOutlines y metadatos."""
    import pypdf

    reader = pypdf.PdfReader(pdf_path)
    writer = pypdf.PdfWriter()
    writer.append(reader)

    def resolve_page(target_id: str) -> int:
        for key in (target_id, "/" + target_id):
            if key in reader.named_destinations:
                page_num = reader.get_destination_page_number(reader.named_destinations[key])
                if page_num is not None:
                    return int(page_num)
        raise RuntimeError(
            f"No se pudo resolver el destino PDF '#{target_id}' en named_destinations. "
            f"Destinos disponibles: {sorted(reader.named_destinations.keys())}"
        )

    injected_count = 0

    def add_items(items: list[dict[str, Any]], parent: Any = None) -> None:
        nonlocal injected_count
        for item in items:
            if "page" in item:
                page_num = int(item["page"])
            else:
                page_num = resolve_page(item["id"])
            node = writer.add_outline_item(item["title"], page_num, parent=parent)
            injected_count += 1
            if "children" in item:
                add_items(item["children"], parent=node)

    add_items(OUTLINE_STRUCTURE)

    # Abrir el panel de marcadores (Outlines) en clientes PDF compatibles
    writer.page_mode = "/UseOutlines"
    writer.add_metadata(
        {
            "/Title": "Arquitectura Técnica de Docketeer — Plataforma RAG Privada y Escalable",
            "/Author": "Docketeer Platform Team",
            "/Subject": "Documentación técnica de arquitectura multirepo, hexagonal, RAG híbrido y Kubernetes + KEDA",
            "/Creator": "docketeer-store/docs/generate_technical_pdf.py",
        }
    )

    temp_path = pdf_path + ".tmp"
    with open(temp_path, "wb") as fh:
        writer.write(fh)
    os.replace(temp_path, pdf_path)
    return injected_count


def find_chrome_binary() -> str:
    candidates = [
        "/usr/bin/google-chrome",
        "/usr/bin/google-chrome-stable",
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
    ]
    for cand in candidates:
        if os.path.exists(cand):
            return cand
        resolved = shutil.which(cand)
        if resolved:
            return resolved
    raise FileNotFoundError("No se encontró Google Chrome ni Chromium en el sistema.")


def main() -> None:
    os.makedirs(DOCS_DIR, exist_ok=True)
    with open(HTML_PATH, "w", encoding="utf-8") as fh:
        fh.write(HTML_CONTENT)
    print(f"HTML generado en: {HTML_PATH}")

    chrome_bin = find_chrome_binary()
    if os.path.exists(PDF_PATH):
        os.remove(PDF_PATH)

    cmd = [
        chrome_bin,
        "--headless",
        "--no-sandbox",
        "--disable-gpu",
        "--allow-file-access-from-files",
        "--enable-local-file-accesses",
        "--user-data-dir=/tmp/chrome-docketeer-pdf",
        "--no-pdf-header-footer",
        f"--print-to-pdf={PDF_PATH}",
        f"file://{HTML_PATH}",
    ]
    print(f"Compilando PDF A4 con {chrome_bin} -> {PDF_PATH}...")
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if res.returncode != 0 or not os.path.exists(PDF_PATH):
        print("Error compilando PDF con Chrome headless:", file=sys.stderr)
        print(res.stderr, file=sys.stderr)
        sys.exit(1)

    outline_count = add_pdf_bookmarks_and_metadata(PDF_PATH)
    size_kb = os.path.getsize(PDF_PATH) / 1024.0
    print(
        f"PDF generado con éxito: {PDF_PATH} ({size_kb:.1f} KB, "
        f"{outline_count} marcadores jerárquicos inyectados, PageMode=/UseOutlines)"
    )


if __name__ == "__main__":
    main()
