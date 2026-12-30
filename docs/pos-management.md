# Retail POS management

Open `/retail-pos` while online using a Retail Admin, System Manager, or the Administrator account. The Management button appears only after a fresh authenticated permission check; the existing Retail role permissions also apply to each record. A cashier or manager without an admin role cannot access the management endpoints. The existing Desk permissions are unchanged.

## Add products and receive stock

1. Open **Management → Products → Add product**. Enter the item code, name, barcode (optional), unit, sales rate, MRP, tax and active status. For an existing image use its file URL. Save.
2. Open **Purchasing → Suppliers → Add supplier**, if the supplier does not already exist.
3. Open **Purchase receipts → New purchase receipt**. Choose the branch, warehouse and supplier. Enter supplier invoice number, receipt date and the optional supplier GSTIN.
4. Add item rows. Search for a product, enter quantity and purchase cost rate, and optionally batch, expiry and MRP.
5. Save draft and review the computed amounts. Select **Submit** only when the receipt is correct. The existing purchase receipt controller posts the stock and batch balances; saving a draft alone does not change stock. The POS catalog is refreshed after successful saves and document actions.
6. Return to billing without leaving the POS page.

Other management sections provide suppliers, supplier payments, purchase returns, stock transfers and adjustments, customers, customer receipts, offers, branches, warehouses, and non-secret WhatsApp settings. Invoices, day sessions, stock balances, batches and sync logs are inspectable. Create invoices, refunds and day sessions using the existing POS workflows; do not edit stock balances directly. The eight existing Retail Ops reports are available to users with the corresponding report permissions. Product records can open the existing printable shelf label screen.

Management requires connectivity; no management data or credentials are persisted in the offline catalog. Unsaved edits are held only in memory. The POS billing workflow retains its existing offline support. The WhatsApp access token and wider Frappe user/role configuration remain in Desk.

## Deployment

Pull the latest main branch into the installed app, build the assets, clear the site cache and restart the bench during a maintenance window. There is no new DocType or schema in this change. If upgrading from a much older app version, follow the normal migration and backup process for any older schema changes first. Do not clear browser IndexedDB or unsynced sales.

## Verification

```sh
node --test tests/pos-admin.test.js tests/pos-i18n.test.js
python -m unittest discover -s tests -p 'test_pos_admin.py'
```

These checks use a DOM mock and a Frappe stub. For installation acceptance, verify an actual Retail Admin versus a cashier, create a test product, save a purchase receipt draft, submit it, confirm the stock and batch quantity changed exactly once, and return to billing to check refreshed stock. Test cancellation only with a test receipt and confirm the reversal.
