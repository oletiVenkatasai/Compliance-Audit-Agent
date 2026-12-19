# Compliance & Audit Agent

An AI-powered compliance management and pre-audit readiness platform built with **React + Vite**, **FastAPI**, **MySQL**, **PyMuPDF**, **Groq**, and **Hindsight Cloud** persistent memory.

## Core Design Guardrails

- **MySQL as System of Record**: Official regulatory requirements, controls, test histories, policy versions, validated audit findings, and remediation records are persisted in MySQL.
- **Hindsight Cloud Persistent Memory**: Uses real `retain`, `recall`, and `reflect` operations via `hindsight-client` (`https://api.hindsight.ai`) to remember historical audit patterns across sessions.
- **Human-in-the-Loop Review Gate**: AI-extracted audit findings remain in `PENDING_REVIEW` until validated by a human reviewer.
- **No Fabricated Compliance Claims**: Regulations and controls are never invented; AI responses distinguish verified MySQL evidence from AI risk hypotheses.

## Project Structure

```text
Compliance-Audit-Agent/
├── .env.example
├── .gitignore
├── README.md
├── backend/
│   ├── requirements.txt
│   ├── storage/
│   │   └── uploads/
│   └── app/
│       ├── main.py
│       ├── config.py
│       ├── database.py
│       ├── init_db.py
│       ├── seed.py
│       ├── models/
│       ├── schemas/
│       ├── services/
│       └── routers/
└── frontend/
    └── README.md
```

## Windows Setup & Run Commands (Phase 1)

Run all commands below in **Windows PowerShell** from the project root (`D:\Compliance-Audit-Agent`).

### 1. Create the Root `.env` File

```powershell
Copy-Item .env.example .env
```

Edit `.env` and fill in your local MySQL credentials (`MYSQL_USER`, `MYSQL_PASSWORD`, `MYSQL_DATABASE`), `GROQ_API_KEY`, and `HINDSIGHT_API_KEY` (`HINDSIGHT_BASE_URL=https://api.hindsight.ai`). Never commit `.env`.

### 2. Verify Existing MySQL 8.0 Service & Create Database (Optional Manual Step)

Confirm the Windows MySQL service is running:

```powershell
Get-Service MySQL80
```

If you want to inspect or create the database manually using the MySQL CLI:

```powershell
& "C:\Program Files\MySQL\MySQL Server 8.0\bin\mysql.exe" -u root -p -e "CREATE DATABASE IF NOT EXISTS compliance_audit_db CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"
```

*(Note: `python -m app.init_db` also creates the database automatically if your MySQL user has `CREATE DATABASE` permission.)*

### 3. Create Python Virtual Environment & Install Backend Dependencies

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

### 4. Initialize MySQL Tables & Verify Connection

From the `backend` directory (with `.venv` activated):

```powershell
python -m app.init_db
```

Optional: insert clearly labelled **fictional demo records** (`DEMO ONLY`) for testing:

```powershell
python -m app.seed --confirm-demo
```

### 5. Run the FastAPI Backend

From the `backend` directory:

```powershell
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Verify configuration and live MySQL status:

- Root info: `http://127.0.0.1:8000/`
- Health check (MySQL live + Groq/Hindsight config check): `http://127.0.0.1:8000/api/health`
- Full live external verification (MySQL + Groq API + Hindsight Cloud): `http://127.0.0.1:8000/api/health?live=true`
- Swagger UI: `http://127.0.0.1:8000/docs`
