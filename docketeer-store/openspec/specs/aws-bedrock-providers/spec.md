# aws-bedrock-providers Specification

## Purpose

Defines Hexagonal AWS Bedrock adapters for LLM chat generation, dense vector embeddings, and cross-encoder reranking alongside configuration-driven provider selection across local, on-premises GPU, and AWS cloud tiers.

## Requirements

### Requirement: AWS Bedrock LLM provider via Converse API
The system SHALL provide a Bedrock LLM adapter implementing `LLMProvider` using the AWS Bedrock Converse API (`converse` for synchronous responses and `converse_stream` for streaming tokens) across supported Bedrock chat models, mapping throttling to `RATE_LIMITED` and upstream outages to `MODEL_UNAVAILABLE`.

#### Scenario: Synchronous and streaming generation via Bedrock Converse
- **WHEN** `LLM_PROVIDER=bedrock` is configured and a query calls `generate` or `stream` with system instructions and conversation messages
- **THEN** the adapter MUST separate system messages into Bedrock's `system` field, return or stream text deltas with token usage and finish reason, and authenticate using the standard AWS credential chain without requiring static keys

#### Scenario: Mapping Bedrock throttling and service failures
- **WHEN** AWS Bedrock returns a `ThrottlingException` or a 5xx service error
- **THEN** the adapter MUST raise `RATE_LIMITED` (`429`) for throttling and `MODEL_UNAVAILABLE` (`503`) for upstream service failures

### Requirement: AWS Bedrock dense embedding provider with dimension validation
The system SHALL provide a Bedrock embedding adapter implementing `EmbeddingProvider` supporting Amazon Titan Embed Text v2 and Cohere Embed models with bounded concurrency, strict vector count and dimension validation, and transient vs. permanent error classification.

#### Scenario: Generating dense embeddings via Titan Embed v2 or Cohere on Bedrock
- **WHEN** `EMBEDDING_PROVIDER=bedrock` is configured and a batch of chunk texts or a query is submitted
- **THEN** the adapter MUST invoke the configured Bedrock embedding model with bounded concurrency and return dense float vectors matching the configured `EMBEDDING_DIMENSION`

#### Scenario: Detecting dimension mismatch or throttling on Bedrock embeddings
- **WHEN** Bedrock returns vectors whose length differs from `EMBEDDING_DIMENSION` or responds with `ThrottlingException`
- **THEN** a dimension mismatch MUST raise permanent `EMBEDDING_FAILED` while throttling or transient outages MUST raise a transient retryable error

### Requirement: AWS Bedrock reranker provider
The system SHALL provide a Bedrock reranker adapter implementing `RerankerProvider` via the Bedrock Agent Runtime `rerank` API, scoring retrieved chunks against the query and returning up to `top_k` descending by relevance score.

#### Scenario: Reranking candidates through AWS Bedrock
- **WHEN** `RERANKER_PROVIDER=bedrock` is configured and candidate chunks are passed to `rerank`
- **THEN** the adapter MUST call Bedrock `rerank` with the configured model ARN and return at most `top_k` candidates ordered by descending Bedrock relevance score

### Requirement: Configuration-driven provider factory across API and workers
Both the FastAPI gateway and `worker-embed` SHALL instantiate `EmbeddingProvider`, `LLMProvider`, and `RerankerProvider` through a single configuration-driven factory so switching between Ollama, On-Prem vLLM/Infinity, and AWS Bedrock requires only environment variable changes.

#### Scenario: Selecting providers purely via environment configuration
- **WHEN** `EMBEDDING_PROVIDER`, `LLM_PROVIDER`, and `RERANKER_PROVIDER` are switched from local OpenAI-compatible values to `bedrock`
- **THEN** both the API and `worker-embed` MUST instantiate the corresponding Bedrock adapters without modifying application code
