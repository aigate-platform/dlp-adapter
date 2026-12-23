# dlp-adapter
Сервис интеграции с DLP-системами, обнаружения, маскирования и восстановления чувствительных данных

## DLP Adapter — Interop and Rules API

Implementation of tasks A01–A06.

### Technology stack

- Python 3.12
- FastAPI
- Pydantic
- HTTPX
- pytest
- Docker

### Local installation

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### Run

```bash
PYTHONPATH=src python -m uvicorn dlp.main:app --port 8000
```

Swagger UI: http://localhost:8000/docs

### Tests

```bash
PYTHONPATH=src python -m pytest -q
```

### API

| Method | Path |
|---|---|
| POST | /interop/v1/check |
| GET | /interop/v1/check/{request_id} |
| GET | /internal/v1/dlp/rules |
| POST | /internal/v1/dlp/rules |
| PATCH | /internal/v1/dlp/rules/{id} |
| DELETE | /internal/v1/dlp/rules/{id} |

Synchronous processing is the default.
Use async=true for asynchronous checks.

Configuration is documented in .env.example.
Set environment variables before starting the service.

### Integration status

The processing engine and rules client are injected dependencies.
Without them, the API returns an unavailable response.

The current state store is temporary and process-local.
Production cache, Guardrails and partner API integration
are pending.

The API contract must be checked against the final
Interop specification and dlp.yaml.

## Rules API

All endpoints require service Bearer authorization
and X-Trace-Id.

| Method | Endpoint | Success |
|---|---|---|
| GET | /internal/v1/dlp/rules | 200 |
| POST | /internal/v1/dlp/rules | 201 |
| PATCH | /internal/v1/dlp/rules/{id} | 200 |
| DELETE | /internal/v1/dlp/rules/{id} | 200 |

Run local tests:

    PYTHONPATH=src python -m pytest -q

Latest local result: 66 passed, 1 dependency warning.

Production integration remains pending.

## Guardrails integration

Start both services:

    docker compose up -d --build

Local endpoints:

- DLP Adapter: http://localhost:8000/docs
- Guardrails health: http://localhost:8080/healthz
- Guardrails management: http://localhost:9080
- Guardrails scan: POST http://localhost:9080/v1/scan

The Guardrails image is pinned by SHA256.
AMD64 emulation is used on Apple Silicon.

DLP Adapter uses Guardrails for batch scanning,
masking and rules management.

Environment variables:

- GUARDRAILS_BASE_URL
- GUARDRAILS_API_URL
- INTEROP_CREDENTIALS_JSON
- DLP_RULES_TOKEN

Configure service credentials before calling protected APIs.

Run tests against local Guardrails:

    TEST_GUARDRAILS_URL=http://localhost:9080 PYTHONPATH=src python -m pytest -q

Verified: 70 passed, 1 dependency deprecation warning.

Current limitations:

- Built-in rules cannot be disabled or deleted.
- Combined definition and enabled updates are not supported.
- Management API must not be exposed publicly.
- Production persistence and mandatory rule policy require agreement.
- Cross-team integration A05 remains pending.
