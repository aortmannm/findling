# API

The REST API lives under `/api/v1`; its OpenAPI schema is at
`/api/v1/openapi.json` (admins). Its `info.version` is the Findling version; see
[RELEASING.md](RELEASING.md) for what may change between versions.

## Search and paging

`GET /api/v1/search` answers one page of a ranked list. It never calls an LLM.

| Parameter | Default | Meaning |
|---|---|---|
| `q` | `""` | The query, up to 500 characters. Empty with a date range or workspace: the items in it, newest first. Empty without either: no hits |
| `limit` | 20 | Hits per page, 1–100 |
| `offset` | 0 | Where the page starts in the ranked list, 0–900 |
| `source` | all | Repeat to search only these sources |
| `from`, `to`, `undated` | – | Time range; see the OpenAPI schema |
| `workspace` | – | A workspace's id: only its items. With an empty `q`, they are listed newest first. 404 if the caller has no such workspace |
| `semantic_ratio` | 0.5 | 0 = keywords only, 1 = meaning only |
| `explain` | false | Add each hit's `score_details`, for debugging |

The answer, besides `query`, `took_ms` and `hits`:

| Field | Meaning |
|---|---|
| `offset` | Where this page starts |
| `has_more` | Another page follows; ask for it with `offset` + the number of `hits` |
| `totals` | Matching items per queried source over all pages; `null` if the index can't count them |
| `total` | The sum of `totals` |
| `total_is_lower_bound` | The totals are "at least": hits found only by meaning may follow further down |
| `filters` | The filters that were applied |
| `workspace_matches` | With `workspace`, on the first page: its own texts (`part`: `job_ad` or `notes`) that contain every word of `q`, each with a `snippet`. Not counted in `totals`; empty while a source or date filter is active |

Each hit has a `score` from 0 to 1 (1 = best match). It never rises down the
list, across pages too: a hit never scores higher than one ranked above it, so the
score can be shown next to the hit as is. A date range listed without a query
(newest first) is not ranked; its hits all score the same. Scores compare hits of
one search, not hits of different searches. With `explain=true`, each hit also
carries `score_details`, the index's own breakdown of its raw score (Meilisearch
ranking rules); its shape may change between versions.

The order is stable while the index doesn't change, so paging with the same query
and filters returns each hit once. Stop when `has_more` is false or a page comes
back empty. To page through one source, send the same `source` filter with every
page; `totals` stays the same across pages.

## Workspaces

A workspace belongs to one user and holds references to indexed items, its own texts
(`job_url`, `job_ad`, `notes`) and saved searches. For anyone else it doesn't exist
(404). API tokens with the `search` scope can read workspaces; changing them needs a
signed-in session (`token_not_allowed` otherwise). Every change except deleting the
workspace answers the whole workspace.

| Call | Does |
|---|---|
| `GET /api/v1/workspaces`, `GET …/{id}` | List them, newest first, or read one |
| `POST /api/v1/workspaces` | Create one: `name`, optionally the texts |
| `PUT …/{id}` | Change the fields that are sent |
| `DELETE …/{id}` | Delete it. Its items stay in their services and in the index |
| `PUT …/{id}/items` | Add a hit by `source` and `id`, with a `role` (`job_ad`, `cv`, `email`, `notes`, `other`), or change its role |
| `DELETE …/{id}/items?source=&id=` | Take an item out |
| `POST …/{id}/searches`, `DELETE …/{id}/searches/{search}` | Save a search (`name`, and `params`: the search page's URL parameters) or delete it |

Limits: 200 workspaces per user, 500 items and 50 saved searches in each (`conflict`
beyond that). Items of a source the user may no longer see are left out.

`POST /api/v1/ask` takes `workspace` too. The answer may then also cite the job ad and
the notes, with `source` `workspace` and a link relative to the server.

## Errors

Every error response, from an endpoint, the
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
| `token_not_allowed` | 403 | API tokens can't manage accounts or change workspaces |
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
