"""Rebuild G56 archive rows from MariaDB server_audit trigger INSERT lines; check against row/seal hashes. Read-only."""
import hashlib, json, re, sys
LOG = sys.argv[1]

def unaudit(s):
    # server_audit escapes the statement: \' -> ', \\ -> \, \n -> newline, \t -> tab, \r
    out, i = [], 0
    while i < len(s):
        c = s[i]
        if c == '\\' and i + 1 < len(s):
            n = s[i+1]; out.append({'n': '\n', 't': '\t', 'r': '\r', '0': '\0'}.get(n, n)); i += 2
        else:
            out.append(c); i += 1
    return ''.join(out)

def sql_lit(s):
    # MariaDB string literal escapes
    out, i = [], 0
    while i < len(s):
        c = s[i]
        if c == '\\' and i + 1 < len(s):
            n = s[i+1]; out.append({'n': '\n', 't': '\t', 'r': '\r', '0': '\0', 'Z': '\x1a', 'b': '\b'}.get(n, n)); i += 2
        elif c == "'" and s[i:i+2] == "''":
            out.append("'"); i += 2
        else:
            out.append(c); i += 1
    return ''.join(out)

NC = re.compile(r"NAME_CONST\('(v_\w+)',(?:_utf8mb4'((?:[^'\\]|\\.|'')*)' COLLATE '[\w]+'|(\d+)|NULL)\)", re.S)
rows = []
for line in open(LOG, encoding='utf-8', errors='strict'):
    if "QUERY,_727c5b910106a5c0,'insert into `twob_g56_archive`" not in line:
        continue
    ts = line[:17]
    stmt = unaudit(line.split(",QUERY,_727c5b910106a5c0,'", 1)[1].rsplit("',", 1)[0])
    v = {}
    for m in NC.finditer(stmt):
        v[m.group(1)] = sql_lit(m.group(2)) if m.group(2) is not None else (m.group(3) if m.group(3) is not None else None)
    old = json.loads(v['v_old'])
    rec = dict(src=v['v_src'], op=v['v_op'], row_name=v['v_name'], voucher_type=old.get('voucher_type'),
               voucher_no=old.get('voucher_no'), company=old.get('company'), run=None, taken_at=v['v_at'],
               db_user=v['v_user'], conn=v['v_conn'], trg_version=v['v_version'], old_row=v['v_old'], new_row=v.get('v_new'))
    rec['logged_at_utc'] = ts
    rows.append(rec)

HASHED = ("src", "op", "row_name", "voucher_type", "voucher_no", "company", "run", "taken_at", "db_user", "conn",
          "trg_version", "old_row", "new_row")
def row_hash(r):
    return hashlib.sha256('\n'.join('' if r[k] is None else str(r[k]) for k in HASHED).encode()).hexdigest()
for r in rows:
    r['row_hash'] = row_hash(r)
json.dump(rows, open(sys.argv[2], 'w'), indent=1)
print(len(rows), 'logged inserts parsed')
