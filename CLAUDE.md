# Day 2 of the Agentic AI Sprint — streaming-privacy-stack

Continuation of the 16-day sprint. Day 1 (../rag-2026-baseline) shipped —
production RAG with hybrid retrieval + reranking. Day 2 builds the streaming +
privacy stack that becomes the analyst-facing frontend of the capstone.

See ../rag-2026-baseline/CLAUDE.md for full operating principles. Same rules apply:
production-grade, eval-driven, local fallbacks, from-scratch first.

## My role (human)
Architect / decision-maker. I write specs, review every file, own the
round-trip-pattern diagram, the screen recording, and the README interpretation.

## Your role (Claude Code)
Implementation. You write apps/api and apps/web against LAB.md. I review before committing.

## Day 2 goal
Minimal full-stack chat: Next.js 15 -> FastAPI -> Anthropic streaming, with
Presidio round-trip PII redaction. Token-by-token streaming in the browser.
PII never reaches the LLM. This becomes the analyst-facing UI for the capstone.

## Operating principles
- Production-grade, no notebooks. Real monorepo structure.
- ANTHROPIC_API_KEY is the only required key.
- BFF pattern: browser never holds the API key.
- Presidio is round-trip (redact before LLM, restore on trusted server side), not one-way.
- Build apps/api first (curl-testable in isolation), then apps/web.
- Keep it minimal. Day 9 refactors typing, Day 12 hardens security, Day 16 deploys. Not now.

## What I'm bringing forward from Day 1
- ANTHROPIC_API_KEY in .env
- Local-model-fallback discipline
- CLAUDE.md + LAB.md workflow

## Don't
- Don't over-style the UI — that's Day 15's job. Functional and clean only.
- Don't add auth beyond a stub — Day 13 does real auth.
- Don't persist the PII mapping — it's session-scoped, gone after the request.
