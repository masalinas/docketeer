# onprem-gpu-inference-profile Specification

## Purpose

Defines the composable on-premises NVIDIA GPU Docker Compose overlay and environment profiles enabling private RTX 5090 32GB inference with vLLM and Infinity (`bge-m3` + `bge-reranker-v2-m3`) as well as AWS cloud environment templates.

## Requirements

### Requirement: Composable NVIDIA GPU Docker Compose overlay
The backend repository SHALL provide a `docker-compose.gpu.yml` overlay that composes cleanly on top of `docker-compose.yml`, provisioning an OpenAI-compatible `vllm` LLM service and an `infinity` embedding + reranking service with NVIDIA GPU reservations, model cache volumes, healthchecks, and automatic wiring into `api` and `worker-embed`.

#### Scenario: Composing base stack with the RTX 5090 GPU overlay
- **WHEN** an operator validates or launches `docker compose -f docker-compose.yml -f docker-compose.gpu.yml`
- **THEN** the merged Compose configuration MUST validate cleanly, define `vllm` and `infinity` GPU services with healthchecks, and point `api` and `worker-embed` to `vllm` (`LLM_BASE_URL`) and `infinity` (`EMBEDDING_BASE_URL`, `RERANKER_BASE_URL`)

### Requirement: Documented On-Prem GPU and AWS Cloud environment templates
The backend repository SHALL provide `.env.gpu.example` (tuned for 300GB RAM + RTX 5090 32GB using `Qwen/Qwen2.5-14B-Instruct-AWQ`, `BAAI/bge-m3` 1024-dim, and `BAAI/bge-reranker-v2-m3`) and `.env.aws.example` (configuring AWS Bedrock, Amazon S3 with IAM/IRSA, RDS PostgreSQL, ElastiCache Valkey, and Qdrant Cloud) so operators can deploy each tier consistently.

#### Scenario: Switching deployment tiers via environment templates
- **WHEN** an operator reviews or copies `.env.gpu.example` or `.env.aws.example`
- **THEN** every provider variable (`LLM_PROVIDER`, `EMBEDDING_PROVIDER`, `RERANKER_PROVIDER`, `EMBEDDING_DIMENSION`, `S3_ENDPOINT_URL`, `AWS_REGION`) MUST align with the backend's validated Settings schema
