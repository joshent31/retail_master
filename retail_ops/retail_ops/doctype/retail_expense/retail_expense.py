"""A paid operating expense, not a GST purchase invoice or a stock movement."""
from uuid import uuid4

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate

from retail_ops.utils import assert_branch_access, get_branch, money


class RetailExpense(Document):
    def validate(self):
        assert_branch_access(self.branch)
        get_branch(self.branch)
        self.expense_date = getdate(self.expense_date)
        self.request_id = self.request_id or str(uuid4())
        self.amount = money(self.amount)
        self.payee = (self.payee or "").strip()
        if not self.payee or self.amount <= 0:
            frappe.throw(_("Enter a payee and an expense amount greater than zero"))
        if self.mode not in ("Cash", "Bank", "UPI", "Card"):
            frappe.throw(_("Invalid expense payment mode"))
