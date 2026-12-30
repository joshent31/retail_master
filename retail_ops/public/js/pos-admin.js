/* Retail operations workspace: online-only, all mutations checked by the server. */
(function () {
  "use strict";
  document.addEventListener("DOMContentLoaded", function () {
    const root = document.getElementById("rp-admin");
    const toggle = document.getElementById("rp-admin-toggle");
    const app = document.getElementById("rp-app");
    if (!root || !toggle || !window.RetailPOS) return;
    const t = (key) => RetailPOS.translate(key);
    const api = (method, args = {}) => RetailSync.api("admin." + method, args);
    let resources = [], reports = [], current = null, listing = null, record = null;
    let busy = false, dirty = false, query = "", start = 0, error = "", notice = "";
    let report = null, reportValues = {}, reportResult = null, linkSeq = 0;

    function el(tag, cls, content) {
      const node = document.createElement(tag);
      if (cls) node.className = cls;
      if (content !== undefined && content !== null) node.textContent = String(content);
      return node;
    }
    function button(label, fn, primary = false, disabled = false) {
      const b = el("button", "rp-btn" + (primary ? " rp-btn-primary" : ""), t(label));
      b.type = "button"; b.disabled = busy || disabled; b.addEventListener("click", fn);
      return b;
    }
    function display(value) {
      if (value === null || value === undefined || value === "") return "—";
      return String(value);
    }
    function fieldLabel(field) {
      const label = t(field.label);
      return label === field.label && RetailPOS.language() !== "en" ? (field.translated_label || label) : label;
    }
    function leaveDraft() {
      return !dirty || window.confirm(t("Discard unsaved changes?"));
    }
    function updateToggle() {
      toggle.textContent = t(root.hidden ? "Management" : "Billing");
      toggle.setAttribute("aria-expanded", String(!root.hidden));
    }
    function close() {
      if (busy || !leaveDraft()) return;
      root.hidden = true; app.classList.remove("is-admin-view"); root.replaceChildren();
      resources = []; reports = []; current = listing = record = report = reportResult = null;
      reportValues = {}; dirty = false; error = notice = ""; updateToggle(); verifyAccess();
    }
    async function perform(fn) {
      if (busy) return;
      if (!navigator.onLine) { error = t("Management requires an internet connection."); render(); return; }
      busy = true; error = ""; render();
      try { await fn(); }
      catch (err) { error = (err && err.message) || t("Could not complete the request"); }
      finally { busy = false; render(); }
    }
    async function loadList() {
      listing = await api("list_records", { resource: current.key, query, start });
    }
    async function selectResource(resource) {
      if (busy || !leaveDraft()) return;
      current = resource; report = reportResult = null; record = listing = null; dirty = false;
      query = ""; start = 0; notice = "";
      if (resource.key === "whatsapp") await perform(async () => { record = await api("get_record", { resource: "whatsapp" }); });
      else await perform(loadList);
    }
    async function openRecord(name) {
      if (busy || !leaveDraft()) return;
      await perform(async () => {
        record = await api("get_record", { resource: current.key, name: name || null });
        if (!name) {
          const branch = document.getElementById("rp-branch").value;
          const warehouse = document.getElementById("rp-warehouse").value;
          for (const [key, value] of [["branch", branch], ["warehouse", warehouse], ["from_warehouse", warehouse]]) {
            if (value && Object.prototype.hasOwnProperty.call(record.values, key) && !record.values[key]) record.values[key] = value;
          }
        }
        dirty = false; notice = "";
      });
    }
    function editable(field, creating) { return !field.readonly || (creating && field.once); }
    function payload(fields, values, creating) {
      const result = {};
      for (const field of fields) {
        if (!editable(field, creating)) continue;
        const value = values[field.name];
        result[field.name] = field.type === "Table" ? (value || []).map(row => payload(field.fields, row, true)) : (value === undefined ? null : value);
      }
      return result;
    }
    async function refreshPOS() {
      try { await RetailPOS.refresh(); }
      catch (_) { notice += " " + t("Saved. Use Sync to refresh billing."); }
    }
    async function save() {
      const form = root.querySelector("form.ra-form");
      if (form && !form.reportValidity()) return;
      await perform(async () => {
        record = await api("save_record", { resource: current.key, name: record.name, modified: record.modified,
          values: payload(record.fields, record.values, !record.name) });
        dirty = false; notice = t("Saved successfully");
        await refreshPOS(); if (current.key !== "whatsapp") await loadList();
      });
    }
    async function action(name) {
      const message = { submit: "Submit this document? Stock or accounts may be updated.", cancel: "Cancel this document? This may reverse stock or accounts.", delete: "Delete this draft?" }[name];
      if (dirty) { error = t("Save your changes first."); render(); return; }
      if (!window.confirm(t(message))) return;
      await perform(async () => {
        const next = await api("document_action", { resource: current.key, name: record.name, modified: record.modified, action: name });
        record = next.deleted ? null : next; dirty = false; notice = t("Completed successfully");
        await refreshPOS(); await loadList();
      });
    }
    async function open() {
      root.hidden = false; app.classList.add("is-admin-view"); updateToggle();
      await perform(async () => {
        resources = await api("get_workspace");
        // A missing report or report permission should not block product and purchase workflows.
        try { reports = await api("get_reports"); } catch (_) { reports = []; }
        current = resources.find(r => r.key === "products") || resources[0] || null;
        if (current && current.key === "whatsapp") record = await api("get_record", { resource: "whatsapp" });
        else if (current) await loadList();
      });
    }
    function buildField(field, values, locked, creating, change) {
      const label = el("label", "ra-field");
      label.append(el("span", "", fieldLabel(field) + (field.required && !locked ? " *" : "")));
      const readonly = locked || !editable(field, creating);
      let control;
      if (field.type === "Select") {
        control = el("select"); control.append(el("option", "", ""));
        for (const option of String(field.options).split("\n").filter(Boolean)) {
          const o = el("option", "", t(option)); o.value = option; control.append(o);
        }
        control.value = values[field.name] ?? "";
      } else if (["Small Text", "Long Text", "Text"].includes(field.type)) {
        control = el("textarea"); control.rows = 2; control.value = values[field.name] ?? "";
      } else {
        control = el("input");
        const types = { Check: "checkbox", Date: "date", Datetime: "datetime-local", Int: "number", Float: "number", Currency: "number", Percent: "number" };
        control.type = types[field.type] || "text";
        if (field.type === "Check") control.checked = Number(values[field.name]) === 1 || values[field.name] === true;
        else {
          let value = values[field.name] ?? "";
          if (field.type === "Datetime") value = String(value).replace(" ", "T").slice(0, 19);
          control.value = value;
        }
        if (control.type === "number") control.step = field.type === "Int" ? "1" : "any";
      }
      control.disabled = readonly || busy;
      control.required = !!field.required && !readonly && control.type !== "checkbox";
      control.addEventListener("input", () => {
        values[field.name] = control.type === "checkbox" ? Number(control.checked) : control.value;
        if (field.type === "Datetime") values[field.name] = control.value.replace("T", " ");
        change();
      });
      label.append(control);
      if (field.type === "Link" && !readonly) {
        const choices = el("datalist");
        choices.id = "ra-link-" + (++linkSeq); control.setAttribute("list", choices.id);
        control.placeholder = t("Type to search");
        label.append(choices);
        let timer, generation = 0;
        function searchLinks() {
          clearTimeout(timer); const request = ++generation;
          timer = setTimeout(async () => {
            if (!navigator.onLine) return;
            try {
              const rows = await api("link_choices", { doctype: field.options, query: control.value });
              if (request !== generation || !choices.isConnected) return;
              choices.replaceChildren(...rows.map(row => {
                const option = el("option"); option.value = row.value; option.label = row.label; return option;
              }));
            } catch (_) { /* Frappe validates entered links on save. */ }
          }, 180);
        }
        control.addEventListener("focus", searchLinks); control.addEventListener("input", searchLinks);
      }
      return label;
    }
    function renderForm() {
      const panel = el("div", "ra-editor");
      const top = el("div", "ra-line"); top.append(el("h3", "", record.name || t("New record")), el("span", "ra-state", t(record.docstatus === 1 ? "Submitted" : record.docstatus === 2 ? "Cancelled" : "Draft")));
      panel.append(top);
      if (current.key === "whatsapp") panel.append(el("p", "rp-muted", t("Access token is managed separately in Desk.")));
      const form = el("form", "ra-form"); form.addEventListener("submit", e => { e.preventDefault(); save(); });
      const locked = record.docstatus !== 0 || (!record.can.write && !(record.can.create && !record.name));
      const grid = el("div", "ra-fields");
      const changed = () => { dirty = true; };
      for (const field of record.fields.filter(f => f.type !== "Table")) grid.append(buildField(field, record.values, locked, !record.name, changed));
      form.append(grid);
      for (const field of record.fields.filter(f => f.type === "Table")) {
        const box = el("section", "ra-children");
        const head = el("div", "ra-line"); head.append(el("h4", "", fieldLabel(field)));
        const rows = record.values[field.name] ||= [];
        const tableLocked = locked || !editable(field, !record.name);
        if (!tableLocked) head.append(button("Add row", () => { rows.push({}); dirty = true; render(); }));
        box.append(head);
        rows.forEach((row, index) => {
          const entry = el("div", "ra-child");
          const rowHead = el("div", "ra-line"); rowHead.append(el("strong", "", "#" + (index + 1)));
          if (!tableLocked) rowHead.append(button("Remove", () => { rows.splice(index, 1); dirty = true; render(); }));
          entry.append(rowHead);
          const rowGrid = el("div", "ra-fields");
          for (const child of field.fields) rowGrid.append(buildField(child, row, tableLocked, true, changed));
          entry.append(rowGrid); box.append(entry);
        });
        if (!rows.length) box.append(el("p", "rp-muted", t("No rows")));
        form.append(box);
      }
      const actions = el("div", "ra-actions");
      if (current.key !== "whatsapp") actions.append(button("Back to list", () => { if (leaveDraft()) { record = null; dirty = false; render(); } }));
      if (!locked) actions.append(button(record.can.submittable ? "Save draft" : "Save", save, true));
      if (record.can.submit) actions.append(button("Submit", () => action("submit"), true));
      if (record.can.cancel) actions.append(button("Cancel document", () => action("cancel")));
      if (record.can.delete) actions.append(button("Delete draft", () => action("delete")));
      if (current.key === "products" && record.name) actions.append(button("Print label", () => {
        const branch = document.getElementById("rp-branch").value;
        const params = new URLSearchParams({products: record.name, branch: branch});
        window.open("/retail-label?" + params.toString(), "_blank", "noopener");
      }, false, dirty));
      form.append(actions); panel.append(form); return panel;
    }
    function renderList() {
      const box = el("div", "ra-list");
      const header = el("div", "ra-line");
      header.append(el("h3", "", t(current.label)));
      if (current.can.create) header.append(button(({products:"Add product",purchases:"New purchase receipt",suppliers:"Add supplier"})[current.key] || "New record", () => openRecord(), true));
      box.append(header);
      const search = el("form", "ra-search");
      const input = el("input"); input.type = "search"; input.placeholder = t("Search records"); input.value = query; input.disabled = busy;
      search.append(input, button("Search", () => { query = input.value; start = 0; perform(loadList); }));
      search.addEventListener("submit", e => { e.preventDefault(); query = input.value; start = 0; perform(loadList); });
      box.append(search);
      if (!listing) return box;
      const columns = listing.columns;
      const wrap = el("div", "ra-table-wrap");
      const table = el("table", "ra-table");
      const head = el("thead"), tr = el("tr");
      columns.forEach(c => tr.append(el("th", "", t(c.label))));
      if (current.can.submittable) tr.append(el("th", "", t("Status")));
      tr.append(el("th", "", "")); head.append(tr); table.append(head);
      const body = el("tbody");
      listing.rows.forEach(row => {
        const line = el("tr");
        for (const c of columns) line.append(el("td", "", display(row[c.name])));
        if (current.can.submittable) line.append(el("td", "", t(row.docstatus === 1 ? "Submitted" : row.docstatus === 2 ? "Cancelled" : "Draft")));
        const open = el("td"); open.append(button("Open", () => openRecord(row.name))); line.append(open); body.append(line);
      });
      table.append(body); wrap.append(table); box.append(wrap);
      if (!listing.rows.length) box.append(el("p", "ra-empty", t("No records")));
      const paging = el("div", "ra-line");
      paging.append(button("Previous", () => { start = Math.max(0, start - listing.page_size); perform(loadList); }, false, !start),
        el("span", "rp-muted", listing.rows.length ? String(start + 1) + "–" + String(start + listing.rows.length) : "0"),
        button("Next", () => { start += listing.page_size; perform(loadList); }, false, !listing.more));
      box.append(paging); return box;
    }
    const filterInfo = {
      from_date: ["From Date", "Date"], to_date: ["To Date", "Date"], as_on: ["As On", "Date"],
      branch: ["Branch", "Link", "Retail Branch"], warehouse: ["Warehouse", "Link", "Retail Warehouse"],
      supplier: ["Supplier", "Link", "Retail Supplier"], product: ["Product", "Link", "Retail Product"],
      category: ["Category", "Data"], batch_no: ["Batch No", "Data"], min_days: ["Minimum days", "Int"],
      expiry_within_days: ["Expiry within days", "Int"], only_variance: ["Only variance", "Check"],
      only_outstanding: ["Only outstanding", "Check"], only_available: ["Only available", "Check"], hide_zero: ["Hide empty batches", "Check"],
      group_by: ["Group by", "Select", "Tax Rate\nHSN/SAC"], status: ["Status", "Select", "Open\nClosed\nCancelled"]
    };
    function selectReport(item) {
      if (busy || !leaveDraft()) return;
      dirty = false; record = listing = current = null; report = item; reportResult = null;
      reportValues = {}; error = notice = "";
      const branch = document.getElementById("rp-branch").value;
      if (branch && report.filters.includes("branch")) reportValues.branch = branch;
      for (const key of ["only_available", "hide_zero"]) if (report.filters.includes(key)) reportValues[key] = 1;
      render();
    }
    function renderReport() {
      const box = el("div", "ra-list"); box.append(el("h3", "", t(report.label)));
      const grid = el("div", "ra-fields");
      for (const key of report.filters) {
        const info = filterInfo[key];
        if (info) grid.append(buildField({name:key,label:info[0],type:info[1],options:info[2]||""},reportValues,false,true,()=>{}));
      }
      box.append(grid, button("Run report", () => perform(async () => {
        const filters = Object.fromEntries(Object.entries(reportValues).filter(([,value])=>value!==""&&value!==null));
        reportResult = await api("run_report", {name:report.name,filters});
      }), true));
      if (reportResult) {
        const fields = (reportResult.columns || []).map(c => typeof c === "string" ? {label:c.split(":")[0],fieldname:c.split(":")[0]} : c);
        const wrap = el("div","ra-table-wrap"), table=el("table","ra-table"), head=el("thead"), tr=el("tr");
        fields.forEach(c=>tr.append(el("th","",t(c.label||c.fieldname)))); head.append(tr); table.append(head);
        const body=el("tbody");
        (reportResult.result||[]).forEach(row=>{const line=el("tr");fields.forEach((c,i)=>line.append(el("td","",display(Array.isArray(row)?row[i]:row[c.fieldname]))));body.append(line);});
        table.append(body); wrap.append(table); box.append(wrap);
        if (!(reportResult.result||[]).length) box.append(el("p","ra-empty",t("No records")));
      }
      return box;
    }
    function render() {
      if (root.hidden) return;
      root.replaceChildren();
      const heading = el("div", "ra-heading");
      heading.append(el("h2", "", t("Management")), button("Back to billing", close)); root.append(heading);
      if (!navigator.onLine) root.append(el("div", "ra-error", t("Management requires an internet connection.")));
      if (error) root.append(el("div", "ra-error", error));
      if (notice) root.append(el("div", "ra-notice", notice));
      if (busy) root.append(el("div", "rp-muted", t("Loading…")));
      const layout = el("div", "ra-layout"), nav = el("nav", "ra-nav");
      for (const group of [...new Set(resources.map(r => r.group))]) {
        nav.append(el("strong", "ra-group", t(group)));
        resources.filter(r => r.group === group).forEach(r => {
          const b = button(r.label, () => selectResource(r), current && current.key === r.key); nav.append(b);
        });
      }
      if (reports.length) {
        nav.append(el("strong","ra-group",t("Reports")));
        reports.forEach(r=>nav.append(button(r.label,()=>selectReport(r),report&&report.name===r.name)));
      }
      layout.append(nav);
      const main = el("div", "ra-content");
      if (report) main.append(renderReport());
      else if (current) main.append(record ? renderForm() : renderList());
      else if (!busy) main.append(el("p", "ra-empty", t("No management access")));
      layout.append(main); root.append(layout); updateToggle();
    }
    // The offline shell may have been cached by an admin. Confirm the current
    // authenticated account online before displaying management to anyone.
    async function verifyAccess() {
      if (!root.hidden) return;
      toggle.hidden = true;
      if (!navigator.onLine) return;
      try {
        const allowed = await api("get_workspace");
        if (navigator.onLine && root.hidden && Array.isArray(allowed) && allowed.length) toggle.hidden = false;
      } catch (_) { /* No confirmed admin session; keep the control hidden. */ }
    }
    toggle.addEventListener("click", () => root.hidden ? open() : close());
    document.getElementById("rp-language").addEventListener("change", () => { updateToggle(); render(); });
    window.addEventListener("offline", () => { if (!root.hidden) render(); else toggle.hidden = true; });
    window.addEventListener("online", () => { if (!root.hidden) render(); else verifyAccess(); });
    window.addEventListener("beforeunload", event => { if (dirty) { event.preventDefault(); event.returnValue = ""; } });
    updateToggle();
    verifyAccess();
  });
})();
