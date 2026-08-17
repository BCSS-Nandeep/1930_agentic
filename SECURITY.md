# Security

## Findings (pre-demo review on this host)

| Finding | Severity | Status | Recommendation |
| --- | --- | --- | --- |
| Docker / container scan not run (Docker absent) | Medium | Open | Install Docker Desktop; scan images before any network demo |
| Dependency scan not run in CI | Medium | Open | Add pip-audit + npm audit in CI |
| Secret scan not automated | Low | Partial | `.gitignore` excludes `.env`; do not commit secrets |
| Local JWT `AUTH_MODE=local_jwt` | Medium | By design | Enable Keycloak before any shared demo |
| Seed passwords in `.env.example` | Medium | Documented | Change all seed passwords; never use on a public IP |
| SSE token in query string | Medium | POC | Prefer cookie SSE or authenticated fetch stream |
| SQLite file on disk | Low | POC | Move to Postgres + volume encryption for demo servers |
| No malware scan on uploads | High (prod) | Placeholder | ClamAV/ICAP before storing evidence |
| Browser STT sends speech to vendor (Chrome) | High (privacy) | Documented | Prefer on-box faster-whisper/IndicConformer for sensitive demos |
| 4 GB GPU cannot isolate model tenants | Info | Hardware | Remote vLLM with auth |
| HTTPS not enabled locally | Medium | Dev | TLS reverse proxy for demo |
| Prompt injection tests | Low | Covered in unit/API tests | Expand red-team set |
| Case isolation | — | Session keyed by call_id | Keep voice workers stateless per call |
| SQL injection | — | SQLAlchemy bound params | Keep it that way |
| XSS | — | React text rendering | Avoid `dangerouslySetInnerHTML` |
| Official 1930 integration | — | Forbidden | Requires written authorization |

## Controls present

TLS headers (basic), CORS allowlist, JWT, RBAC, password hashing (bcrypt), session expiry via JWT `exp`, upload MIME/size limits, SHA-256 evidence hashing, audit log, PII/OTP masking, no `execute_sql` tool, no arbitrary HTTP tool.
