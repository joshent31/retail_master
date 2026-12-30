// Run from the repository root: node --test tests/pos-i18n.test.js
const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const root = path.join(__dirname, "..", "retail_ops");
const catalog = JSON.parse(fs.readFileSync(path.join(root, "pos_ui_languages.json"), "utf8"));
const source = fs.readFileSync(path.join(root, "public/js/pos.js"), "utf8");
const locales = ["en", "ta", "kn", "hi", "te", "ml"];

function start(locale, saved) {
  const nodes = {};
  const node = key => nodes[key] ||= {
    value: "", textContent: "", innerHTML: "", hidden: false,
    isConnected: true, querySelectorAll: () => [], addEventListener(type, fn) { this[type] = fn; }
  };
  let preference = saved;
  const window = {
    RP_CONFIG: { language: locale },
    localStorage: { getItem: () => preference, setItem: (_, value) => { preference = value; } }
  };
  const document = {
    getElementById: id => id === "rp-i18n-data" ? { textContent: JSON.stringify(catalog) } : node(id),
    createTreeWalker: () => ({ nextNode: () => null }),
    addEventListener: () => {}
  };
  const program = source.replace('document.addEventListener("DOMContentLoaded", boot);',
    'global.test = { t, displayMode, renderReceiptText, renderBillCard, renderCart, renderProducts, cacheDom, setupLanguage, state, totals };');
  vm.runInNewContext(program, { window, document, console, navigator: { onLine: false },
    NodeFilter: { SHOW_TEXT: 4 }, RetailSync: { getState: () => ({ online: false }) } });
  window.test.cacheDom();
  window.test.setupLanguage();
  return { ...window.test, nodes, document, preference: () => preference };
}

test("every locale covers the catalog and keeps interpolation placeholders", () => {
  const keys = Object.keys(catalog.ta).sort();
  for (const lang of locales.slice(1)) {
    assert.deepEqual(Object.keys(catalog[lang]).sort(), keys);
    for (const key of keys) {
      assert.ok(catalog[lang][key].trim(), lang + ": " + key);
      const placeholders = value => (value.match(/\{\d+\}/g) || []).sort();
      assert.deepEqual(placeholders(catalog[lang][key]), placeholders(key), lang + ": " + key);
    }
  }
  for (const [, key] of source.matchAll(/\bt\("([^"]+)"/g)) assert.ok(keys.includes(key), key);
});

test("language changes offline and is remembered; payment values remain canonical", () => {
  const pos = start("en");
  const select = pos.nodes["rp-language"];
  pos.nodes["rp-pay-mode"].value = "Cash";
  for (const locale of locales) {
    select.value = locale;
    select.change();
    assert.equal(pos.preference(), locale);
    assert.equal(pos.nodes["rp-pay-mode"].value, "Cash");
    assert.equal(pos.document.title, catalog[locale]?.["Retail POS"] || "Retail POS");
    assert.equal(pos.nodes["rp-net-pill"].textContent, catalog[locale]?.Offline || "Offline");
  }
  assert.equal(start("en", "ta").t("Total"), catalog.ta.Total);
  assert.equal(start("invalid", "invalid").t("Total"), "Total");
});

test("sale and credit note receipts and bill history display localized labels but preserve amounts and business data", () => {
  const receipt = { lines: [{ item_name: "Rice <1kg>", qty: 2, rate: 50, total: 100 }],
    totals: { net: 100, tax: 5, grand: 105, discount: 10 }, mode: "Cash + points",
    tendered: 110, change: 5, customer: "Customer A", gstin: "TESTGSTIN", cashier: "User A" };
  for (const locale of locales) {
    const pos = start(locale);
    const expected = key => catalog[locale]?.[key] || key;
    const output = pos.renderReceiptText(receipt);
    for (const label of ["TAX INVOICE", "Subtotal", "Tax", "TOTAL", "Change", "Cash", "Customer", "Thank you!"])
      assert.ok(output.includes(expected(label)), locale + ": " + label);
    for (const value of ["Rice <1kg>", "105.00", "Customer A", "TESTGSTIN", "User A"])
      assert.ok(output.includes(value), locale + ": " + value);
    assert.ok(pos.renderReceiptText({ ...receipt, is_return: true }).includes(expected("CREDIT NOTE")));
    assert.equal(receipt.mode, "Cash + points");
    assert.ok(pos.renderBillCard({ name: "RI-123", payment_mode: "Cash", items: [], can_return: true }).includes(expected("Reprint")));
  }
});
