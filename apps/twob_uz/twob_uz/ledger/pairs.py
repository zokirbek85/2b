"""Which debit account stands against which credit account (корреспонденция).

ERPNext keeps no correspondence; its `against` field is a text for people. The accounts are therefore taken
from the rows of one document:

1. One debit account or one credit account: every amount of the other side stands against it. Exact.
2. Several debit and several credit accounts: a document may hold separate operations (revenue and cost of
   sales of one invoice). `against` is used only to split the rows into groups, and only when every group is
   balanced on its own; each group is then judged by rule 1.
3. Anything else has no single answer (with two or more accounts on both sides there are always several
   possible divisions). The amount is reported as not determined. It is never divided by proportion.
"""

from collections import defaultdict

from twob_uz.ledger.source import ZERO, is_reversal

DIRECT, SPLIT, OPEN = "direct", "split", "open"


def batches(rows):
	"""Rows of one document posted together; the reversal of a document is a batch of its own."""
	out = defaultdict(list)
	for r in rows:
		if r.debit or r.credit:
			out[(r.voucher_type, r.voucher_no, r.posting_date, is_reversal(r))].append(r)
	return out


def _sides(rows):
	debit, credit = defaultdict(lambda: ZERO), defaultdict(lambda: ZERO)
	for r in rows:
		if r.debit:
			debit[r.account] += r.debit
		if r.credit:
			credit[r.account] += r.credit
	return debit, credit


def _balanced(rows):
	return sum((r.debit for r in rows), ZERO) == sum((r.credit for r in rows), ZERO)


def _single(rows):
	debit, credit = _sides(rows)
	return _balanced(rows) and (len(debit) == 1 or len(credit) == 1)


def _split(rows):
	"""Groups of rows that name each other in `against`."""
	root = list(range(len(rows)))

	def find(i):
		while root[i] != i:
			root[i] = root[root[i]]
			i = root[i]
		return i

	names = defaultdict(list)
	for i, r in enumerate(rows):
		names[r.account].append(i)
		if r.party:
			names[r.party].append(i)
	for i, r in enumerate(rows):
		text = r.against or ""
		for token in {text.strip(), *(t.strip() for t in text.split(","))}:
			for j in names.get(token, ()):
				if bool(r.debit) != bool(rows[j].debit):
					root[find(i)] = find(j)
	out = defaultdict(list)
	for i, r in enumerate(rows):
		out[find(i)].append(r)
	return list(out.values())


def groups(rows):
	"""[(basis, rows)] of one batch."""
	if _single(rows):
		return [(DIRECT, rows)]
	parts = _split(rows)
	if len(parts) > 1 and all(_balanced(p) for p in parts):
		return [(SPLIT if _single(p) else OPEN, p) for p in parts]
	return [(OPEN, rows)]


def entries(basis, rows):
	"""[(debit account, credit account, amount)]; the unknown side of a not determined amount is None."""
	debit, credit = _sides(rows)
	if basis == OPEN:
		return [(d, None, a) for d, a in debit.items()] + [(None, c, a) for c, a in credit.items()]
	if len(debit) == 1:
		d = next(iter(debit))
		return [(d, c, a) for c, a in credit.items()]
	c = next(iter(credit))
	return [(d, c, a) for d, a in debit.items()]
