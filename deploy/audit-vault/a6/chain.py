"""Deterministic segments and the per-stream hash chain, plus full verification.

A segment is the set of lines of one source file whose start offset falls in one fixed-size bucket
[b*B, (b+1)*B). A bucket is sealed only when every byte before its end has been received contiguously
(or the file is closed at a known final size), and buckets are sealed strictly in (file order, bucket)
order. The same input therefore always produces the same segments and the same chain hashes, also when a
vault is restored from an older backup and the missing lines are replayed from the source: the
checkpoints signed before the loss verify again afterwards.

seg_hash   = H(stream, file_id, bucket, first_offset, end_offset, n, line_hash...)
chain_hash = H(prev_chain, seg_hash)            (genesis "0"*64)
line_hash  = H(stream, file_id, offset, raw line bytes)
"""

from common import canonical, now, sha256_hex

GENESIS = "0" * 64


def line_hash(stream, file_id, offset, raw: bytes) -> str:
	return sha256_hex(stream, file_id, offset, raw)


def seg_hash(stream, file_id, bucket, first_offset, end_offset, hashes) -> str:
	return sha256_hex(stream, file_id, bucket, first_offset, end_offset, len(hashes), *hashes)


def head(db, stream):
	r = db.execute("select * from segments where stream=? order by seg_no desc limit 1", (stream,)).fetchone()
	return dict(r) if r else None


def _files(db, stream):
	return [dict(r) for r in db.execute("select * from files where stream=? order by order_no", (stream,))]


def _closed(db, stream, file_id):
	r = db.execute("select final_size from closures where stream=? and file_id=?", (stream, file_id)).fetchone()
	return r[0] if r else None


def pointer(db, stream):
	"""(file, next_start) where sealing continues, or None if nothing to seal yet."""
	files = _files(db, stream)
	if not files:
		return None
	h = head(db, stream)
	if not h:
		return files[0], 0
	idx = next(i for i, f in enumerate(files) if f["file_id"] == h["file_id"])
	f, start = files[idx], h["end_offset"]
	final = _closed(db, stream, f["file_id"])
	if final is not None and start >= final:
		return (files[idx + 1], 0) if idx + 1 < len(files) else None
	return f, start


def contiguous_end(db, stream, file_id, start):
	"""Highest byte offset received without a gap, starting at `start` (a line start)."""
	end = start
	for off, length in db.execute("select offset, length from lines where stream=? and file_id=? and offset>=? "
	                              "order by offset", (stream, file_id, start)):
		if off != end:
			break
		end = off + length
	return end


def seal(db, stream, bucket_size, lock=None):
	"""Seal every complete bucket; returns the number sealed."""
	sealed = 0
	while True:
		p = pointer(db, stream)
		if not p:
			return sealed
		f, start = p
		fid = f["file_id"]
		final = _closed(db, stream, fid)
		cend = contiguous_end(db, stream, fid, start)
		bucket = start // bucket_size
		bucket_end = (bucket + 1) * bucket_size
		complete = cend >= bucket_end or (final is not None and cend >= final)
		if not complete:
			return sealed
		limit = bucket_end if cend >= bucket_end else final
		rows = db.execute("select offset, length, line_hash from lines where stream=? and file_id=? and offset>=? "
		                  "and offset<? order by offset", (stream, fid, start, limit)).fetchall()
		if not rows:  # cannot happen: `start` is always a line start and the bytes are contiguous
			return sealed
		hashes = [r["line_hash"] for r in rows]
		first, end = rows[0]["offset"], rows[-1]["offset"] + rows[-1]["length"]
		h = head(db, stream)
		prev = h["chain_hash"] if h else GENESIS
		sh = seg_hash(stream, fid, first // bucket_size, first, end, hashes)
		db.execute("insert into segments values (?,?,?,?,?,?,?,?,?,?,?)",
		           (stream, (h["seg_no"] + 1) if h else 1, fid, first // bucket_size, first, end, len(rows), sh, prev,
		            sha256_hex(prev, sh), now()))
		sealed += 1


def heads(db):
	out = {}
	for (stream,) in db.execute("select distinct stream from segments"):
		h = head(db, stream)
		out[stream] = {"seg_no": h["seg_no"], "chain_hash": h["chain_hash"]}
	return out


# --------------------------------------------------------------------------- verification


def verify(db, signer_checkpoints, verify_signature, bucket_size):
	"""Full check. signer_checkpoints: list of {seq, body, signature} from the external signer."""
	problems, stats = [], {"lines": 0, "lines_with_content": 0, "purged_lines": 0, "segments": 0, "checkpoints": 0}
	# 1. every stored line content still matches its hash
	for r in db.execute("select l.stream, l.file_id, l.offset, l.length, l.line_hash, c.content from lines l "
	                    "left join line_content c using (stream, file_id, offset)"):
		stats["lines"] += 1
		if r["content"] is None:
			stats["purged_lines"] += 1
			if not db.execute("select 1 from purged where stream=? and file_id=? and offset=?",
			                  (r["stream"], r["file_id"], r["offset"])).fetchone():
				problems.append({"problem": "line content missing without a purge record", "line": [r[0], r[1], r[2]]})
			continue
		stats["lines_with_content"] += 1
		if len(r["content"]) != r["length"] or line_hash(r["stream"], r["file_id"], r["offset"], r["content"]) != r["line_hash"]:
			problems.append({"problem": "line content does not match its hash", "line": [r[0], r[1], r[2]]})
	# 2. segments and chain, recomputed from the line hashes
	chains = {}
	for (stream,) in db.execute("select distinct stream from segments"):
		prev, by_no = GENESIS, {}
		for s in db.execute("select * from segments where stream=? order by seg_no", (stream,)):
			stats["segments"] += 1
			rows = db.execute("select line_hash from lines where stream=? and file_id=? and offset>=? and offset<? "
			                  "order by offset", (stream, s["file_id"], s["first_offset"], s["end_offset"])).fetchall()
			hashes = [x[0] for x in rows]
			if len(hashes) != s["n_lines"] or seg_hash(stream, s["file_id"], s["bucket"], s["first_offset"],
			                                            s["end_offset"], hashes) != s["seg_hash"]:
				problems.append({"problem": "segment does not match its lines", "stream": stream, "seg_no": s["seg_no"]})
			if s["prev_chain"] != prev or sha256_hex(prev, s["seg_hash"]) != s["chain_hash"]:
				problems.append({"problem": "chain broken", "stream": stream, "seg_no": s["seg_no"]})
			prev = s["chain_hash"]
			by_no[s["seg_no"]] = s["chain_hash"]
		chains[stream] = by_no
	# 3. externally signed checkpoints: signature, their own chain, and the vault chain at each head
	prev_cp = GENESIS
	for cp in signer_checkpoints:
		stats["checkpoints"] += 1
		body = cp["body"]
		if not verify_signature(canonical(body), cp["signature"]):
			problems.append({"problem": "checkpoint signature invalid", "seq": cp["seq"]})
		if body.get("prev") != prev_cp:
			problems.append({"problem": "signer checkpoint chain broken", "seq": cp["seq"]})
		prev_cp = sha256_hex(canonical(body), cp["signature"])
		for stream, hd in body.get("heads", {}).items():
			got = chains.get(stream, {}).get(hd["seg_no"])
			if got is None:
				problems.append({"problem": "vault is behind a signed checkpoint (segments missing)", "seq": cp["seq"],
				                 "stream": stream, "seg_no": hd["seg_no"]})
			elif got != hd["chain_hash"]:
				problems.append({"problem": "vault chain differs from a signed checkpoint", "seq": cp["seq"],
				                 "stream": stream, "seg_no": hd["seg_no"]})
	# 4. the vault's own copies must equal the signer's
	signer = {cp["seq"]: (canonical(cp["body"]), cp["signature"]) for cp in signer_checkpoints}
	import json
	for r in db.execute("select seq, body, signature from checkpoints"):
		mine = (canonical(json.loads(r["body"])), r["signature"])
		if r["seq"] not in signer:
			problems.append({"problem": "vault holds a checkpoint the signer does not know", "seq": r["seq"]})
		elif signer[r["seq"]] != mine:
			problems.append({"problem": "vault checkpoint copy differs from the signer", "seq": r["seq"]})
	return {"ok": not problems, "problems": problems[:200], "stats": stats}
