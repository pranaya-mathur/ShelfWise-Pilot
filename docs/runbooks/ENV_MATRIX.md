# Environment Matrix — Local / Pilot / Production

Use this as the single source of truth for which flags are safe in each mode.

| Variable | Local demo | Real Shopify pilot (`staging`) | Production |
| :--- | :--- | :--- | :--- |
| `ENVIRONMENT` | `local` | `staging` | `production` |
| `AUTH_SOFT_TENANCY` | `true` (header demo OK) | `false` | `false` |
| `AI_PROVIDER` | `mock` OK | `openai` / `gemini` / `bedrock` | real provider |
| `AI_ALLOW_MOCK_FALLBACK` | `true` | `false` | `false` |
| `SHOPIFY_ALLOW_MOCK` | `true` | `false` | `false` |
| `SECRET_KEY` | default OK for laptop | **strong random** (startup rejects placeholder) | **strong random** |
| `CORS_ORIGINS` | `localhost:3000` | add tunnel / pilot UI origins | production UI origin(s) |
| `SHOPIFY_CLIENT_ID/SECRET` | optional | required for OAuth | required |
| `SHOPIFY_OAUTH_REDIRECT_URI` | `http://127.0.0.1:8000/...` | public HTTPS callback | public HTTPS |
| Postgres | local or Compose `postgres` | managed Postgres | managed Postgres |
| S3 / SQS | LocalStack (Compose) or `/tmp` fallback | AWS | AWS |

## Docker Compose defaults

`docker compose up --build` starts in **local demo** mode:

- Mock AI + mock Shopify allowed
- Soft tenancy on
- Postgres + LocalStack (S3/SQS) + API + import worker + Next.js UI

Override via a root `.env` file (Compose auto-loads it), for example pilot:

```bash
ENVIRONMENT=staging
AUTH_SOFT_TENANCY=false
AI_PROVIDER=openai
AI_API_KEY=sk-...
AI_ALLOW_MOCK_FALLBACK=false
SHOPIFY_ALLOW_MOCK=false
SECRET_KEY=<long-random>
SHOPIFY_CLIENT_ID=...
SHOPIFY_CLIENT_SECRET=...
SHOPIFY_OAUTH_REDIRECT_URI=https://your-host/v1/stores/shopify/callback
```

## Honest behavior reminders

- Staging/production **never** silently mock AI or Shopify unless you force local-only flags (code gates on `ENVIRONMENT=local`).
- JWT is required when soft tenancy is off.
- Schema: API container runs `alembic upgrade head` on start (`RUN_MIGRATIONS=true`).
