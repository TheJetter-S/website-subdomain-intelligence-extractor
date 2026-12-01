# WebIntel — Website & Subdomain Intelligence Extractor

Full-stack automated subdomain discovery, full-site crawling, complete textual content extraction, and un-truncated PDF/DOCX/JSON/CSV report generation platform.

## Architecture

- **Backend (`backend/`)**: Python FastAPI, SQLAlchemy (SQLite WAL by default, PostgreSQL supported via `DATABASE_URL`), BeautifulSoup4 + lxml, Scrapy, Playwright (Chromium JS rendering), httpx, dnspython, ReportLab (PDF), python-docx (Word), Pandas (CSV).
- **Frontend (`frontend/`)**: React 18, TypeScript, Tailwind CSS, Vite, Recharts, Lucide Icons.

## Setup

### 1. Environment Variables
Copy `.env.example` to `.env` and optionally configure passive DNS API keys:
- `SECURITYTRAILS_API_KEY`
- `VIRUSTOTAL_API_KEY`
- `DATABASE_URL` (defaults to `sqlite:///./data/intelligence.db`)

### 2. Backend
```powershell
cd backend
.\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### 3. Frontend
```powershell
cd frontend
npm run dev
```

Open `http://localhost:5173` in your browser.
