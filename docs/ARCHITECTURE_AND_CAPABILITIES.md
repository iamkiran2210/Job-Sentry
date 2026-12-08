# Job Sentry — System Architecture & Capabilities Overview

**Job Sentry** is a multi-tenant, multi-agent AI recruitment intelligence and fraud-risk analysis platform designed to turn high-volume, unstructured candidate applications into verifiable, explainable, human-in-the-loop hiring decisions.

---

## 1. High-Level Architecture

```mermaid
flowchart LR
    subgraph Client["Web Application (SvelteKit 5 + Tailwind v4)"]
        UI["Recruiter Portal\nJobs · Upload · Ranking · Analysis · Compare · Analytics · Company Email"]
    end

    subgraph Edge["Reverse Proxy (Nginx)"]
        NGX["Static Assets + Gzip\n/api/* Proxy (300s timeout)\nSecurity & COOP Headers"]
    end

    subgraph Core["Backend & Async Workers (FastAPI + Celery)"]
        API["FastAPI REST API (56 Routes)\nJWT + Google OAuth · RBAC · Multi-Tenant"]
        WRK["Celery Workers (x4) + Beat\nPDF/DOCX/OCR · Stuck-Task Recovery"]
    end

    subgraph AI["Multi-Agent Intelligence Engine (Pydantic AI + DSPy)"]
        RTR["3-Tier Router + L1 LRU / L2 Redis Cache"]
        EXT["Grounded Extraction Agent\nVerbatim Quote Spans"]
        VER["12-Check Fraud & Verification Engine\n0–100 Composite Fraud Risk"]
        SCR["Deterministic Weighted Scorer\n+ Plain-English Summary"]
        DEC["4-Agent Decision Panel\nBalanced · Bar Raiser · Growth · Risk Guard"]
    end

    subgraph External["External Integrations"]
        LLM["OpenAI GPT-5.4 Family\n+ Google Gemini Fallback"]
        EXTV["Bright Data (LinkedIn)\nGitHub API · DNS/MX · Safe HTML"]
        MAIL["Per-Company Direct SMTP (aiosmtplib)\nGmail · Outlook · Proton · Zoho\n+ SendPulse / Audit Outbox"]
    end

    subgraph Data["Persistence Layer"]
        PG[("PostgreSQL 16 + pgvector\nImmutable Audit & Ranking History")]
        RD[("Redis 7\nCelery Broker + L2 AI Cache")]
        FS[("Resume Storage\nLocal Volume / S3")]
    end

    UI <--> NGX <--> API
    API <--> PG
    API <--> RD
    API --> WRK
    WRK <--> FS
    WRK --> RTR
    API --> RTR
    RTR <--> RD
    RTR <--> LLM
    RTR --> EXT --> VER --> SCR --> DEC
    VER <--> EXTV
    API --> MAIL
    DEC --> PG
```

---

## 2. Core Platform Capabilities

### 1. Grounded Multi-Format Resume Parsing
- **PDF (PyMuPDF):** Preserves 2-column reading order and extracts embedded clickable hyperlinks (LinkedIn, GitHub, portfolios).
- **DOCX (`python-docx`):** Extracts paragraphs, tables, and embedded link targets.
- **Scanned PDFs / Images (Pillow + Tesseract OCR + Vision assist):** Handles image-based resumes with horizontal-gap column splitting.
- **Verbatim Grounding:** Every extracted skill, employer, date, degree, and project is anchored to exact source text quotes.

### 2. 12-Check Verification & Fraud Risk Engine (0–100 Risk Score)
| Category | Automated Checks |
| :--- | :--- |
| **Contact & Identity** | Email syntax & role check · Live DNS `MX`/`A` & disposable-domain blocking · E.164 phone validation (PII masked) |
| **Resume Integrity** | Completeness audit · Timeline consistency (gaps, overlaps, inverted/future dates) · Duplicate SHA-256 / contact signal check |
| **Anti-Fraud & Security** | Content authenticity (prompt-injection, AI placeholders, boilerplate stuffing) · SSRF-hardened external HTTP fetcher |
| **External Cross-Checks** | Deep GitHub profile & repo language audit · Portfolio HTML + AI audit · Project links HTML + AI audit · LinkedIn profile verification (Bright Data SDK) |

### 3. Explainable Scoring & 4-Agent Decision Panel
- **Deterministic Weighted Engine:** Evaluates mandatory pass/fail gates and weighted categories (Skills, Experience, Projects, Education, Certifications) with confidence bounds and persisted `ScoreEvidenceRecord` links.
- **4 Specialized Decision Agents** (evaluated in a single structured pass per candidate):
  1. **Balanced Hiring Manager (`balanced`)** — Balanced weighting of fit, mandatory pass, and verification.
  2. **Strict Bar Raiser (`bar_raiser`)** — High score bar, zero mandatory gaps, strong external proof.
  3. **Growth & Potential Scout (`growth_potential`)** — Elevates strong builders, projects, and trajectory.
  4. **Verification & Risk Guard (`risk_guardian`)** — Prioritizes authenticity and clean verification signals.

### 4. Resilient UX & Company-Branded Candidate Notifications
- **Zero-Disruption Progress Bar:** Persists pipeline progress across page refreshes (`localStorage`) and automatically pauses/resumes tasks during Wi-Fi or server connectivity drops (`waiting_connection` + automatic health heartbeat reconnect).
- **Per-Company Sender Email (`aiosmtplib` + SendPulse):** Each company chooses its own notification sender address (presets for **Gmail, Outlook, Office 365, Zoho, Yahoo, iCloud, Proton Mail**, or custom SMTP/SendPulse) with Fernet-encrypted credentials.
- **Score-Free Professional Bulk Emails:** One-click bulk notification (`POST /api/v1/jobs/{job_id}/notify`) sends structured, empathetic shortlist and rejection emails to all decided candidates without ever exposing internal numeric scores.

---

## 3. AI Model Routing & Cost Optimization

| Task | Engine | Tier | Default Model | Caching |
| :--- | :--- | :--- | :--- | :--- |
| Resume Profile Extraction | Pydantic AI | `primary` | `openai:gpt-5.4` | L1 LRU + L2 Redis (24h) |
| JD Requirement Extraction | Pydantic AI | `fast` | `openai:gpt-5.4-mini` | L1 LRU + L2 Redis (24h) |
| 4-Agent Decision Panel | DSPy | `fast` | `openai:gpt-5.4-mini` | L1/L2 + Unchanged Peer Reuse |
| LinkedIn / GitHub / Portfolio AI Audits | DSPy | `fast` | `openai:gpt-5.4-mini` | L1/L2 + Concurrent `asyncio.gather` |
| Plain-English Score Explanation | DSPy | `fast` | `openai:gpt-5.4-mini` | L1 LRU + L2 Redis (24h) |
| Claim Relevance & Project Link Checks | DSPy | `nano` | `openai:gpt-5.4-nano` | L1/L2 + In-Flight Deduplication |

---

## 4. Quality & Verification Baseline

- **Backend Automated Tests:** Full `pytest` suite covering auth, RBAC, companies, jobs, AI extraction quality, 12-check verification matrix, Alembic schema drift & upgrade/downgrade roundtrip, security hardening, and end-to-end production readiness.
- **Frontend Automated Tests:** Zero-error TypeScript/Svelte 5 static checks (`svelte-check`), Vitest suite covering full recruiter workflow, profile rendering, export, mobile sidebar, pipeline refresh persistence, and offline/connectivity resilience.
- **Live Stack Verification:** Automated production smoke test ([prod_smoke_test.py](file:///home/kiran/Development/job-sentry-agy/scripts/prod_smoke_test.py)) validating all 7 Docker services end-to-end.
