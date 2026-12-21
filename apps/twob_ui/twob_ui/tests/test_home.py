from unittest.mock import patch

from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, now_datetime

from twob_ui import api


class TestApprovalQueue(IntegrationTestCase):
	def queue(self, late, fresh, company="A"):
		old, now = add_days(now_datetime(), -5), now_datetime()
		return [{"request": f"R{i}", "company": company, "requested_on": old if i < late else now} for i in range(late + fresh)]

	def test_late_approvals_are_counted_in_the_whole_queue(self):
		"""The page shows six rows; the warning must count all late ones, not only those shown."""
		rows = self.queue(9, 2) + self.queue(3, 0, "B")
		with patch("twob_core.approvals.engine.get_my_pending_approvals", return_value=rows):
			got = api._approvals("A")
		self.assertEqual((got["count"], got["late"], len(got["items"])), (11, 9, 6))
		alert = [a for a in api._alerts("A", got) if "longer than 3 days" in a["text"]]
		self.assertEqual(alert[0]["args"], [9])

	def test_no_warning_without_late_approvals(self):
		with patch("twob_core.approvals.engine.get_my_pending_approvals", return_value=self.queue(0, 4)):
			got = api._approvals("A")
		self.assertFalse([a for a in api._alerts("A", got) if "longer than 3 days" in a["text"]])
