# G54: live messages reach only people who may open the document

Date: 2026-12-16, fail-closed part 2026-12-17. Orders of the Product Owner (D36). Scope: local development only. No accounting right (A4) was opened.

**Status: ACCEPTED / CLOSED — DEV ONLY** (PO, 2026-12-18, D39), on the evidence of the [security baseline audit](security-baseline-audit-g40-g55.md). The remaining limits below stay. Not a production-ready or pilot-ready status. Sections 1 to 6 describe the first part. Section 8 describes the fail-closed part, which replaced the limit "the rule lives in the websocket service".

## 1. Cause

When something changes, Frappe sends a live message over the websocket so that open screens refresh. It puts connections into rooms and sends each message to everybody in the room. A right is checked only at the entrance of some rooms, and never again.

| Room | Who could enter | What went out |
|---|---|---|
| List of a document type | Everybody with the right to the type | Type and number of every changed document, of all companies. This is the gap as it was registered |
| **Whole site** | Every employee, automatically | Messages for which Frappe names no receiver. Found by the audit for this order, see below |
| Task | Everybody who sends its number | Progress of a bulk job, with document numbers |
| One document | Checked at the entrance | Went on after the right was taken away |
| One person | Only the person | Went on after the account was disabled or signed out |

**Messages to the whole site were the more serious part.** Every employee of every company received:

- the result of a bulk salary assignment, leave allocation or shift assignment: employee numbers and document numbers;
- the complete POS closing entry of a till, with its totals;
- the numbers of bank statement imports and ledger merges.

Screens of other people ignore these messages, but they arrived in the browser and could be read there.

## 2. The rule

A message about a document is sent only if, at the moment of sending, the receiver

1. is an active, signed-in person, and
2. may open this document. This includes the company, warehouse and every other 2B rule.

There is no exception for administrators. A System Administrator receives only messages about documents they may open, so no business documents. A person without a company limit (an auditor of all companies) keeps receiving everything they may open.

## 3. How it works

| Part | Role |
|---|---|
| `twob_core/live.py` | One read-only function. It answers for the signed-in person: which of these documents may I open, which of these people may I see (G46). It uses Frappe's normal permission check with all 2B rules. No second list of rights exists |
| `realtime/handlers.js` | Takes each connection out of Frappe's rooms and keeps own rooms. For every message it finds the documents the message is about and asks the function above for every receiver, with the sign-in of that receiver. Only a clear "yes" is sent |

- **No answer, no message.** An error, a timeout or an unknown kind of message means that nothing is sent. Live messages only refresh a screen; the next loading shows the current state.
- **Nothing is remembered.** The question is asked after the message has arrived, so a right taken away counts from the next message. Messages that wait at the same moment share one question.
- **An ended sign-in closes the connection**: disabled, signed out, or signed in as somebody else.
- **A task belongs to the first person who asks for it**, which is the browser that started it.
- **The question is no activity.** It does not extend a session, so a forgotten page is still signed out.
- Frappe and ERPNext are unchanged. Nothing is written or migrated.

## 4. What was checked

| Case of the order | Result |
|---|---|
| 1, 2. Document of company A saved | A receives the message, B receives nothing at all |
| 3. Person in two companies | Receives both; after one company is taken away only the other |
| 4. No right to the document | Nothing, also for the System Administrator |
| 5. Right taken away while connected (company, role) | Nothing from the next message on |
| 6. Disabled, disabled with a session left over, signed out | Nothing, and the connection is closed |
| 7, 8. Guessed number, 7 room names through 7 commands, changed parameters | Nothing |
| 9. Change made by the queue worker | Same rule |
| 10. New connection; 16 documents saved by both companies at the same time | Same rule; everybody receives exactly their own, once |
| 11. Content | The other company receives no message, so no number, type or other detail |
| Site-wide messages of Frappe, 12 kinds | Only readers; unknown kinds are not sent |

## 5. Tests

| Check | Result | Evidence (`evidence/sprint-1.3/`) |
|---|---|---|
| New tests on the **old** code | 20 of 23 fail. The 3 that pass check that permitted messages still arrive and that people without the right to a type get nothing | `g54-before-fix-FAILED.log` |
| The same on the new code | 23 of 23 pass | full runs |
| Each rule removed on its own | 27 of 28 noticed. The last one is a second layer for rooms that nobody can enter; removing it changes nothing | `g54-mutation-check.txt` |
| Full regression on separate new clean sites, including G40–G53 | Runs 2 and 3 green: each 837 HTTP tests passed, 138 + 95 bench tests OK (1 bench test skipped), audit chain intact. Run 1 was stopped during the creation of its site, because a test had to be corrected (G55); it has no result | `g54-full-run2.log`, `g54-full-run3.log`, with the numbers per test file |
| `migrate` twice on a site built with older code | Clean; 449 live, people, history and isolation tests pass afterwards, audit chain intact | `g54-migrate-check.txt` |
| Dev site | `clear-cache` and restart only. Old audit entries unchanged (same SHA-256). One new entry, written by the daily check of G47. The accountant of each company may receive messages about their own invoices only, the System Administrator about none | `g54-dev-check.txt` |

In each run 23 HTTP tests (22 of A6, 1 payroll measurement) and 1 bench test were skipped. They were not run and do not count as passed. No older test was changed or removed.

**The unstable browser test of G46** (`test_vat_in_the_desk_form`): it passed in both full runs, and 10 of 10 times alone on each site. The test was not changed. Its weakness under load is not removed, so it can still fail now and then.

**Speed** on the local machine, for one saved document (`g54-speed.txt`): with 2, 20 and 60 open lists the last reader has the message after 25, 52 and 128 ms. Saving itself is not slower.

## 6. What changes for users

- Lists and forms refresh live as before for everybody who may see the document.
- After a data import only the person who imported sees the list refresh by itself. Frappe's message names no document, so the rights of the others cannot be checked. They see the new rows with the next loading.
- The result window of a bulk HR action appears only for people who may open all documents and employees in it.
- Live updates of website discussions are not sent. 2B does not use them.

## 7. What remains

- **Cost:** every message needs one short question per open screen to the web server. Frappe's own list already asks again after each message, so this roughly doubles that part. For many users at the same time it has to be measured on pilot hardware.
- ~~The rule lives in the websocket service, and without it Frappe's own behaviour would return.~~ Closed on 2026-12-17, see section 8.
- **Python realtime service:** Frappe also offers one. It does not load this file and must not be used.
- **Text in a message to one person** (for example "document X was renamed") is not searched for document numbers. It goes only to the person who started the action.
- **Frappe's AI chat (Flow)** has its own live channel with its own check. No 2B role has a right to it, and it is not part of this fix.
- **New gap G55 (a separate order):** renaming a document rewrites its name in the audit trail, and the hash chain then reports a change. It is older than this fix and was found by its tests, see [security-gaps.md](security-gaps.md).
- Not a production-ready or pilot-ready status.

## 8. Fail closed (2026-12-17)

**The weakness.** Frappe loads the rule of an app for each connection, after its own way of sending. If the 2B rule did not load, Frappe wrote a line into its log and went on alone. Proven on the old code: with a rule that cannot be loaded, a person of company 1 received number, type and author of an invoice of company 2 (`g54b-before-fix-FAILED.log`).

**The rule now:** no check, no message. Saving, lists and reports do not use this service and go on as usual.

| Layer | What it does | File |
|---|---|---|
| 1. Own service | 2B starts its own websocket service. It loads the 2B rule first. Frappe's way of sending to a whole room is never connected in it. A connection that cannot be secured stays open, but is in no room and can enter none | `realtime/server.js` |
| 2. Own channel | 2B sends live messages on a channel of its own. Frappe's service does not listen to it, so starting that service by mistake brings back nothing | `live.py`, `emit` |
| 3. Unclear is "no" | An error of the permission check, an unknown company scope, an unknown state of the account, a late, empty or incomplete answer: the message is not sent, and not sent later either | `handlers.js`, `live.py` |
| 4. Signal | The service reports every 5 seconds whether the rule is loaded, which version it is and how many checks failed. Without the signal for 20 seconds the site is not ready | `realtime/status.js` |

| Case of the order | What happens | Tested |
|---|---|---|
| 2B module cannot be loaded | Nobody receives anything; not ready; container unhealthy | yes |
| Permission resolver or permission check fails | Nothing sent, counted as a fault | yes |
| Company scope unknown, also "no limit" from an outdated cache although the table has a company | Nothing sent, counted as a fault | yes |
| State of the account unknown | Nothing sent | yes |
| New connection while the rule or the check fails | Nothing sent | yes |
| Change made by the queue worker while the check fails | Nothing sent | yes |
| Many changes at the same time while the check fails | Nothing sent; works again without a restart when the check works again | yes |
| Frappe's own service started instead | Receives no 2B message; not ready | yes |
| Message written directly to a room without a rule | Nothing sent | yes |

**Log.** A fault is logged with one of a few fixed texts and the name of the site. Document, person and the text of the error are never written. Tests search the log for them.

**Monitoring**

| Where | What |
|---|---|
| `bench --site <site> execute twob_core.readiness.report` | Lists the problem; the site is not ready |
| Every 10 minutes (`live.scheduled_check`) | One Error Log entry per state, "2B live messages: the protection is not in force" |
| `node apps/twob_core/realtime/health.js` | Exit code 0 only with the rule in force. Docker uses it as the health check |
| `docker logs` of the websocket service | Lines with "NOT SENT" and the reason |

**What to do:** see "Live messages" in [installation-runbook.md](../deployment/installation-runbook.md).

### Tests of this part

| Check | Result | Evidence (`evidence/sprint-1.3/`) |
|---|---|---|
| New tests on the **old** code | With the rule missing or failing, a person of company 1 received the messages of company 2. The third case fails only because the old code has no status signal | `g54b-before-fix-FAILED.log` |
| New code | 9 HTTP and 9 bench tests pass, and the 23 tests of the first part | full runs |
| Each rule removed on its own | **All 28 rules of the first part are noticed**, also rule 6. Of 22 new removals 21 are noticed. The last one (no. 30) is a second layer: each of the two layers alone is enough, without both the test fails | `g54b-mutation-check.txt` |
| Full regression on new clean sites, with G40–G53 | **Runs 4 and 6 green**: each 846 HTTP tests passed, 147 + 95 bench tests OK, audit chain intact. **Run 5 was not green**: 845 passed, 1 error | `g54-full-run4.log`, `-run5.log`, `-run6.log` |
| `migrate` twice on an older site | Clean; 458 tests pass afterwards, audit chain intact | `g54b-migrate-check.txt` |
| Dev site | `clear-cache` and restart only. The 44,986 old audit entries have the same SHA-256 | `g54b-dev-check.txt` |

In each full run 23 HTTP tests and 1 bench test were skipped. They do not count as passed.

**The error of run 5** came from the test client: the web server closes a connection after 15 seconds without a request, and one request was sent at that moment. Measured (5 of 40 lost at 14.995 s, none with new connections, `g54b-dropped-connection.txt`). The client now opens a new connection for each request; no check was changed. Two failures of another test during the rule removals probably have the same cause, but their output was not kept, so this is not proven.

**The unstable browser test** `test_vat_in_the_desk_form` passed in all three full runs. Alone it passed 29 of 30 times (one failure on the site of run 5).

### Correction about rule 6 (rooms without a rule)

The first report said that nobody can be in such rooms. That was not complete. Whoever has a document open is in an internal room of viewers (`open_doc:`), and a message written directly to this room would have reached them if the rule were missing. Frappe and 2B send no such messages, and the people in that room were allowed to open the document when they entered. There is now a test that writes to this room and to seven others, and it notices the missing rule. For all other unknown names the second layer holds: a connection can enter rooms only through five commands, each builds the room name itself, so nobody can be in any other room.

### What remains of this part

- **Start command.** The websocket service must be started with `apps/twob_core/realtime/server.js`. Only `deploy/dev/compose.yml` exists today; every later installation needs the same command.
- **A console script that loads no 2B code** sends on Frappe's channel. The 2B service checks these messages like all others. Only together with Frappe's own service and a broken rule would they go out unchecked; readiness reports that service.
- **A site without 2B** on the same bench (control site `vanilla`) receives no live messages from this service.
- **If the websocket service is down,** the web server of the dev stack (nginx) does not start again after a restart, because it looks for the name of the service. Older than this fix, not changed.
