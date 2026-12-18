"""G55 inside the bench: direct SQL, the ORM as Administrator, missing triggers, a damaged chain, and
who reads the history of a renamed document."""

from contextlib import contextmanager
from unittest.mock import patch

import frappe
from frappe.model.rename_doc import get_link_fields, rename_doc
from frappe.tests import IntegrationTestCase

from twob_core import audit, readiness
from twob_core.approvals.engine import log_event
from twob_core.audit import LOG
from twob_core.tests.test_bypass import COMPANY, _payment
from twob_core.tests.test_company_scope import make_user

OTHER = "2B Second Co"


@contextmanager
def database_administrator():
	"""Somebody with the rights of the database owner removes the triggers. Everything done inside is
	rolled back before they are put back (creating a trigger ends the transaction)."""
	for name in audit.TRIGGERS:
		frappe.db.sql_ddl(f"drop trigger if exists `{name}`")
	try:
		yield
	finally:
		frappe.db.rollback()
		audit.protect()


def rows(*names):
	return frappe.db.sql(f"select * from `tab{LOG}` where name in %s order by name", (names,))


class TestAuditImmutability(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		if gaps := audit.protection_gaps():  # before a test puts them back
			raise AssertionError(f"install and migrate must leave the triggers in place: {gaps}")

	def setUp(self):
		frappe.set_user("Administrator")

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def entry(self, doctype="User", name="Administrator"):
		return log_event("Config Changed", (doctype, name), comment="g55").name

	def test_frappe_finds_no_link_in_an_entry(self):
		for doctype in ("User", "DocType"):
			self.assertNotIn(LOG, [f["parent"] for f in get_link_fields(doctype)])
		self.assertFalse([f for f in frappe.get_meta(LOG).fields if f.fieldtype == "Dynamic Link"])

	def test_every_way_to_write_is_refused(self):
		name = self.entry()
		before = rows(name)
		t = frappe.qb.DocType(LOG)
		doc = frappe.get_doc(LOG, name)
		ways = {
			"sql update": lambda: frappe.db.sql(f"update `tab{LOG}` set comment='x' where name=%s", name),
			"sql delete": lambda: frappe.db.sql(f"delete from `tab{LOG}` where name=%s", name),
			"sql replace": lambda: frappe.db.sql(f"replace into `tab{LOG}` (name, comment) values (%s, 'x')", name),
			"set_value": lambda: frappe.db.set_value(LOG, name, "reference_name", "x"),
			"db_set": lambda: doc.db_set("user", "x"),
			"db_update": lambda: doc.db_update(),
			"query builder": lambda: frappe.qb.update(t).set(t.entry_hash, "x").where(t.name == name).run(),
			"db.delete": lambda: frappe.db.delete(LOG, {"name": name}),
			"bulk_update": lambda: frappe.db.bulk_update(LOG, {name: {"comment": "x"}}),
			"delete_doc": lambda: frappe.delete_doc(LOG, name, force=True, ignore_permissions=True, ignore_on_trash=True),
			"rename the entry": lambda: rename_doc(LOG, name, "APL-2020-000001", force=True, ignore_permissions=True),
			"same values": lambda: frappe.db.sql(f"update `tab{LOG}` set comment=concat(comment, '') where name=%s", name),
		}
		for way, write in ways.items():
			frappe.db.savepoint("g55")
			with self.subTest(way), self.assertRaises(Exception) as refused:
				write()
			self.assertIn("never changed or deleted", str(refused.exception), way)
			frappe.db.rollback(save_point="g55")
			self.assertEqual(rows(name), before, way)

	def test_protection_is_watched_and_comes_back_with_migrate(self):
		self.assertEqual(audit.protection_gaps(), [])
		with database_administrator():
			self.assertEqual(len(audit.protection_gaps()), 2)
			self.assertEqual(len([p for p in readiness.problems() if "audit trail" in p]), 2)
			with patch.object(frappe.db, "commit"):
				audit.record_damage()
			self.assertIn("does not refuse UPDATE", frappe.get_last_doc(LOG).comment)
		self.assertEqual(audit.protection_gaps(), [])
		frappe.db.sql_ddl(f"create or replace trigger `twob_log_no_update` before update on `tab{LOG}` for each row set new.comment = new.comment")
		self.assertEqual(len(audit.protection_gaps()), 1)  # a trigger of the same name that does nothing
		audit.protect()
		self.assertEqual(audit.protection_gaps(), [])
		with patch.object(frappe.db, "sql_ddl", side_effect=AssertionError("nothing to do")):
			audit.protect()

	def test_a_damaged_chain_is_an_event_of_its_own_and_is_not_repaired(self):
		names = [self.entry() for _ in range(3)]
		frappe.db.commit()  # removing the triggers ends the transaction anyway
		events = lambda: frappe.get_all(LOG, {"action": audit.DAMAGED}, ["name", "comment", "reference_name"], order_by="creation")  # noqa: E731
		with database_administrator(), patch.object(frappe.db, "commit"):
			frappe.db.sql(f"update `tab{LOG}` set user='somebody else' where name=%s", names[1])
			damaged, before = rows(*names), len(events())
			audit.record_damage()
			audit.record_damage()  # the same state is written once
			self.assertEqual(len(events()), before + 1)
			self.assertIn(f"{names[1]}: entry content changed", events()[-1].comment)
			self.assertEqual(rows(*names), damaged)
			frappe.db.sql(f"delete from `tab{LOG}` where name=%s", names[0])
			audit.daily_verify()  # the daily job does the same
			self.assertEqual(len(events()), before + 2)
		self.assertNotIn("somebody else", str(rows(*names)))

	def test_the_chain_is_never_built_again(self):
		"""Building it again after a change would hide the change."""
		name = self.entry()
		frappe.db.commit()
		with database_administrator():
			frappe.db.sql(f"update `tab{LOG}` set comment='tampered' where name=%s", name)
			before = frappe.db.sql(f"select name, prev_hash, entry_hash from `tab{LOG}` order by name")
			audit.rebuild_chain_for_legacy_rows()
			self.assertEqual(frappe.db.sql(f"select name, prev_hash, entry_hash from `tab{LOG}` order by name"), before)
			self.assertIn(name, [p["entry"] for p in audit._verify()[1]])

	def test_a_renaming_is_recorded_after_it_is_saved_and_never_lost_silently(self):
		dt, name = "Payment Entry", _payment().name
		self.entry(dt, name)
		count = lambda: frappe.db.count(LOG, {"action": "Renamed", "reference_name": "G55-AFTER"})  # noqa: E731
		rename_doc(dt, name, "G55-AFTER", force=True, ignore_permissions=True, show_alert=False)
		self.assertEqual(count(), 0)  # nothing of the trail is locked during the renaming
		with patch.object(frappe.db, "commit"):
			frappe.db.after_commit.run()
		self.assertEqual(count(), 1)
		rename_doc(dt, "G55-AFTER", "G55-LOST", force=True, ignore_permissions=True, show_alert=False)
		errors = frappe.db.count("Error Log", {"method": "2B audit trail: a renaming was not recorded"})
		with patch("twob_core.approvals.engine.log_event", side_effect=frappe.QueryDeadlockError), patch.object(frappe.db, "commit"):
			frappe.db.after_commit.run()
		self.assertEqual(frappe.db.count("Error Log", {"method": "2B audit trail: a renaming was not recorded"}), errors + 1)

	def visible(self, user, names):
		frappe.set_user(user)
		try:
			listed = set(frappe.get_list(LOG, {"name": ["in", names]}, pluck="name", limit=0))
			self.assertEqual(listed, {n for n in names if frappe.has_permission(LOG, "read", doc=n)}, user)
		finally:
			frappe.set_user("Administrator")
		return listed

	def test_history_follows_the_document_and_not_the_name(self):
		"""A document of company 1 is renamed twice; its first name is then used in company 2."""
		one = make_user("g55.one@policy.test", ["2B Auditor"], [COMPANY])
		two = make_user("g55.two@policy.test", ["2B Auditor"], [OTHER])
		first, dt = _payment().name, "Payment Entry"
		old = self.entry(dt, first)
		for a, b in ((first, "G55-SECOND"), ("G55-SECOND", "G55-THIRD")):
			rename_doc(dt, a, b, force=True, ignore_permissions=True, show_alert=False)
			with patch.object(frappe.db, "commit"):  # the entry is written after the renaming is saved; here without saving
				frappe.db.after_commit.run()
		middle = frappe.get_all(LOG, {"action": "Renamed", "reference_name": "G55-SECOND"}, pluck="name")[0]
		self.assertEqual(frappe.db.get_value(LOG, middle, "comment"), first)
		self.assertEqual(self.visible(one, [old, middle]), {old, middle})
		self.assertEqual(self.visible(two, [old, middle]), set())
		again = _payment().name
		frappe.db.sql("update `tabPayment Entry` set name=%s, company=%s where name=%s", (first, OTHER, again))
		new = self.entry(dt, first)
		self.assertEqual(self.visible(one, [old, middle, new]), {old, middle})
		self.assertEqual(self.visible(two, [old, middle, new]), {new})
