# PlanBuddy API

One versioned REST API for the PlanBuddy Android app and website. It is a modular FastAPI service backed by PostgreSQL. Swagger UI is at `/docs`, ReDoc at `/redoc`, and the OpenAPI contract at `/openapi.json`.

## Local setup

Requirements: Python 3.12+ and PostgreSQL 14+ (or a Supabase PostgreSQL project).

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
# Edit .env with the PostgreSQL URL and Supabase project URL/JWT secret.
alembic upgrade head
uvicorn app.main:app --reload
```

## Deploy on Render

This repository includes a `render.yaml` Blueprint for a Python web service. Push the repository to GitHub/GitLab/Bitbucket, then in Render choose **New → Blueprint** and select the repository. During setup, provide `DATABASE_URL` using the Supabase Session Pooler URL (URL-encode the password and include `?sslmode=require`), `SUPABASE_ANON_KEY` using the project's anon/publishable key, and `CORS_ORIGINS` using comma-separated website origins. Never use the Supabase service-role key here. If the project uses HS256 JWT signing, set `SUPABASE_JWT_SECRET` in the Render service environment; asymmetric signing keys are read from Supabase JWKS.

The Blueprint applies Alembic migrations when the service starts and checks `/api/v1/health`, which verifies the database connection. After deployment, open `https://<your-service>.onrender.com/docs`. The Blueprint uses Render's free plan for initial setup; free web services can sleep after 15 minutes without inbound traffic and may take about a minute to wake up. Upgrade the service plan for an always-on API.

Email/password authentication is available through `POST /api/v1/auth/signup`, `POST /api/v1/auth/login`, and `POST /api/v1/auth/logout`. These endpoints proxy Supabase Auth; passwords are not stored by this API. Signup can require email confirmation depending on the Supabase Auth settings. Login returns the Supabase session, including access and refresh tokens. Logout requires `Authorization: Bearer <access-token>`.

Phone OTP and Google sign-in continue to use Supabase Auth from the Android or web client; send their resulting access token as `Authorization: Bearer <token>` to protected API routes. The API validates Supabase's token issuer, audience, expiry, and signature. Configure `SUPABASE_URL` to the project base URL and `SUPABASE_ANON_KEY` to the project's anon or publishable key. For HS256 projects, also configure `SUPABASE_JWT_SECRET`; ES256/RS256 keys are verified from the project's JWKS endpoint. Never put the Supabase service-role key in this API's public configuration.

For a local PostgreSQL container plus API, copy `.env.example` to `.env`, set `SUPABASE_URL`, then run `docker compose up --build`. The compose file's database password is for local development only.

## Main routes

All application routes are under `/api/v1`.

| Area | Routes |
|---|---|
| Authentication | `POST /auth/signup`, `POST /auth/login`, `POST /auth/logout` (under `/api/v1`) |
| Operations | `GET /health` |
| Profile | `GET /me`, `PATCH /me` |
| Groups | `GET/POST /groups`, `GET/DELETE /groups/{group_id}`, `GET /groups/{group_id}/members`, role update, ownership transfer, leave |
| Invitations | `POST /groups/{group_id}/invites`, `DELETE /groups/{group_id}/invites/{invite_id}`, `POST /invites/accept` |
| Plans | `GET/POST /groups/{group_id}/plans`, `PATCH/DELETE /groups/{group_id}/plans/{plan_id}` |
| Polls | `GET/POST /groups/{group_id}/polls`, vote, results, close |
| Checklist | `GET/POST /groups/{group_id}/checklist`, `PATCH/DELETE /groups/{group_id}/checklist/{item_id}` |
| Expenses | `GET/POST /groups/{group_id}/expenses`, `GET /groups/{group_id}/expenses/balances` |
| Activity and notifications | `GET /groups/{group_id}/activity`, `GET /notifications`, `POST /notifications/{notification_id}/read` |

Private group resources verify membership for every request. Owner/admin permissions protect invite management and poll closure; owners cannot leave as the sole owner. Expense amounts are stored in the currency's minor unit (for INR, paise), with equal splits and remainder paise assigned deterministically.

## Migrations and deployment

Schema changes use Alembic. Run `alembic upgrade head` as a deployment step. A Dockerfile is included; supply database/auth settings as deployment secrets. Use managed PostgreSQL with backups in production. Keep `.env` out of source control. Restrict `CORS_ORIGINS` to the deployed website origins.

## Jenkins

Create a Jenkins Pipeline job pointing to this repository and ensure the agent has Python 3.12+ on `PATH`. `Jenkinsfile` creates a virtual environment, installs requirements, and checks Python syntax on Windows or Linux agents. It does not run tests because this starter has no test suite yet.

Database migrations are opt-in. In Jenkins, add a **Secret text** credential with ID `planbuddy-database-url` and value set to the deployment PostgreSQL URL. Run the pipeline with `APPLY_MIGRATIONS` enabled to apply Alembic migrations. Keep this unchecked for normal builds. The pipeline does not deploy or restart the API; configure that stage for your hosting provider once selected.

## Current boundaries

Authentication identity comes from Supabase; profile and app data are stored here. Push delivery, OTP/Google provider setup, account deletion workflows, and external hosting configuration depend on product/provider credentials and are not embedded in this API starter. Review retention/deletion behavior and production role policies before launch.
