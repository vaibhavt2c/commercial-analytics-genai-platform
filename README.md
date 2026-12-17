# CAGIP · Commercial Intelligence

**Commercial Analytics & GenAI Platform (CAGIP)** is a local-first, educational demo for commercial-spend and accounts-payable analytics. It uses synthetic data only and is not affiliated with any commercial payments provider.

> **Live Streamlit app:** [Commercial Intelligence App](https://vaibhavt2c-commercial-analytics-genai-platform.streamlit.app)

## Project story (STAR)

### Situation

Commercial finance teams need to bring spend, supplier, invoice, and payment information together to spot trends and prioritize review. This project provides a safe, reproducible environment to explore those workflows without using real company or payment data.

### Task

Build an end-to-end analytics demo that lets users explore commercial spend and accounts payable, review explainable risk indicators, inspect a basic forecast, and access the same core capabilities through a JSON API.

### Action

- Built a responsive Streamlit landing page and analytics workspace.
- Implemented a FastAPI service with data, spend, supplier, AP, analytics, copilot, reporting, and administration routes.
- Added SQLAlchemy persistence with SQLite by default and optional PostgreSQL configuration.
- Built a local “Brain Engine” that suggests dataset types and maps source headers using common aliases and value types, with a reviewable preview before UI imports.
- Added read-only discovery and bounded imports from SQLAlchemy-compatible database tables and views.
- Generated synthetic supplier, transaction, and invoice records for repeatable demos.
- Added CSV/XLSX upload validation, review history, report snapshots, and bounded, pattern-based copilot responses.
- Added automated tests for the core analytics, API, copilot, and UI navigation.

### Result

The project runs locally without a paid service, cloud account, API key, or external LLM. On first run it seeds a demo dataset of 90 suppliers, 14,000 transactions, and 2,400 invoices. Users can explore the workflows in the UI or integrate through the API. These are demo capabilities, not measured production or business outcomes.

## Features

- **Executive Overview:** spend, supplier and invoice counts, outstanding AP, review flags, trends, and category mix.
- **Spend Intelligence:** filter by date, department, supplier, and category; view totals and breakdowns.
- **Supplier Analytics:** rankings, portfolio share/concentration, and invoice context.
- **Accounts Payable:** invoice status, overdue queue, paid-on-time rate, payment indicators, and duplicate candidates.
- **Risk & Anomaly Detection:** explainable high-value rule (`amount >= $20,000` and at least 8× the category median), analyst notes, and review history. Flags are decision-support only.
- **Forecasting:** seasonal-naive monthly baseline, time-ordered rolling comparison where prior seasonal observations exist, MAE/RMSE, and an indicative variability band. This is not a validated production forecast.
- **AI Copilot:** supported question patterns answered by bounded local Pandas aggregations. There is no LLM, document retrieval, or policy RAG; arbitrary SQL is never executed.
- **Data Quality:** CSV/XLSX ingestion with suggested header mappings; read-only SQL database table/view discovery; preview, validation, and explicit import confirmation.
- **Reports & Administration:** JSON report snapshots, local dataset counts, audit events, and synthetic-data reset.

## Run locally

Requirements: Python 3.12+.

In Windows PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
streamlit run app.py
```

Open the Streamlit UI at <http://localhost:8501>. To start the API as well, open a second terminal, activate the same virtual environment, then run:

```powershell
uvicorn cagip.api:app --reload
```

API documentation is available at <http://localhost:8000/docs>; the health check is at <http://localhost:8000/health>. The Streamlit UI uses local service functions; the API is a separate process for integrations.

To restore the synthetic demo dataset, choose **Administration → Restore synthetic demo dataset**. This does not clear local audit or review history.

## Streamlit deployment

**Deployment URL placeholder:** `https://<your-app-name>.streamlit.app`

To publish with Streamlit Community Cloud:

1. Push this project to GitHub.
2. In Streamlit Community Cloud, create an app from the repository and select the `main` branch.
3. Set the app file path to `app.py` and deploy.
4. Replace the placeholder URL at the top of this README with the URL Streamlit provides.

The app is configured for SQLite and synthetic demo data by default. Hosted local filesystems may be ephemeral; do not rely on local SQLite for durable production storage. Do not upload real or sensitive business data to this unauthenticated demo.

## Configuration and data

Copy `.env.example` to `.env` to override settings. SQLite at `data/cagip.db` is the default and requires no setup. Back up this file before using uploads: a valid upload **replaces the selected local dataset table**.

PostgreSQL is optional. Install `requirements-postgres.txt`, set `CAGIP_DATABASE_URL` to a SQLAlchemy `postgresql+psycopg://...` URL, and ensure the database exists. The schema is created on application startup.

The demo role selector and `X-Demo-Role` API header demonstrate feature authorization only; they are not authentication or production access control. The default role is Analyst. Admin/Analyst may upload; Admin-only audit access is enforced in API routes. Do not expose this unauthenticated demo to an untrusted network.

### Import files or connect a source database

In **Data Quality → Upload a dataset**, select a CSV or `.xlsx` file. The Brain Engine suggests a dataset and maps common headers (for example, `Vendor ID` to `supplier_id` and `Spend Amount` to `amount`). Review or change the mappings, check the normalized preview, then select **Confirm and import**. It uses header aliases and data-type/sample hints; it does not call an external AI service. Imports replace the selected local dataset.

To connect a database, set `CAGIP_SOURCE_DATABASE_URL` in the local `.env` file or Streamlit Community Cloud secrets, then open **Data Quality → Connect a database** and select **Connect & inspect tables**. Choose a table or view, read its preview, review the detected dataset and mappings, and confirm the import. The source connector issues read-only metadata and `SELECT` operations, reads at most 100,000 rows, 25 MB estimated data, and 200 columns, and never displays the connection URL. Use a database account with read-only permissions. Imported rows are written to the application database selected by `CAGIP_DATABASE_URL`.

Examples of source URLs:

```dotenv
# SQLite file (must already exist)
CAGIP_SOURCE_DATABASE_URL=sqlite:///./data/source.db

# PostgreSQL; install requirements-postgres.txt
CAGIP_SOURCE_DATABASE_URL=postgresql+psycopg://user:password@localhost:5432/source_db

# MySQL; install requirements-source-databases.txt
CAGIP_SOURCE_DATABASE_URL=mysql+pymysql://user:password@localhost:3306/source_db

# SQL Server; install requirements-source-databases.txt and ODBC Driver 18
CAGIP_SOURCE_DATABASE_URL=mssql+pyodbc://user:password@server/source_db?driver=ODBC+Driver+18+for+SQL+Server
```

For Streamlit Community Cloud, add `CAGIP_SOURCE_DATABASE_URL` under the app’s **Settings → Secrets**. Other SQLAlchemy dialects work when their compatible driver is installed. URL-encode special characters in usernames and passwords. The API upload endpoint also applies automatic header mapping; the API request itself is the explicit import action.

Download a CSV template from **Data Quality → Upload a dataset**. Files are limited to 5 MB and 100,000 rows. Uploaded transaction/invoice amounts must be positive, dates valid, and IDs unique in their dataset. A failed validation does not replace the current data. Excel upload accepts `.xlsx`; CSV upload accepts `.csv`.

## API surface

Routes are under `/api/v1` and documented in OpenAPI:

| Area | Routes |
| --- | --- |
| Data | `POST /data/upload`, `GET /data/status`, `GET /data/quality` |
| Spend | `GET /spend/summary`, `/spend/trends`, `/spend/by-supplier`, `/spend/by-department` |
| Suppliers | `GET /suppliers`, `/suppliers/{supplier_id}`, `/suppliers/performance` |
| AP | `GET /ap/summary`, `/ap/overdue`, `/ap/duplicates`, `/ap/payment-performance` |
| Analytics | `POST /ml/anomaly-detection`, `POST /ml/forecast`, `GET /ml/results`, `PATCH /ml/results/{transaction_id}/review` |
| Copilot | `POST /ai/chat`, `/ai/query`; `GET /ai/documents` reports RAG disabled |
| Reports | `POST /reports/generate`, `GET /reports`, `GET /reports/{report_id}` |
| Admin | `GET /admin/audit`, `/admin/overview` |

Send `X-Demo-Role: Admin`, `Analyst`, or `Manager` to exercise API role gates. If omitted, the role defaults to Analyst. `POST /ai/documents/upload` returns HTTP 501 because document/RAG ingestion is not implemented.

## Tests

```powershell
python -m pytest -q
```

## Scope and limitations

This is an educational MVP, not a production finance system. It does not provide production authentication, tenant isolation, true-user authorization, managed/production-grade source integrations, payment execution, native Power BI, background job queues, trained ML anomaly models, LLM/agent orchestration, embeddings/vector search, PDF reports, scheduled reports, or document upload/RAG.

Monetary values are stored as decimal NUMERIC columns. PostgreSQL is supported by SQLAlchemy configuration but is not covered by the local test suite. Synthetic data is deterministic by seed, but its rolling date window moves with the system date; it includes a seasonal travel-spend pulse, six high-value transactions, eight duplicate invoice pairs, and 120 deliberately late settled invoices for demonstration review.
