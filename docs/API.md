# API errors

The REST API lives under `/api/v1`; its OpenAPI schema is at
`/api/v1/openapi.json` (admins). Every error response, from an endpoint, the
sign-in check or the framework, has one shape:

```json
{"error": {"code": "totp_required", "message": "Enter the two-factor code."}}
```

- `code` is stable: branch on it. Codes are never renamed or reused; new ones
  may be added, so treat an unknown code by its HTTP status.
- `message` is for people and may change; show it, don't parse it.
- Headers still matter where noted (`Retry-After` on `throttled`).

The codes live in `findling.api.errors.Code`.

| Code | Status | Meaning |
|---|---|---|
| `invalid_request` | 400 (422 for webhook payloads) | The values were understood but refused; the message says why |
| `validation_failed` | 422 | The body or query doesn't fit the schema; the message names the fields |
| `not_found` | 404 | No such endpoint, item, source, session, token or scan |
| `method_not_allowed` | 405 | |
| `conflict` | 409 | |
| `too_many_requests` | 429 | |
| `internal_error` | 500 | A bug; details are in the server log only |
| `upstream_error` | 502 | A service Findling called failed (e.g. an OAuth token endpoint) |
| `unavailable` | 503 | |
| `not_set_up` | 401 | The first-start wizard hasn't run yet |
| `sign_in_required` | 401 | No valid session or API token |
| `csrf_failed` | 403 | `X-Findling-CSRF: 1` missing, or a foreign `Origin` |
| `outside_open_networks` | 403, 400 | No-login mode, and the client isn't in `auth.open_networks` |
| `no_accounts` | 404 | Account endpoints in no-login mode |
| `totp_enrollment_required` | 403 | Admins must set up two-factor codes first |
| `missing_permission` | 403 | The session or token lacks the scope |
| `token_not_allowed` | 403 | API tokens can't manage accounts |
| `https_required` | 403 | Passwords are only accepted over HTTPS |
| `setup_code_required` | 403 | Changing the access mode needs an admin's password or the setup code |
| `wrong_credentials` | 401 | Wrong user name, password or two-factor code |
| `totp_required` | 401 | The password was right; send it again with the two-factor `code` |
| `throttled` | 429 | Too many failed sign-ins; wait `Retry-After` seconds |
| `wrong_password` | 400 | The re-entered password is wrong |
| `wrong_code` | 400 | The two-factor code doesn't match |
| `totp_already_enabled` | 400 | Turn two-factor codes off before setting them up again |
| `index_not_ready` | 503 | Search can't reach the index; see `/api/v1/status` |
| `feature_disabled` | 404 | Switched off in the configuration (answer model, offline copy, setup API) |
| `wrong_webhook_secret` | 403 | |
| `original_unavailable` | 404 | The service didn't hand out the item's original file |
| `defined_in_config` | 409 | The source is defined in `findling.toml` and can't be changed from the web app |
| `scan_running` | 429 | One network scan at a time |
| `provider_error` | 400 | The OAuth provider refused the sign-in |

`/api/v1/ask` streams NDJSON. Once the stream has started, a failure arrives as
an `{"error": "..."}` line in the stream, not as an error response.
