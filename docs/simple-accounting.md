# Simple Accounts & GST (standalone)

The retail app does not depend on ERPNext Accounting. The Accounts & GST button
is shown on `/retail-pos` after an authenticated, online permission check.

## Permissions

- Administrator, System Manager and Retail Admin: access all branches, subject
  to normal expense document permissions.
- Retail Accountant: access only explicitly assigned Retail Branches.
  Assign the role after migration; use the existing Retail Branch User Permission
  mechanism. Accountants can review reports and record/cancel paid expenses.
- Cashiers and non-admin Retail Managers cannot access the accounting endpoints.
  Product and purchase entry remains in the existing admin-only management screen.

## Record purchases

Management → Purchase receipts → New purchase receipt. Enter the actual supplier
invoice number and date. Choose purchase GST treatment: Not recorded (default,
legacy or GST information unavailable), No GST (confirmed no GST), CGST + SGST,
or IGST, using the actual supplier invoice. Enter quantity, pre-tax cost rate,
purchase GST rate and HSN per line. GST rates are not copied from selling rates.
GST-rated records require buyer and supplier GSTINs and a supplier invoice number
and date. Drafts show calculated amounts; submitting posts inventory exactly as
before. The purchase payable now includes recorded GST. Previous submitted
receipts are not rewritten or assumed to be GST-free. Historical transactions
without tax data are visibly flagged in the purchase register; reconcile these
against original supplier invoices.

For a GST purchase return, link the original receipt and enter the actual
supplier credit note number/date. Its GST treatment, GSTINs, rates and HSN must
match the original; the tax and purchase totals are deducted. This lightweight
workflow requires the supplier credit note to be recorded when submitting a
taxed purchase return; it does not handle delayed credit-note adjustments.
Only ordinary supplier invoices and credit notes are covered here; complex
reverse charge, import, cess, discounts, additional charges, amended documents
and separate rounding adjustments need accountant review.

## Reports

Open Accounts & GST, select one branch and a date range, then Run report.
The overview shows submitted net sales/purchases, recorded sales/purchase GST,
paid expenses, and net movement of money. Reports have CSV exports (full loaded
period, not only the displayed page), including branch and period. The maximum
period is 366 days and the report refuses an oversized result rather than
silently truncating it.

- Sales register: itemized sales and credit notes, GSTIN, HSN and tax heads.
- Purchase register: itemized invoices and returns; uses supplier document date
  when recorded, otherwise stock receipt/return date. Both dates are included.
- Money book: sales payments, refunds, change given, customer collections,
  supplier payments and paid expenses. Excludes credit/loyalty/adjustment
  tender types and unallocated central supplier payments (no branch). Totals
  represent recorded movement, not closing cash or bank balances. Expenses
  do not change POS drawer closing calculations.
- Expenses: enter an amount actually paid and method, payee, category and
  reference. Save posts an expense document, not a stock transaction. Cancel
  reverses its reporting effect. Expense GST is not captured as purchase ITC.
- GST summary: separate sales and purchase heads, grouped by HSN and rate.
- GSTR-2B worksheet: one row per purchase or credit note, with blank portal
  amounts, review status and remarks for manual matching in Excel. This is a
  working paper, not a direct import or a verified ITC claim.

Sales without adequate place-of-supply, HSN, tax classification, or correct
historical GST registration need review. Recorded purchase GST is never
automatically deducted as eligible ITC. Multi-branch registrations need
GSTIN-wise consolidation and reconciliation outside these single-branch exports.
Sync unsent bills before using reports. No full general ledger, profit/loss,
trial balance, stock valuation, opening balances, bank reconciliation,
statutory GSTR-3B/9/9C, or direct government filing is implemented.
The older Desk GSTR-1 JSON generator remains a legacy draft, now scoped to a
single branch with separate HSN totals. It is not certified for current portal
schema and should not be uploaded unreviewed.

## Deployment

This update changes the database schema and creates the Retail Accountant role
and Retail Expense DocType. Back up the site and stored offline bills, then pull
the latest main and run `bench --site SITE backup`, `bench --site SITE migrate`,
`bench build --app retail_ops`, `bench --site SITE clear-cache` and
`bench restart` during maintenance. Never clear browser IndexedDB if bills
are queued. Verify access, a test GST purchase (e.g. 100 + 18 GST), a test
expense, a return and both register exports on a staging site first.

Automated checks use Frappe and DOM stubs; a live Frappe installation is
required to verify migration, normal stock posting and the physical business
workflow.
