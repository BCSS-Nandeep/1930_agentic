# API

Base: `http://localhost:8000`

Auth: `Authorization: Bearer <jwt>` or `X-Service-Token` for the voice worker.

| Method | Path | Notes |
| --- | --- | --- |
| GET | `/health` | Liveness + capability flags |
| GET | `/api/meta` | Providers |
| POST | `/api/auth/login` | `{username,password}` |
| GET | `/api/auth/me` | Current user |
| GET | `/api/overview` | Dashboard stats |
| GET | `/api/cases` | Queue |
| POST | `/api/cases` | Manual/service create |
| GET | `/api/cases/{id}` | UUID or case number |
| PATCH | `/api/cases/{id}` | status, priority, assignment |
| GET | `/api/cases/{id}/transcript` | |
| GET | `/api/cases/{id}/evidence` | |
| GET | `/api/cases/{id}/events` | |
| POST | `/api/cases/{id}/evidence` | multipart file |
| GET | `/api/calls` | |
| GET | `/api/audit` | admin/auditor/supervisor |
| POST | `/api/internal/calls` | start call session |
| POST | `/api/internal/agent/turn` | `{call_id,text,state?}` |
| GET | `/api/events/stream` | SSE `?access_token=` |

Voice: `ws://localhost:8100/ws/call` messages `{type:transcript,text}` / `{type:end}`.
