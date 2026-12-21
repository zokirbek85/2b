"""The three C2 reports, computed from one Scope: trial balance (ОСВ), account card, correspondence sheet
(шахматка), and the entries behind one cell of the sheet."""

from collections import defaultdict

import frappe
from frappe import _

from twob_uz.ledger import pairs
from twob_uz.ledger.source import ZERO, Scope, enabled, is_reversal

COLUMNS = ("opening_debit", "opening_credit", "debit", "credit", "closing_debit", "closing_credit")


def money(label, fieldname, width=128):
	return {"fieldname": fieldname, "label": label, "fieldtype": "Currency", "options": "currency", "width": width, "align": "right"}


def card(label, value, currency=None, indicator="Blue"):
	return {"label": label, "value": float(value) if currency else value, "datatype": "Currency" if currency else "Data",
	        "currency": currency, "indicator": indicator}


# ------------------------------------------------------------------------------------------ ОСВ

def _spread(balances, separate):
	"""Signed balances of the counterparties of one account -> (debit balance, credit balance)."""
	if not separate:
		balances = [sum(balances, ZERO)]
	return sum((b for b in balances if b > 0), ZERO), sum((-b for b in balances if b < 0), ZERO)


def trial_balance(scope):
	"""{account: {column: Decimal}, ...} for accounts with entries, their counterparties, and the cancelled pairs."""
	separate = enabled(scope.f.separate_parties)
	before = scope.sums(scope.conditions() + [["posting_date", "<", scope.start]])
	inside = scope.sums(scope.conditions() + scope.period())
	cancelled = scope.cancelled_pairs()
	for r in cancelled.values():
		total = inside[(r.account, r.party_type or "", r.party or "")]
		total[0] -= r.debit
		total[1] -= r.credit

	parties = defaultdict(dict)
	for key in {*before, *inside}:
		account, party_type, party = key
		opening = before[key][0] - before[key][1] if key in before else ZERO
		debit, credit = inside[key] if key in inside else (ZERO, ZERO)
		if opening or debit or credit:
			parties[account][(party_type, party)] = (opening, debit, credit)

	wanted = scope.in_range(scope.f.from_account, scope.f.to_account)
	accounts = {}
	for account, lines in parties.items():
		if account not in scope.accounts or not wanted(account):
			continue
		od, oc = _spread([o for o, d, c in lines.values()], separate)
		cd, cc = _spread([o + d - c for o, d, c in lines.values()], separate)
		accounts[account] = dict(zip(COLUMNS, (od, oc, sum((d for o, d, c in lines.values()), ZERO),
		                                       sum((c for o, d, c in lines.values()), ZERO), cd, cc), strict=True))
	return accounts, parties, cancelled


def trial_balance_report(filters):
	scope = Scope(filters)
	accounts, parties, cancelled = trial_balance(scope)
	total = {c: sum((a[c] for a in accounts.values()), ZERO) for c in COLUMNS}
	data = []

	def line(values, **extra):
		return {**extra, **{c: float(values[c]) for c in COLUMNS}, "currency": scope.currency}

	def walk(name, indent):
		a = scope.accounts[name]
		if not a.is_group:
			if name not in accounts:
				return None
			data.append(line(accounts[name], account=name, account_number=a.account_number, account_name=a.account_name, indent=indent, is_group=0))
			if enabled(scope.f.show_parties, 0):
				for (ptype, party), (o, d, c) in sorted(parties[name].items()):
					if party:
						od, oc = _spread([o], True)
						cd, cc = _spread([o + d - c], True)
						data.append(line(dict(zip(COLUMNS, (od, oc, d, c, cd, cc), strict=True)), account=name, account_name=party, party=party,
						                 party_type=ptype, indent=indent + 1, is_party=1))
			return accounts[name]
		show = enabled(scope.f.show_groups)
		at = len(data)
		subs = [s for s in (walk(n, indent + 1 if show else indent) for n in scope.children.get(name, [])) if s]
		if not subs:
			return None
		values = {c: sum((s[c] for s in subs), ZERO) for c in COLUMNS}
		if show:
			data.insert(at, line(values, account=name, account_number=a.account_number, account_name=a.account_name, indent=indent, is_group=1))
		return values

	for name in scope.children[None]:
		walk(name, 0)
	if data:
		data.append(line(total, account_name=_("Total"), indent=0, is_total=1))

	columns = [
		{"fieldname": "account", "label": _("Account"), "fieldtype": "Link", "options": "Account", "width": 230},
		{"fieldname": "account_name", "label": _("Account Name"), "fieldtype": "Data", "width": 150},
		money(_("Opening (Dr)"), "opening_debit"), money(_("Opening (Cr)"), "opening_credit"),
		money(_("Turnover (Dr)"), "debit"), money(_("Turnover (Cr)"), "credit"),
		money(_("Closing (Dr)"), "closing_debit"), money(_("Closing (Cr)"), "closing_credit"),
	]
	return columns, data, note(scope, cancelled), None, control(scope, total) if data else None


def control(scope, total):
	"""Debit must equal credit, to the tiyin. Meaningful only for the whole ledger of the company."""
	if scope.filtered():
		return [card(_("Debit = credit"), _("Not checked: only a part of the ledger is shown"), indicator="Grey")]
	out = []
	for label, d, c in ((_("Opening balance"), "opening_debit", "opening_credit"), (_("Turnover"), "debit", "credit"),
	                    (_("Closing balance"), "closing_debit", "closing_credit")):
		diff = total[d] - total[c]
		out.append(card(f"{label}: {_('debit = credit')}", total[d], scope.currency, "Green") if not diff
		           else card(f"{label}: {_('difference')}", diff, scope.currency, "Red"))
	return out


def note(scope, cancelled):
	documents = {(r.voucher_type, r.voucher_no) for r in cancelled.values()}
	if documents:
		return _("Cancelled within the period and left out of the turnover: {0} documents.").format(len(documents))


# --------------------------------------------------------------------------------- account card

def account_card(scope):
	"""(opening balance, rows, cancelled pairs) of the chosen account; the balance is debit minus credit."""
	if not scope.f.account:
		frappe.throw(_("Select an account."))
	leaves = scope.leaves(scope.known(scope.f.account).name) or [""]
	conds = scope.conditions() + [["account", "in", leaves]]
	before = scope.sums([*conds, ["posting_date", "<", scope.start]])
	opening = sum((d - c for d, c in before.values()), ZERO)
	cancelled = scope.cancelled_pairs()
	rows = scope.rows(conds + scope.period())
	return opening, rows, {n: r for n, r in cancelled.items() if r.account in leaves}


def _against(scope, rows):
	"""row name -> (accounts on the other side, counterparty of the operation), from the complete documents."""
	hidden = scope.cancelled_pairs(narrow=False)
	mine, out = {r.name for r in rows}, {}
	whole = Scope({"company": scope.company, "from_date": scope.start, "to_date": scope.end}) if scope.f.currency else scope
	documents = whole.of_vouchers([r.voucher_no for r in rows], whole.conditions(narrow=False) + whole.period())
	for batch in pairs.batches(r for r in documents if r.name not in hidden).values():
		for basis, group in pairs.groups(batch):
			debit = sorted({r.account for r in group if r.debit}, key=scope.label)
			credit = sorted({r.account for r in group if r.credit}, key=scope.label)
			parties = "; ".join(sorted({r.party for r in group if r.party})) if basis != pairs.OPEN else ""
			for r in group:
				if r.name in mine:
					other = _("Not determined") if basis == pairs.OPEN else "; ".join(scope.label(a) for a in (credit if r.debit else debit))
					out[r.name] = other, parties
	return out


def account_card_report(filters):
	scope = Scope(filters)
	opening, rows, cancelled = account_card(scope)
	against = _against(scope, [r for r in rows if r.name not in cancelled])
	balance, debit, credit = opening, ZERO, ZERO

	def side(value):
		return {"balance": float(abs(value)), "side": _("Dr") if value > 0 else _("Cr") if value < 0 else "", "currency": scope.currency}

	data = [{"posting_date": scope.start, "remarks": _("Opening balance"), "is_total": 1, **side(opening)}]
	for r in rows:
		off = r.name in cancelled
		if off and not enabled(scope.f.show_cancelled, 0):
			continue
		if not off:
			balance += r.debit - r.credit
			debit += r.debit
			credit += r.credit
		state = _("Cancelled in the period, not counted") if off else _("Reversal of an earlier period") if is_reversal(r) else ""
		other, parties = against.get(r.name, ("", ""))
		data.append({"posting_date": r.posting_date, "voucher_type": r.voucher_type, "voucher_no": r.voucher_no, "account": r.account,
		             "party_type": r.party_type, "party": r.party or parties, "against": other, "remarks": r.remarks, "state": state,
		             "debit": float(r.debit), "credit": float(r.credit), "is_off": int(off), **side(balance)})
	data.append({"posting_date": scope.end, "remarks": _("Turnover and closing balance"), "is_total": 1, "debit": float(debit),
	             "credit": float(credit), **side(balance)})
	columns = [
		{"fieldname": "posting_date", "label": _("Date"), "fieldtype": "Date", "width": 108},
		{"fieldname": "voucher_type", "label": _("Document Type"), "fieldtype": "Data", "width": 115},
		{"fieldname": "voucher_no", "label": _("Document No"), "fieldtype": "Dynamic Link", "options": "voucher_type", "width": 165},
		{"fieldname": "party", "label": _("Counterparty"), "fieldtype": "Data", "align": "left", "width": 135},
		{"fieldname": "against", "label": _("Corresponding account"), "fieldtype": "Data", "width": 150},
		{"fieldname": "remarks", "label": _("Remarks"), "fieldtype": "Data", "width": 110},
		money(_("Debit"), "debit"), money(_("Credit"), "credit"), money(_("Balance"), "balance"),
		{"fieldname": "side", "label": _("Dr/Cr"), "fieldtype": "Data", "width": 60},
		{"fieldname": "state", "label": _("Note"), "fieldtype": "Data", "width": 200},
	]
	if scope.accounts[scope.f.account].is_group:
		columns.insert(3, {"fieldname": "account", "label": _("Account"), "fieldtype": "Link", "options": "Account", "width": 200})

	def signed(label, value):
		return card(f"{label} ({_('Dr') if value > 0 else _('Cr')})" if value else label, abs(value), scope.currency)

	summary = [signed(_("Opening balance"), opening), card(_("Turnover (Dr)"), debit, scope.currency),
	           card(_("Turnover (Cr)"), credit, scope.currency), signed(_("Closing balance"), balance)]
	return columns, data, note(scope, cancelled), None, summary


# ------------------------------------------------------------------------------------- шахматка

def correspondence(scope):
	"""[(basis, rows)] of the whole period without the pairs cancelled in it."""
	cancelled = scope.cancelled_pairs(narrow=False)
	rows = [r for r in scope.rows(scope.conditions(narrow=False) + scope.period()) if r.name not in cancelled]
	return [g for batch in pairs.batches(rows).values() for g in pairs.groups(batch)], cancelled


def matrix(scope):
	"""{(debit account, credit account): amount}; None stands for a side that is not determined."""
	cells, share = defaultdict(lambda: ZERO), defaultdict(lambda: ZERO)
	found, cancelled = correspondence(scope)
	for basis, rows in found:
		share[basis] += sum((r.debit for r in rows), ZERO)
		for d, c, amount in pairs.entries(basis, rows):
			cells[(d, c)] += amount
	return cells, share, cancelled


def correspondence_sheet_report(filters):
	filters = {k: v for k, v in frappe._dict(filters or {}).items() if k in ("company", "from_date", "to_date", "account")}
	scope = Scope(filters)
	cells, share, cancelled = matrix(scope)
	only = set(scope.leaves(scope.known(scope.f.account).name)) if scope.f.account else None
	if only is not None:
		cells = {k: v for k, v in cells.items() if k[0] in only or k[1] in only}

	def order(names):
		return sorted((n for n in names if n), key=lambda n: scope.key(scope.accounts[n]) if n in scope.accounts else (n, n))

	debits, credits = order({d for d, c in cells}), order({c for d, c in cells})
	open_row, open_col = any(d is None for d, c in cells), any(c is None for d, c in cells)
	columns = [{"fieldname": "account", "label": _("Debit \\ Credit"), "fieldtype": "Link", "options": "Account", "width": 210},
	           {"fieldname": "account_name", "label": _("Account Name"), "fieldtype": "Data", "width": 150}]
	field = {}
	for i, c in enumerate(credits):
		field[c] = f"c{i}"
		columns.append({**money(scope.label(c), f"c{i}", 135), "credit_account": c})
	if open_col:
		field[None] = "open"
		columns.append({**money(_("Not determined"), "open", 135), "credit_account": ""})
	columns.append(money(_("Total debit"), "total", 135))

	data, bottom = [], defaultdict(lambda: ZERO)
	for d in [*debits, *([None] if open_row else [])]:
		a = scope.accounts.get(d) or frappe._dict()
		row = {"account": d, "account_name": a.account_name if d else _("Not determined"), "currency": scope.currency, "is_open": int(d is None)}
		total = ZERO
		for c in [*credits, *([None] if open_col else [])]:
			if amount := cells.get((d, c)):
				row[field[c]] = float(amount)
				total += amount
				bottom[c] += amount
		# The undetermined row only completes the credit columns; the same money is already in the
		# undetermined column of the debit accounts and must not be added to the total twice.
		if d is not None:
			row["total"] = float(total)
			bottom["total"] += total
		data.append(row)
	if data:
		data.append({"account_name": _("Total credit"), "currency": scope.currency, "is_total": 1, "total": float(bottom["total"]),
		             **{field[c]: float(bottom[c]) for c in field}})

	summary = [card(_("Turnover"), bottom["total"], scope.currency, "Green")] if data else []
	if data and only is None:
		credit = sum((v for (d, c), v in cells.items() if c), ZERO)
		if credit != bottom["total"]:
			summary.append(card(_("difference"), bottom["total"] - credit, scope.currency, "Red"))
		summary += [card(_("Exact: one account on one side"), share[pairs.DIRECT], scope.currency),
		            card(_("Exact: separate operations of one document"), share[pairs.SPLIT], scope.currency),
		            card(_("Not determined"), share[pairs.OPEN], scope.currency, "Orange" if share[pairs.OPEN] else "Green")]
	return columns, data, note(scope, cancelled), None, summary


def correspondence_entries_report(filters):
	"""The documents behind one cell of the sheet; an empty account means "not determined". Without both
	accounts: every correspondence of the period."""
	f = frappe._dict(filters or {})
	scope = Scope({k: f.get(k) for k in ("company", "from_date", "to_date")})
	debit, credit = f.debit_account or None, f.credit_account or None
	for a in (debit, credit):
		if a:
			scope.known(a)
	found, cancelled = correspondence(scope)
	data, total = [], ZERO
	for basis, rows in found:
		for d, c, amount in pairs.entries(basis, rows):
			if (d, c) == (debit, credit) or not (debit or credit):
				if d or debit or credit:  # the credit side of a not determined amount is the same money
					total += amount
				r = rows[0]
				data.append({"posting_date": r.posting_date, "voucher_type": r.voucher_type, "voucher_no": r.voucher_no,
				             "party": ", ".join(sorted({x.party for x in rows if x.party})), "debit_account": d and scope.label(d) or _("Not determined"),
				             "credit_account": c and scope.label(c) or _("Not determined"), "amount": float(amount), "currency": scope.currency,
				             "state": _("Reversal of an earlier period") if is_reversal(r) else ""})
	data.sort(key=lambda r: (r["posting_date"], r["voucher_no"]))
	if data:
		data.append({"credit_account": _("Total"), "amount": float(total), "currency": scope.currency, "is_total": 1})
	columns = [
		{"fieldname": "posting_date", "label": _("Date"), "fieldtype": "Date", "width": 120},
		{"fieldname": "voucher_type", "label": _("Document Type"), "fieldtype": "Data", "width": 140},
		{"fieldname": "voucher_no", "label": _("Document No"), "fieldtype": "Dynamic Link", "options": "voucher_type", "width": 200},
		{"fieldname": "party", "label": _("Counterparty"), "fieldtype": "Data", "align": "left", "width": 200},
		{"fieldname": "debit_account", "label": _("Debit account"), "fieldtype": "Data", "width": 220},
		{"fieldname": "credit_account", "label": _("Credit account"), "fieldtype": "Data", "width": 220},
		money(_("Amount"), "amount"),
		{"fieldname": "state", "label": _("Note"), "fieldtype": "Data", "width": 200},
	]
	return columns, data
