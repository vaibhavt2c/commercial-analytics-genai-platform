# CAGIP · Commercial Intelligence

A local, educational commercial-spend and accounts-payable analytics demo. It uses synthetic data only and is not affiliated with any commercial payments provider. No paid services, cloud account, API key, or external LLM is required.

## Run locally (Windows PowerShell)

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
streamlit run app.py
```

In another terminal, start the JSON API:

```powershell
.\.venv\Scripts\Activate.ps1
uvicorn cagip.api:app --reload
```

Open the Streamlit UI at <http://localhost:8501>, API docs at <http://localhost:8000/docs>, or health check at <http://localhost:8000/health>. The first run seeds a reproducible dataset into `data/cagip.db` (90 suppliers, 14,000 transactions and 2,400 invoices). To restore the synthetic data, choose **Administration → Restore synthetic demo dataset**. That does not clear local audit or review history.

Python 3.12+ is the intended baseline. Any currently supported Python version compatible with the pinned dependency ranges should work.

## Configuration and persistence

Copy `.env.example` to `.env` to override settings. SQLite at `data/cagip.db` is the default and requires no setup. Back up this file before using uploads: a valid upload **replaces the selected local dataset table**. PostgreSQL is optional; install `requirements-postgres.txt`, set `CAGIP_DATABASE_URL` to a SQLAlchemy `postgresql+psycopg://...` URL, and ensure the database exists. The schema is created on application startup.

The demo role selector and `X-Demo-Role` API header demonstrate feature authorization only; they are not authentication, user management, password security, or production access control. The default role is Analyst. Admin/Analyst may upload; Admin-only audit access is enforced in API routes. Do not expose this unauthenticated demo to an untrusted network.

## What works

- **Executive Overview:** transaction spend, supplier/invoice counts, outstanding AP, review flags, spend trend and category mix.
- **Spend Intelligence:** date, department, supplier and category filters with transaction totals and breakdowns.
- **Supplier Analytics:** ranked suppliers, portfolio share/concentration and invoice context.
- **Accounts Payable:** invoice status, outstanding/overdue queue, paid-on-time rate, payment indicators and same-supplier duplicate candidates.
- **Risk & Anomaly Detection:** explainable high-value rule (`amount >= $20,000` and at least 8× the category median), review statuses, analyst notes, and review history.
- **Forecasting:** seasonal-naive monthly baseline, time-ordered rolling comparison where prior seasonal observations exist, MAE/RMSE and an indicative variability band. This is a benchmark, not a validated production forecast.
- **AI Copilot:** supported question patterns answered by fixed, bounded local Pandas aggregations. The visible SQL recipe is illustrative; arbitrary SQL is never executed. There is no LLM, document retrieval, or policy RAG.
- **Data Quality:** CSV/XLSX ingestion for suppliers, transactions and invoices; extension, size, schema, amount/date, and key uniqueness validation; ingestion log and quality status.
- **Reports:** generated JSON snapshots with report history, reporting label, timestamp and synthetic-data disclaimer. The label is metadata; report calculations cover all loaded rows.
- **Administration:** local dataset counts, audit events and demo data reset.

All risk flags are decision-support only. They are not findings of misconduct, payment approvals, or instructions to take action. Validate records and context with an authorized human.

## Upload format

Download a CSV template from **Data Quality → Upload a dataset**. Required column names match the templates. Files are limited to 5 MB and 100,000 rows. Uploaded transaction/invoice amounts must be positive, dates valid, and IDs unique in their dataset. A failed validation does not replace the current data. Excel upload accepts `.xlsx`; CSV upload accepts `.csv`.

## API surface

Routes are under `/api/v1` and documented in OpenAPI:

- Data: `POST /data/upload`, `GET /data/status`, `GET /data/quality`
- Spend: `GET /spend/summary`, `/spend/trends`, `/spend/by-supplier`, `/spend/by-department`
- Suppliers: `GET /suppliers`, `/suppliers/{supplier_id}`, `/suppliers/performance`
- AP: `GET /ap/summary`, `/ap/overdue`, `/ap/duplicates`, `/ap/payment-performance`
- Analytics: `POST /ml/anomaly-detection`, `POST /ml/forecast`, `GET /ml/results`, plus `PATCH /ml/results/{transaction_id}/review`
- Copilot: `POST /ai/chat`, `/ai/query`; `GET /ai/documents` reports RAG disabled
- Reports: `POST /reports/generate`, `GET /reports`, `GET /reports/{report_id}`
- Admin: `GET /admin/audit`, `/admin/overview`

Send `X-Demo-Role: Admin`, `Analyst`, or `Manager` to exercise API role gates. The default when omitted is Analyst. `POST /ai/documents/upload` explicitly returns HTTP 501 because document/RAG ingestion is not implemented.

## Tests and checks

```powershell
python -m pytest -q
```

The API and Streamlit UI are separate processes. The browser UI uses local service functions; API routes are independently available for integrations.

## Explicit MVP limits

This version does not provide production authentication, tenant isolation, true-user authorization, real source connectors, payment execution, native Power BI, background job queues, trained ML anomaly models, LLM/agent orchestration, embeddings/vector search, PDF reports, scheduled reports, or document upload/RAG. Monetary values are stored as decimal NUMERIC columns. PostgreSQL is supported by SQLAlchemy configuration but was not exercised in the local test suite. Synthetic data is deterministic by seed, but its rolling date window moves with the system date; it includes a seasonal travel-spend pulse, six high-value transactions, eight duplicate invoice pairs, and 120 deliberately late settled invoices for demonstration review.
