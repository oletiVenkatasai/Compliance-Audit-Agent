# Independent Review Guide

Credential-free snapshot of the active `D:\Compliance-Audit-Agent` source after
the R1/R2 remediation. It contains no `.env`, API key, password, private key,
or certificate.

## Reproduce tests

Run from `backend` with the project virtual environment:

```powershell
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests\test_phase2.py tests\test_phase3.py tests\test_phase4.py
.\.venv\Scripts\python.exe -m compileall -q app tests
```

The result after R1/R2 was 39 passed, 8 warnings, exit 0.

The suite is primarily SQLite/fake-service coverage. Independent review
should additionally verify real MySQL migrations and live Hindsight behavior.
