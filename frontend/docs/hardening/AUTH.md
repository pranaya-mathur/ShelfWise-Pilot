# Frontend session handling (AUD-011)

## Current approach
The API client (`src/lib/api.ts`) stores the Bearer JWT (`shelfwise_access_token`)
and auth metadata (`shelfwise_auth_meta`) in `localStorage` and sends it as an
`Authorization: Bearer` header through the Next.js `/api/v1` rewrite.

## Risks of localStorage JWTs
- Any script running on the origin (XSS, compromised dependency, malicious
  browser extension content script) can read and exfiltrate the token.
- The token is not bound to the browser; theft allows replay until `exp`.
- No server-side revocation of an already-issued token beyond its expiry.

## Mitigations implemented
| Control | Where |
| --- | --- |
| JWT `exp` checked before every request (5s skew); expired tokens are cleared and the request fails locally with "Your session has expired. Please sign in again." (no network call) | `request()`, `downloadExportFile()`, `getAccessToken()` |
| `getAuthMeta()` returns `null` and clears storage when the token has expired, so the UI never shows a stale signed-in user | `api.ts` |
| A 401 from the API clears token + auth meta | `request()`, `downloadExportFile()` |
| `logout()` clears token and auth meta; both it and automatic clearing emit `shelfwise:auth-cleared` so `Header` resets UI and the page reloads data | `api.ts`, `Header.tsx` |
| Login/registration 401s (no stored token) show the backend message and do not emit the cleared event | `request()` |
| No `dangerouslySetInnerHTML` / `innerHTML` anywhere in `src/`; API/LLM text is rendered as React text nodes (auto-escaped) | whole frontend |
| Failures no longer swallowed: workspace load banner (`page.tsx`), system-status card (`PilotReadinessCard.tsx`), import polling errors + clipboard failure (`ImportModal.tsx`), demo-catalog seed error detail | components |
| Import polling: no overlapping requests, late responses ignored after unmount/reset | `ImportModal.tsx` |

## Known limits
- Expiry enforcement is client-side convenience; the backend remains the
  source of truth and still validates signature/expiry on every request.
- Tokens without an `exp` claim are not treated as expired by the client.

## Phase 2 (not in scope here)
Move to `HttpOnly; Secure; SameSite=Lax/Strict` session cookies (or a
short-lived access token in memory + HttpOnly refresh cookie) with CSRF
protection. This requires backend changes (cookie issuance, refresh/revoke
endpoints, CSRF token) and is tracked as a follow-up. Pair with a strict
Content-Security-Policy (no inline scripts) to further reduce XSS impact.
