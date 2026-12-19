# Compliance & Audit Agent – Development Plan

## Objective

Build a working AI-powered Compliance and Audit Agent using React, FastAPI, MySQL, Groq and Hindsight.

## Technology Stack

- Frontend: React + Vite
- Backend: Python FastAPI
- Database: MySQL
- AI: Groq API
- Persistent Memory: Hindsight Cloud
- PDF extraction: PyMuPDF

## Phase 1: Infrastructure

- Set up project structure and configuration.
- Configure MySQL and SQLAlchemy.
- Create database models and tables.
- Configure Groq and Hindsight Cloud using environment variables.
- Create .env.example and .gitignore.

## Phase 2: Compliance Management

- Implement document upload.
- Extract PDF text with page references using PyMuPDF.
- Implement controls, control tests and audit findings.
- Create a human review queue for AI-extracted findings.

## Phase 3: Hindsight Memory

- Implement genuine Retain, Recall and Reflect.
- Retain important findings and remediation updates.
- Recall historical compliance issues.
- Track policy version approval context.

## Phase 4: Intelligent Analysis

- Build deterministic compliance gap detection.
- Implement AI compliance chat.
- Ground responses in database records and document evidence.
- Clearly identify missing or uncertain evidence.

## Phase 5: Frontend and Testing

- Build a responsive dashboard and essential modules.
- Integrate frontend and backend.
- Test MySQL, Groq and Hindsight end-to-end.
- Prepare README and demo workflow.

## Development Rules

- MySQL is the source of truth.
- Hindsight provides persistent contextual memory.
- Never invent regulations, controls, evidence or citations.
- AI-generated findings require human approval.
- Use fictional data only when clearly labelled as demonstration data.
- Prioritize a working MVP over unnecessary features.
