# WebIntel — Website & Subdomain Intelligence Extractor

Full-stack automated subdomain discovery, full-site crawling, tag-level HTML DOM extraction, global search, and PDF/DOCX/JSON/CSV/HTML report generation platform.

## Architecture

- **Backend (`backend/`)**: Python FastAPI, SQLAlchemy (SQLite WAL with safe schema migrations by default; PostgreSQL supported via `DATABASE_URL`), BeautifulSoup4 + `lxml`, Scrapy, Playwright (Chromium rendering for React/Next/SPAs, lazy scroll, accordions/tabs, hidden DOM classification, and iframes), `httpx`, `dnspython`, ReportLab (PDF), `python-docx` (Word), Pandas (CSV).
- **Frontend (`frontend/`)**: React 18, TypeScript, Tailwind CSS, Vite, Recharts, Lucide Icons.
- **Vercel Multi-Service Config (`vercel.json`)**: Configures `backend` (`root: "backend"`, `framework: "fastapi"`) on `/api/(.*)` and `frontend` (`root: "frontend"`, `framework: "vite"`) on `/(.*)`.

## Key Features

- **Subdomain Discovery & Validation**: `crt.sh` Certificate Transparency, DNS enumeration (`MX`/`NS`/`TXT`/`SRV` + wildcard-filtered brute-force), passive search discovery, optional SecurityTrails & VirusTotal APIs, optional `amass` & `subfinder`, plus DNS + HTTP/HTTPS redirect chain verification.
- **Comprehensive Tag-Level HTML Extraction**: Extracts all HTML elements (`html`, `head`, `title`, `meta`, `body`, `header`, `nav`, `main`, `section`, `article`, `aside`, `footer`, `div`, `span`, `p`, `h1`–`h6`, `a`, `button`, `label`, `input`, `textarea`, `select`, `option`, `li`, `ul`, `ol`, `table`, `tr`, `th`, `td`, `blockquote`, `pre`, `code`, `strong`, `b`, `em`, `i`, `small`, `mark`, `figure`, `figcaption`, `img`, `iframe`, and any additional tags) preserving original text, raw HTML, attributes, IDs, CSS classes, parent hierarchy, children info, XPath, DOM depth, document order, and visibility classification (`visible`, `hidden`, `metadata`, `structured_data`, `iframe`) without merging repeated elements.
- **HTML Intelligence, Element Explorer & Global Search**: Real tag distribution charts, interactive DOM element inspector, and scan-wide search across text, HTML tags, CSS classes, element IDs, subdomains, and URLs.
- **Multi-Format Exports**: Un-truncated PDF, DOCX, JSON, element-level CSV, and original HTML snapshot(s) with subdomain, page, and HTML tag filters.
- **Security & Responsible Crawling**: SSRF protection blocking private/loopback/metadata IPs (configurable via `ALLOW_PRIVATE_NETWORK_SCANS`), DNS rebinding & redirect destination validation, optional `WEBINTEL_ADMIN_TOKEN` auth on scan management routes, API rate limiting (`API_RATE_LIMIT_RPM`), request/page size limits, and `robots.txt` compliance.

## Setup

### 1. Environment Variables
Copy `.env.example` to `.env` and configure optional settings:
- `DATABASE_URL` (defaults to SQLite; set PostgreSQL URL for Vercel/production persistence)
- `SECURITYTRAILS_API_KEY`, `VIRUSTOTAL_API_KEY`
- `ALLOW_PRIVATE_NETWORK_SCANS` (`false` by default; set `true` only when intentionally testing authorized local servers)
- `WEBINTEL_ADMIN_TOKEN` (optional Bearer / `X-API-Key` token protecting scan management endpoints)
- `API_RATE_LIMIT_RPM`, `MAX_REQUEST_BODY_BYTES`, `MAX_PAGE_BYTES`

### 2. Local Backend
```powershell
cd backend
.\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### 3. Local Frontend
```powershell
cd frontend
npm run dev
```

Open `http://localhost:5173`.

### 4. Testing
```powershell
backend\.venv\Scripts\python -m pytest backend\tests -v
npm --prefix frontend run build
```

### 5. Vercel Deployment
The repository includes [vercel.json](vercel.json) for Vercel Services (`backend` + `frontend`). Set `DATABASE_URL` (e.g. Neon/Supabase/Vercel Postgres) in Vercel Project Environment Variables for persistent storage across serverless invocations.
