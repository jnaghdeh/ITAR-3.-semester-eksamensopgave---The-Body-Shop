# Real-Time & External Interface Contracts: BodyShift MVP

**Feature**: `001-bodyshift-mvp`  
**Date**: 2026-11-30  
**Companion Contract**: `specs/001-bodyshift-mvp/contracts/openapi.yaml`

This document specifies the three non-REST external/real-time boundaries mandated by Principle IV (`T2 › 5`):
1. **WebSocket Real-Time Channel (`/ws`)** for contextual shift chat (`US-14`), 1-to-1/group chat (`US-16`), live notification delivery, and immediate session revocation (`US-01`).
2. **W3C Web Push (VAPID) Service Worker Contract** for native OS pop-up alerts when the browser/PWA is closed (`US-03`, `US-06`, `US-11`–`US-16`, `OQ-4`).
3. **External System File/Feed Contracts**: RFC 5545 iCalendar (`.ics`) for Apple/Google Calendar (`US-07`) and `salary.dk` CSV export (`US-19`).

---

## 1. WebSocket Real-Time Protocol (`/ws`)

- **Endpoint**: `ws://localhost:8080/ws` (or `wss://<host>/ws` over HTTPS), reverse-proxied by Nginx with `Upgrade: websocket` to `backend:8000/ws`.
- **Authentication (`Principle IV & VII`)**:
  - Uses the exact same `bodyshift_session` `HttpOnly; SameSite=Lax` cookie sent automatically by the browser on handshake.
  - **Forbidden**: Passing session tokens in URL query parameters (`?token=...`) is strictly prohibited to prevent credential leakage in access logs.
  - Missing, expired, or deactivated session closes handshake with WebSocket close code `4401` (`Unauthorized`). Users with `must_change_password = true` are rejected with close code `4403` (`Password change required`).
- **Immediate Deactivation Revocation (`US-01`)**:
  - When `POST /api/v1/employees/{id}/deactivate` runs, `ConnectionManager` sends `{"event": "session.revoked", "data": {"reason_da": "Din konto er blevet deaktiveret."}}` to all active sockets for that `employee_id` and immediately closes them with code `4401`.

### Server-to-Client Envelope
```json
{
  "event": "chat.message | notification.created | schedule.published | shift.updated | swap.updated | announcement.published | session.revoked",
  "timestamp": "2026-12-01T14:22:10Z",
  "data": {}
}
```

### Event Routing Rules
| Event | Recipients | UI Effect |
|---|---|---|
| `chat.message` | Members of `DIRECT_1_TO_1` thread; all active store users for `STORE_GROUP` or open `SHIFT` threads (`open_status != 'NONE'`); or ONLY the assigned employee, *Butikschef*, and colleagues involved in an active swap/handover for assigned non-open `SHIFT` threads (`FR-004`, `FR-024`) | Appends message in real time without page reload (`US-14`, `US-16`) |
| `notification.created` | Target `recipient_id` (always delivered in-app; OS pop-up gated by preferences) | Increments unread badge & displays toast |
| `schedule.published` | All active store users | Refreshes *"Min vagtplan"* & *"Vagtoversigt"* (`US-06`, `US-07`) |
| `shift.updated` | Affected assignees + *Butikschef* + viewers of *Ledige vagter* | Updates shift card & open-shift status live |
| `swap.updated` | `requester_id`, `target_employee_id`, and all `BUTIKSCHEF` sockets | Updates live swap tracker (`US-10`, `US-11`) |
| `announcement.published` | Active users matching `target_audience` | Highlights unread badge on *Opslagstavle* (`US-15`) |

---

## 2. W3C Web Push & Service Worker Contract (`OQ-4`, `US-16`)

- **Standard**: RFC 8030 (Web Push) + RFC 8292 (VAPID ECDSA P-256).
- **3-Layer Boundary**: Layer 2 (`business/services/notification_service.py`) evaluates quiet-mode preferences and formats Danish payloads, then delegates outbound HTTPS push delivery downward to Layer 3 (`data/webpush_gateway.py` via `WebPushSender`), keeping Layer 2 free of network/HTTP libraries.
- **Server-Side Quiet-Mode Filter (`FR-027`)**:
  Before dispatching a Web Push payload to `push_subscriptions` for `recipient_id`:
  1. If `preferences.web_push_enabled == false` → skip Web Push (in-app DB notification still stored).
  2. If `category == 'GROUP_CHAT'` and `preferences.mute_group_chat == true` → suppress Web Push.
  3. If `preferences.quiet_on_days_off == true` and the employee has **no active non-sick scheduled shift** on today's `Europe/Copenhagen` date:
     - Suppress `GROUP_CHAT`, `DIRECT_CHAT`, and `TIME_AND_PAYROLL` Web Push pop-ups (in-app notifications remain stored for next sign-in).
     - Deliver `CRITICAL_SHIFT`, `SWAP_AND_SICK` (when directly targeted or opted in), and `ANNOUNCEMENT` if `preferences.receive_critical_shift_alerts == true`.
  4. Expired browser endpoints returning HTTP `404` or `410` from the browser push service are automatically deleted from `push_subscriptions`.

### Encrypted Push JSON Payload (handled by `frontend/public/sw.js`)
```json
{
  "title": "Ny vagtplan udgivet",
  "body": "Vagtplanen for December 2026 er nu udgivet. Se dine vagter i BodyShift.",
  "tag": "bodyshift-schedule-2026-12",
  "url": "/min-vagtplan"
}
```

---

## 3. RFC 5545 iCalendar (`.ics`) Feed Contract (`US-07`, `FR-015`)

- **Endpoint**: `GET /api/v1/calendar/{calendar_token}.ics` (`Content-Type: text/calendar; charset=utf-8`).
- **Headers**: `Cache-Control: no-store, must-revalidate` so calendar clients never serve stale cached shifts.
- **Event Mapping**:
  - `UID`: `shift-{shift.id}@bodyshift.local` (never changes across edits or swaps).
  - `SEQUENCE`: `{shift.version}` (increments on every edit).
  - `DTSTART;TZID=Europe/Copenhagen` / `DTEND;TZID=Europe/Copenhagen`: Local store wall-clock times with embedded `VTIMEZONE` definition for `Europe/Copenhagen` (`CET`/`CEST`).
  - `SUMMARY`: `{shift_type.name_da} – The Body Shop` (e.g., `Åbnevagt – The Body Shop`).
  - `DESCRIPTION`: Includes break duration (`Pause: 30 min`) and co-worker first names on overlapping shifts (no phone numbers or wages).
  - **Cancellation Tombstones (`SC-004`)**: The `VCALENDAR` header emits `METHOD:PUBLISH`, and rows in `shift_assignment_tombstones` for that employee within the last 30 days emit a `VEVENT` with the original `UID`, `SEQUENCE:{tombstone.sequence}`, and `STATUS:CANCELLED` so Apple Calendar and Google Calendar automatically remove swapped-away shifts.

---

## 4. `salary.dk` Payroll CSV Export Contract (`US-19`, `OQ-3`, `FR-032`)

- **Endpoint**: `GET /api/v1/payroll/export?period=YYYY-MM` (`Butikschef` only).
- **Pre-Export Gate**: Returns `409 Conflict` listing blocking entries if any `time_entries` row in `YYYY-MM` has `clock_out_at IS NULL` or `status IN ('REGISTRERET', 'AFVENTER_GODKENDELSE', 'AFVIST_RETUR')`.
- **File Format**:
  - `Content-Type`: `text/csv; charset=utf-8`
  - `Content-Disposition`: `attachment; filename="bodyshift-loengrundlag-YYYY-MM.csv"`
  - **Byte Prefix**: UTF-8 BOM (`0xEF 0xBB 0xBF`) so Microsoft Excel on Windows/macOS renders `æ`, `ø`, `å` cleanly without import wizards.
  - **Delimiter**: Semicolon (`;`)
  - **Line Ending**: `CRLF` (`\r\n`, RFC 4180 / Excel standard)
  - **Number Formatting**: Danish decimal comma with 2 decimal places (`37,50`, `165,00`), no thousands separator.
  - **Exact Header Row**:
    ```csv
    MedarbejderID;Navn;E-mail;Lønperiode;Normaltimer;Aftentimer;Lørdagstimer;Søn- og helligdagstimer;Timeløn (DKK);Tillæg (DKK);Bruttoløn (DKK)
    ```
