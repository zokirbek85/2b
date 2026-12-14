# A6: off-server audit shipping and checkpoints (technical design, not implemented)

Status: **design only** (PO decision D22, 2026-12-12).

> **Update 2026-12-12 (D23):** implemented locally, with the differences listed in
> [a6-local-implementation.md](../security/a6-local-implementation.md) §3: a Python shipper instead of Vector, and a
> separate signer service that refuses head regression. Retention now follows the PO's categories (§4 there).
- No infrastructure has been bought and no paid service is used.
- **Production storage (a separate host or write-once storage) is pending D8 approval.**

Inputs:
- [A5 benchmark](../security/a5-db-audit-benchmark.md): volume, coverage and superuser findings.
- [A5 dev rollout](../security/a5-dev-rollout.md).
- Gaps G5, G24 and G33.

## 1. Problem

A5 writes every DB change to a file on the DB server, and the application keeps a hash-chained audit trail (TwoB Approval Log) in the same database. The A5 tests showed that everything that protects these records lives on the host it is meant to protect:

- **The DB superuser can blind the audit.** Root can turn the audit off, redirect it or exclude itself, even with `FORCE_PLUS_PERMANENT`. Changing `server_audit_events` leaves no trace at all.
- **Anyone with OS or container access** can truncate or edit the audit file.
- **The superuser can rewrite the application chain.** A DB superuser can rewrite the whole TwoB Approval Log chain consistently (G24).
- **Rotation drops old files silently.** It deletes the oldest file without a trace: after about 9 days on a medium site.

A6 must make these actions **detectable by someone who does not control the DB host**, within a bounded time.

## 2. Goals and non-goals

**Goals:**
1. Every audit line leaves the DB host within seconds, and is kept in a store the DB host cannot rewrite.
2. A gap in the audit stream is detected and alerted within minutes. The causes include logging switched off, an events change, a redirect, a stopped shipper or a full disk.
3. A rewrite of the application chain (G24) is detected against an off-server checkpoint.
4. The retained records can be verified end to end (hash chain plus signed checkpoints), and can be restored.

**Non-goals:**
- Preventing a host root from doing harm in real time. A6 provides detection and evidence, not prevention.
- Recording SELECT statements, which D21 excludes.

## 3. Threat model

| Actor | Can do | Detected by | Residual risk |
|---|---|---|---|
| Compromised application (web code, application DB user) | Writes through the application DB user | A5 logs every write. It cannot touch the audit configuration (tested). | None new |
| DB superuser (root in MariaDB) | Turn the audit off or redirect it; exclude users; change events; rewrite tables | **Heartbeat gap** (§5.3); configuration drift seen by the external checker; chain head differs from the checkpoint (§5.2) | Actions between the last shipped line and the detection, at most about 2 minutes |
| Host or container root | Same as root, plus editing or truncating the local file and stopping the shipper | Shipped copies are already off the host; heartbeat or shipper silence raises an alert | Lines written and deleted before shipping, a window of seconds |
| Network attacker | Drop or alter traffic in transit | mTLS; sequence numbers and the heartbeat reveal drops | Denial of service, which shows up as an alert |
| Collector (vault) administrator | Edit stored segments | Segment hash chain plus checkpoints signed and also sent to a second place (§5.2); dual control on the vault | Collusion of the vault admin and the DB root |
| Insider who is both DB root and vault admin | Everything | Not covered by technology | **Organisational control: two different people (D18 spirit)** |

## 4. Architecture

```
 DB host / container                          | trust boundary |      Audit vault (separate host)
 ------------------------------------------   |                |   ------------------------------------
 MariaDB server_audit ─► server_audit.log(.N)  |                |   collector (append-only HTTP/TLS)
        ▲                     │ tail           |                |     ├─ segment store (raw, gzip)
 heartbeat job (INSERT seq)   ▼                |   mTLS push    |     ├─ segment hash chain + signed checkpoints
                         shipper (Vector) ─────┼────────────────┼──►  ├─ chain-head checkpoints (G24)
                          disk buffer          |                |     ├─ gap / lag / drift detector ─► alerts
 2B app: hourly chain-head export ─────────────┼────────────────┼──►  └─ daily verification report
                                               |                |   external config checker (pull, read-only DB account)
```

### 4.1 Shipping

- **Source:** the A5 audit file with its rotated files. The plugin's syslog output was rejected: syslog transports usually limit message size to 1–8 KB, which conflicts with the 65,535-byte query limit, and some lose lines silently.
- **Shipper: Vector** (open source, MPL-2.0, no licence cost):
  - follows the file across rotation by fingerprint;
  - keeps a checkpoint of the read position;
  - has a **disk buffer**, so lines survive a vault outage;
  - pushes over HTTPS with mutual TLS.
  - Fluent Bit (Apache-2.0) is an equivalent alternative.
- **Transport guarantee:** at-least-once. The collector removes duplicates by (file fingerprint, byte offset).
- **Expected lag:** under 5 s. Buffer sizing must cover a 24 h vault outage: medium site ≈ 110 MB, large ≈ 520 MB.

### 4.2 Collector / audit vault

- **Append-only API.** The shipper's credential can only append. There is no update or delete endpoint.
- **Segments.** Lines are cut into segments every 5 minutes or every 10 MB, whichever comes first. Each segment is stored compressed. A5 measured 17× compression on the bench mix; plan for at least 8×.
- **Segment hash chain:**
  - `h_n = SHA-256(h_{n-1} ‖ segment_n bytes ‖ metadata)`, where the metadata is the host, the file fingerprint, the byte range, the line count and the first and last timestamps.
  - Every hour, a **checkpoint** `{n, h_n, time}` is signed with an Ed25519 key that exists only on the vault.
  - The checkpoint is also sent to a second destination, for example the mailbox of the security officer or a write-once object bucket later on (D8). That way a vault admin cannot silently rebuild the chain.
- **Storage:** a separate volume. In production it should be on write-once storage (pending D8).

## 5. Detection

### 5.1 Delivery failure

| Signal | Threshold (proposal) | Alert |
|---|---|---|
| No line received from a DB host | 2 min (the heartbeat guarantees at least one line per minute) | **critical**: "audit silence" |
| Shipper lag (source offset minus acknowledged offset) | > 5 min or > 50 MB | high |
| Shipper disk buffer use | > 50 % | high |
| Rotation about to discard a file that has not been shipped | any | critical |
| Vault disk free | < 20 % | high |
| Certificate expiry | < 14 days | medium |

### 5.2 Tamper detection

- **Heartbeat with a sequence number.**
  - A dedicated DB account, `twob_heartbeat`, may only `INSERT` into one table. Every 60 s it runs `INSERT INTO twob_audit_heartbeat(seq, ts) VALUES (…)`.
  - Because this is DML, the line disappears if anyone turns logging off, changes `server_audit_events`, redirects the file or excludes the heartbeat user. **This makes the silent events change from A5 §6 detectable.**
  - The collector expects consecutive `seq` values. A gap or a repeated value raises an alert.
- **External configuration checker.**
  - From the vault side, every 5 minutes, using a read-only account.
  - Checks the same items as `twob_core.db_audit`, plus root host restrictions.
  - Unlike the in-database monitor, root cannot silence it.
- **File continuity.** The shipper reports truncation, which shows as the file fingerprint or offset going backwards, as a tamper event.
- **Application chain checkpoint (closes G24):**
  - Hourly, the vault **pulls** `{last entry name, entry_hash, entry count}` of the TwoB Approval Log through a read-only API token. Pulling means a compromised application cannot push a fake history.
  - The values must grow monotonically. Every stored checkpoint must still be present in the chain with the same hash.
  - A consistent rewrite of the whole chain by a DB superuser therefore fails against the oldest checkpoint it changes.
- **Daily verification report:**
  - the vault re-verifies its segment chain and the signatures;
  - it re-checks the application chain against all checkpoints;
  - it counts heartbeat gaps;
  - the report goes to the security officer.

### 5.3 Response

Every critical alert opens an incident. It has an owner who is **not** the DB administrator (two persons). The vault keeps the evidence that was received before the incident.

## 6. Retention and recovery

- **Retention period:** must be set by the legal and accounting review, based on statutory record keeping for the pilots' documents. It is not decided here. The design supports years.
- **Storage estimate** from the A5 measurements, for one site:

| Site | Raw per year | Stored (gzip, about 8×) | 5 years stored |
|---|---|---|---|
| Small pilot | ≈ 9 GB | ≈ 1.2 GB | ≈ 6 GB |
| Medium | ≈ 41 GB | ≈ 5 GB | ≈ 26 GB |
| Large | ≈ 190 GB | ≈ 24 GB | ≈ 120 GB |

- **Second copy:** a daily copy of the segment store and checkpoints to a second location, also pending D8.
- **Recovery:**
  1. Restore the segments from the second copy.
  2. Re-verify the hash chain and the checkpoint signatures.
  3. Compare the restored data with the checkpoints held at the second destination.

  A segment that cannot be verified is reported, never silently accepted.
- **Recovery of the DB host** is independent: the shipped log survives the loss of the DB host.

## 7. Security boundaries

- **Separate trust domain.** The vault runs on a different host, with different credentials. Its administrator is not the DB or application administrator.
- **Network:** only the shipper pushes, to one port, with mTLS. The vault initiates read-only pulls (chain head, configuration check). No other path exists from the DB host to the vault.
- **Secrets:**
  - the signing key is generated on the vault and never leaves it;
  - shipper client certificates are issued per host and can be revoked;
  - no secret is stored in git.
- **The vault never receives SELECT data or business documents.** It receives only audit lines, which do contain the statement text, including values written. Access to the vault is therefore restricted like access to the database itself.

## 8. Local development plan (free, no purchase)

| Step | Content | Effort |
|---|---|---|
| 1 | `deploy/audit-vault/`: a vault container (small Python collector, own network and volume) and a Vector sidecar for the dev DB | 1 day |
| 2 | Segment chain, signed hourly checkpoints, daily verification | 1 day |
| 3 | `twob_heartbeat` account and job; gap detection; external configuration checker | 0.5 day |
| 4 | Pull of the application chain head; G24 checks | 0.5 day |
| 5 | Tests: logging OFF, events change, redirect, file truncation, shipper stop, vault outage with buffer replay, chain rewrite. Each must raise the expected alert. | 1 day |
| | **Total** | **about 4 days** |

**Local limitation:** on one laptop, the "separate host" is only a separate container. Development proves the mechanism. The trust separation exists only with a real second host.

## 9. Operational requirements (production, for the D8 request)

- **Vault host:** 2 vCPU, 4 GB RAM. Disk per §6: for 3 medium sites over 5 years, about 80 GB stored plus headroom.
- **Write-once / object storage** for checkpoints and the second copy.
- **Per DB host:** Vector uses about 50–100 MB RAM and under 2 % of one core at the A5 rates, plus its buffer disk.
- **People:** a security officer receives the daily report and critical alerts. The vault administrator is a different person from the DB administrator.

## 10. Decisions needed

1. **Approve the local A6 implementation** (§8, about 4 days, free).
2. **Retention period**, through the legal and accounting review.
3. **Production vault and write-once storage:** a D8 request, once the pilot hosting is chosen.
4. **Organisational rule:** the vault administrator is never the DB or host administrator.
