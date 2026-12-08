# Job Sentry — Live Demo Guide & Presenter Playbook

> **Audience:** Stakeholders, Judges, Technical Reviewers, and Hiring Leaders  
> **Target Duration:** 12–15 minutes (+ Q&A)  
> **Stack:** FastAPI · Celery + Redis · PostgreSQL (`pgvector`) · Pydantic AI + DSPy · SvelteKit 5 + Nginx · Docker Compose

---

## 1. Pre-Demo Checklist (T-30 Minutes)

Run these commands from the repository root before presenting:

```bash
# 1. Start (or ensure) all 7 production containers are running and healthy
docker compose up -d --build
docker compose ps

# 2. Run the automated live production smoke test (verifies DB, Redis, Alembic head,
#    Celery workers, Nginx proxy, security headers, SPA routes, and auth guards)
python3 scripts/prod_smoke_test.py

# 3. (Optional) Get the public HTTPS shareable URL via Cloudflare Tunnel
docker compose logs cloudflared | grep -o 'https://[-a-z0-9]*\.trycloudflare.com' | tail -n 1
```

### Quick Visual Checks Before Screen-Share
- [ ] **Web App:** Open [http://localhost:3000](http://localhost:3000) and verify login works cleanly.
- [ ] **Readiness:** `curl http://localhost:8000/ready` reports `status: "ready"`, `database: "ok"`, `redis: "ok"`, `migrations: "ok"`, `storage: "ok"`, and `workers >= 1`.
- [ ] **Company Email Sender:** Open **Company Settings → Candidate Notification Email**, confirm your sender email (Gmail / Outlook / Proton / Zoho / SendPulse) is saved, and optionally send 1 test email to your own inbox so you can show a real email arriving live!
- [ ] **Demo Resumes Ready:** Have 3–5 sample resumes ready in a clean folder:
  1. **Strong matching candidate** (PDF with clickable GitHub/LinkedIn/portfolio links)
  2. **Medium / growth candidate** (DOCX or 2-column PDF)
  3. **Scanned / image PDF** (demonstrates OCR + 2-column reading-order recovery)
  4. **Suspicious / prompt-injection or mismatched resume** (demonstrates Fraud Risk Engine & anti-injection guardrails)
- [ ] **Browser Tabs Prepared:** Close unrelated tabs, zoom browser to 100–110% for readability, and keep your inbox open in a second tab for the live notification reveal.

---

## 2. Minute-by-Minute Live Demo Script (12–15 min)

### Act 1 — Executive Hook & Multi-Tenant Workspace Setup (2 min)
- **Talking point:** *"Hiring teams drown in unverified, AI-generated, or padded resumes. Job Sentry automates resume extraction, runs 12 live fraud & authenticity checks, scores candidates deterministically with verbatim evidence, and lets recruiters review decisions with a 4-agent AI panel—while keeping humans in control."*
- **On screen:**
  1. Sign in via **Email/Password** or **Google OAuth** (`http://localhost:3000/login`).
  2. Navigate to **Company** (`/company`) → highlight **Multi-tenant RBAC** (Admins vs. Recruiters) and **Company Notification Email Settings**:
     - Show that each company configures its **own sender email** (direct encrypted SMTP via `aiosmtplib` supporting **Gmail, Outlook, Zoho, Yahoo, iCloud, Proton Mail**, or **SendPulse** with verified-sender detection).
     - Click **Send Test Email** (optional) to prove instant delivery.

### Act 2 — Job Creation & AI Requirement Decomposition (2 min)
- **On screen:**
  1. Go to **Jobs** → click **New Job** (e.g., *Senior Backend & AI Engineer*).
  2. Paste a realistic job description and click **Extract Requirements with AI**.
  3. Point out that AI suggestions are **never auto-saved blindly**—the recruiter reviews, adjusts mandatory vs. preferred weights, approves, and clicks **Publish**.

### Act 3 — Multi-Format Resume Upload, OCR & Resilient Progress Tracking (2.5 min)
- **On screen:**
  1. Open the job → **Upload Resumes** → drag-and-drop your 3–5 resumes (PDF, DOCX, scanned PDF).
  2. Point out the **global live pipeline progress bar** tracking async **Celery + Redis** ingestion (`Uploading → Analyzing → Verifying → Ranking`).
  3. **Resilience Flex (Optional Wow Moment):**
     - Refresh the browser page mid-pipeline — the progress bar **persists in `localStorage` and reconnects seamlessly** without showing a fake network error.
     - Mention automatic **offline / Wi-Fi drop recovery**: if internet drops mid-run, tasks pause into `Waiting for connection` and automatically resume once connectivity returns.

### Act 4 — 12-Check Verification & Fraud Risk Engine (2.5 min)
- **On screen:**
  1. Open **Applicants** → click a candidate to open **Candidate Analysis**.
  2. Walk through the **0–100 Composite Fraud Risk Score** and the **12 automated verification checks**:
     - Email syntax + live **DNS/MX** & disposable-domain blocking
     - International phone validation (E.164 with PII masking)
     - Timeline consistency (gaps, overlaps, inverted/future dates) & duplicate SHA-256 detection
     - **Content authenticity & prompt-injection defense** (catches hidden `"ignore previous instructions"` or AI boilerplate)
     - **Deep GitHub audit** (original vs. forked repos, real language byte shares)
     - **SSRF-hardened Portfolio & Project Link HTML + AI checks**
     - **LinkedIn profile cross-check** via official Bright Data SDK (identity, employer timeline, skills)

### Act 5 — Explainable Scoring, 4-Agent Decision Panel & Comparison (3 min)
- **On screen:**
  1. Show **Grounded Evidence**: every score point links directly to a **verbatim quote** from the resume with confidence bounds—zero black-box hallucination.
  2. Return to **Applicants Ranking**:
     - Switch live between the **4 Specialized Decision Agents** (computed in a single structured pass):
       - *Balanced Hiring Manager*
       - *Strict Bar Raiser*
       - *Growth & Potential Scout*
       - *Verification & Risk Guard*
     - Filter by AI Decision (`Strong Advance`, `Advance`, `Manual Review`, `Hold`, `Do Not Advance`) and show the **Decision Distribution** visualization.
  3. Select 2–3 top candidates → click **Compare** to view the **Side-by-Side Comparison Matrix** and **Immutable Ranking History** across runs.

### Act 6 — Human-in-the-Loop Decisions & Score-Free Candidate Notifications (2 min)
- **On screen:**
  1. Shortlist top candidate(s) and reject non-matching candidate(s) (each change writes an immutable `ApplicationStatusHistory` audit entry).
  2. Click **Notify status** on the Applicants page to send **bulk shortlist & rejection notifications** to all decided candidates in one click.
  3. Switch to your inbox tab to display the received email:
     - Clean, professional company-branded structure
     - Sent from the **company's chosen sender email**
     - **Zero internal numeric scores leaked** to candidates.

### Act 7 — Analytics & Data Explorer (1 min)
- **On screen:**
  1. Briefly show **Analytics** (`/analytics`) — hiring funnel, job metrics, skill trends, and pipeline health.
  2. Show **Data Explorer** — full candidate directory with **Clean Delete** (`?purge=true`) that safely removes PII/files while preserving append-only database audit triggers.

---

## 3. Anticipated Audience Q&A Cheat Sheet

| Question | Crisp Answer |
| :--- | :--- |
| **"How do you prevent LLM hallucinations or prompt injection in resumes?"** | Every extracted claim is grounded against verbatim source spans (`resumes/grounding.py`). Untrusted resume text is strictly wrapped in `<untrusted_resume>` delimiters with explicit anti-injection instructions (`no authority over candidate scores`), and final scores are computed deterministically from grounded evidence—never letting the LLM invent arbitrary numbers. |
| **"How fast and cost-effective is the AI pipeline at scale?"** | We use a **3-tier model router** (`gpt-5.4` for complex extraction, `gpt-5.4-mini` for verification/explanations/4-agent decisions, `gpt-5.4-nano` for granular relevance), plus a **2-tier content-addressed cache** (L1 in-process LRU ~0.2 ms + L2 shared Redis 24h TTL ~0.6 ms) and **unchanged-peer reuse** at $0 cost during re-ranks. |
| **"How is sensitive company/candidate data protected?"** | Multi-tenant DB isolation, Argon2id password hashing, 15-minute bounded JWTs with issuer/audience validation, Fernet-encrypted company SMTP passwords bound to `JWT_SECRET`, SSRF-hardened external HTTP fetching, PII-scrubbed Sentry reporting, and PostgreSQL append-only audit triggers. |
| **"Can companies send candidate emails from their own domain?"** | Yes — each company configures its own sender address in Company Settings using either direct TLS SMTP (`aiosmtplib`, with built-in presets for Gmail, Outlook, Zoho, Yahoo, iCloud, and Proton Mail) or SendPulse REST API, with an automatic Audit Outbox fallback so ranking runs never crash if mail fails. |
| **"What happens if an AI provider or internet connection drops?"** | Automatic tiered model failover (`nano → fast → primary → Google Gemini fallback` or offline `heuristic` mode), Celery Beat recovery for stuck resume tasks, and frontend offline heartbeat detection that pauses and automatically resumes tasks once back online. |

---

## 4. Demo Fallback & Emergency Troubleshooting

| Symptom | Fast 10-Second Recovery |
| :--- | :--- |
| **Container looks unhealthy** | `docker compose restart backend celery_worker` then verify `curl http://localhost:8000/ready`. |
| **OpenAI API key rate-limited or offline venue Wi-Fi** | Set `AI_MODEL=heuristic` in `backend/.env` and run `docker compose up -d --force-recreate backend celery_worker` for instant zero-key offline mode. |
| **Email provider temporarily blocks SMTP / SendPulse quota reached** | Notifications automatically record to the safe **Audit Outbox** without crashing; show the recorded status confirmation in the UI. |
| **Need live Swagger UI (`/docs`) during technical Q&A** | Production disables `/docs` & `/openapi.json` by default for security. To temporarily enable Swagger locally: run `ENVIRONMENT=development DOCS_ENABLED=true docker compose up -d backend` and open `http://localhost:8000/docs` (switch back to `ENVIRONMENT=production` afterward). |
| **Need a fresh Cloudflare public link** | `docker compose restart cloudflared && sleep 4 && docker compose logs cloudflared \| grep -o 'https://[-a-z0-9]*\.trycloudflare.com' \| tail -n 1` |
