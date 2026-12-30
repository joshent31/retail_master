/* Lightweight branch accounting and GST working papers. No data persists offline. */
(function (global) {
  "use strict";
  const schema = {
    sales: [["document","Document"],["date","Date"],["document_type","Document type"],["party","Customer"],["gstin","GSTIN"],["place_of_supply","Place of supply"],["return_against","Against"],["item_code","Item Code"],["item_name","Item"],["hsn_code","HSN Code"],["uom","UOM"],["qty","Qty"],["tax_rate","Tax Rate"],["net","Net Amount"],["cgst","CGST"],["sgst","SGST"],["igst","IGST"],["gst","GST"],["total","Total"]],
    purchases: [["document","Document"],["date","Date"],["stock_date","Stock Date"],["document_type","Document type"],["party","Supplier"],["gstin","Supplier GSTIN"],["buyer_gstin","Buyer GSTIN"],["supplier_document","Supplier document no"],["supplier_date","Supplier document date"],["return_against","Against"],["gst_treatment","Purchase GST Treatment"],["item_code","Item Code"],["item_name","Item"],["hsn_code","HSN Code"],["uom","UOM"],["qty","Qty"],["tax_rate","Tax Rate"],["net","Net Amount"],["cgst","CGST"],["sgst","SGST"],["igst","IGST"],["gst","GST"],["total","Total"]],
    money: [["date","Date"],["document","Document"],["category","Category"],["party","Party"],["mode","Payment Mode"],["reference_no","Reference No"],["amount","Amount"]],
    expenses: [["date","Date"],["document","Document"],["category","Expense Category"],["payee","Paid To"],["mode","Payment Mode"],["amount","Amount"],["reference_no","Reference No"],["remarks","Remarks"]],
    tax: [["register","Register"],["gst_treatment","Purchase GST Treatment"],["hsn_code","HSN Code"],["tax_rate","Tax Rate"],["net","Net Amount"],["cgst","CGST"],["sgst","SGST"],["igst","IGST"],["gst","GST"],["total","Total"]],
    reconciliation: [["document","Document"],["document_type","Document type"],["gstin","Supplier GSTIN"],["buyer_gstin","Buyer GSTIN"],["supplier_document","Supplier document no"],["supplier_date","Supplier document date"],["gst_treatment","Purchase GST Treatment"],["net","Net Amount"],["cgst","CGST"],["sgst","SGST"],["igst","IGST"],["gst","GST"],["total","Total"],["portal_cgst","2B CGST"],["portal_sgst","2B SGST"],["portal_igst","2B IGST"],["review","Review status"],["remarks","Remarks"]]
  };
  const labels = {overview:"Overview",sales:"Sales register",purchases:"Purchase register",money:"Money book",expenses:"Expenses",tax:"GST summary",reconciliation:"GSTR-2B worksheet"};
  // A supplier invoice may contain multiple HSNs. Group by the internal source
  // ID rather than the supplier number alone; duplicate supplier numbers stay visible.
  function reconcileRows(rows) {
    const byDoc = new Map();
    for (const row of rows) {
      if (!byDoc.has(row.document)) {
        byDoc.set(row.document, {document:row.document, document_type:row.document_type, gstin:row.gstin, buyer_gstin:row.buyer_gstin,
          supplier_document:row.supplier_document, supplier_date:row.supplier_date, gst_treatment:row.gst_treatment,
          net:0,cgst:0,sgst:0,igst:0,gst:0,total:0,portal_cgst:"",portal_sgst:"",portal_igst:"",review:"Not reviewed",remarks:""});
      }
      const bucket = byDoc.get(row.document);
      for (const key of ["net","cgst","sgst","igst","gst","total"]) bucket[key] += Number(row[key] || 0);
    }
    return Array.from(byDoc.values()).map(row=>{
      for(const key of ["net","cgst","sgst","igst","gst","total"]) row[key]=Math.round((row[key]+Number.EPSILON)*100)/100;
      return row;
    });
  }
  function csv(columns, rows) {
    function cell(value) {
      if (value == null) return '""';
      let text = String(value);
      // Protect text fields from spreadsheet formula injection. Actual numbers
      // (including signed refunds) remain numbers.
      if (typeof value !== "number" && /^[\s]*[=+@\-]/.test(text)) text = "'" + text;
      return '"' + text.replace(/"/g,'""') + '"';
    }
    return "\uFEFF" + [columns.map(c=>cell(c[1])).join(","), ...rows.map(r=>columns.map(c=>cell(r[c[0]])).join(","))].join("\r\n");
  }
  // Pure helpers are exposed only to the lightweight test harness.
  global.RetailAccountingTools = {reconcileRows,csv};
  document.addEventListener("DOMContentLoaded", function () {
    const root=document.getElementById("rp-accounting"), toggle=document.getElementById("rp-accounting-toggle"), app=document.getElementById("rp-app");
    if (!root || !toggle || !global.RetailPOS) return;
    const t=key=>RetailPOS.translate(key), api=(method,args={})=>RetailSync.api("accounting."+method,args);
    let access=null, selected="", from="", to="", report=null, tab="overview", page=0;
    let busy=false,error="",notice="",draft=null;
    const pageSize=100;
    function el(tag,cls,content) { const n=document.createElement(tag);if(cls)n.className=cls;if(content!==undefined&&content!==null)n.textContent=String(content);return n; }
    function btn(label,fn,primary=false,disabled=false) {const b=el("button","rp-btn"+(primary?" rp-btn-primary":""),t(label));b.type="button";b.disabled=busy||disabled;b.addEventListener("click",fn);return b;}
    function field(label,type,value,change,required=false,opts=null,rawOptions=false) {
      const f=el("label","ra-field");f.append(el("span","",t(label)+(required?" *":"")));
      const input=el(opts?"select":"input");
      if(opts) for(const [v,l] of opts){const o=el("option","",rawOptions?l:t(l));o.value=v;input.append(o);}
      else input.type=type;
      input.value=value??"";input.required=required;input.disabled=busy;
      if(type==="number"){input.step="0.01";input.min="0.01";}
      input.addEventListener("input",()=>change(input.value));f.append(input);return f;
    }
    function localDate(d=new Date()){return [d.getFullYear(),String(d.getMonth()+1).padStart(2,"0"),String(d.getDate()).padStart(2,"0")].join("-");}
    function defaults(){const now=new Date();from=localDate(new Date(now.getFullYear(),now.getMonth(),1));to=localDate(now);}
    function uuid(){if(global.crypto.randomUUID)return global.crypto.randomUUID();return "10000000-1000-4000-8000-100000000000".replace(/[018]/g,c=>(Number(c)^global.crypto.getRandomValues(new Uint8Array(1))[0]&15>>Number(c)/4).toString(16));}
    function fmt(v){let currency=report?.branch?.currency||"INR";try{return new Intl.NumberFormat(undefined,{style:"currency",currency}).format(Number(v||0));}catch(_){return Number(v||0).toFixed(2);}}
    function updateToggle(){toggle.textContent=t(root.hidden?"Accounts & GST":"Billing");toggle.setAttribute("aria-expanded",String(!root.hidden));}
    function reset(){report=null;page=0;}
    function close(){
      if(busy||draft&&!global.confirm(t("Discard unsaved changes?")))return;
      root.hidden=true;app.classList.remove("is-accounting-view");root.replaceChildren();access=null;report=null;draft=null;error=notice="";updateToggle();verify();
    }
    async function perform(fn){
      if(busy)return;
      if(!navigator.onLine){error=t("Management requires an internet connection.");render();return;}
      busy=true;error="";render();
      try{await fn();}catch(e){error=e?.message||t("Could not complete the request");}
      finally{busy=false;render();}
    }
    async function load(){
      if(!selected||!from||!to){error=t("Select branch and dates");return;}
      reset();report=await api("get_period",{branch:selected,from_date:from,to_date:to});
      report.reconciliation=reconcileRows(report.purchases);
    }
    async function open(){
      if(app.classList.contains("is-admin-view"))return;
      root.hidden=false;app.classList.add("is-accounting-view");defaults();tab="overview";reset();updateToggle();
      await perform(async()=>{access=await api("get_access");const preferred=document.getElementById("rp-branch").value;
        selected=access.branches.find(b=>b.name===preferred)?.name||access.branches[0]?.name||"";if(selected)await load();});
    }
    async function verify(){
      if(!root.hidden)return;toggle.hidden=true;
      if(!navigator.onLine)return;
      try{const result=await api("get_access");if(root.hidden&&navigator.onLine&&result.branches?.length)toggle.hidden=false;}catch(_){}
    }
    function download(kind){
      if(!report||!schema[kind])return;
      const context=[["report_branch","Branch"],["branch_gstin_current","Branch GSTIN (current)"],["period_from","From Date"],["period_to","To Date"]];
      const rows=(report[kind]||[]).map(r=>({...r,report_branch:selected,branch_gstin_current:report.branch.gstin||"",period_from:from,period_to:to}));
      const data=csv([...context,...schema[kind]],rows);
      const href=URL.createObjectURL(new Blob([data],{type:"text/csv;charset=utf-8"}));
      const link=el("a");link.href=href;link.download=("retail-"+kind+"-"+selected+"-"+from+"-"+to).replace(/[^a-zA-Z0-9_.-]/g,"_")+".csv";
      document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(href),1000);
    }
    function overview(){
      const box=el("div","ra-overview");
      const grid=el("div","ra-account-cards");
      for(const [label,value] of [["Net sales",report.sales_totals.net],["Sales GST",report.sales_totals.gst],["Net purchases",report.purchase_totals.net],["Recorded purchase GST",report.purchase_totals.gst],["Expenses",report.expense_total],
        ["Net money movement",Object.values(report.money_totals).reduce((sum,r)=>sum+r.net,0)]]){
        const card=el("div","ra-account-card");card.append(el("span","rp-muted",t(label)),el("strong","",fmt(value)));grid.append(card);
      }box.append(grid);
      box.append(el("h3","",t("Payment mode summary")));
      const rows=Object.entries(report.money_totals).map(([mode,v])=>({mode,...v}));
      box.append(table([["mode","Payment Mode"],["in","Money in"],["out","Money out"],["net","Net movement"]],rows,false));
      box.append(el("p","rp-muted",t("Movement totals are not cash or bank balances. No opening balances or bank reconciliation.")));
      return box;
    }
    function table(columns,rows,actions=true){
      const wrap=el("div","ra-table-wrap"), table=el("table","ra-table"), head=el("thead"), header=el("tr");
      columns.forEach(c=>header.append(el("th","",t(c[1]))));
      const expenseActions=actions&&tab==="expenses"&&access?.can_cancel_expense;
      if(expenseActions)header.append(el("th","",""));
      head.append(header);table.append(head);const body=el("tbody");
      rows.forEach(row=>{
        const tr=el("tr");columns.forEach(([key])=>{
          const value=row[key];tr.append(el("td","",value==null||value===""?"—":typeof value==="number"?String(value):String(value)));
        });
        if(expenseActions){const td=el("td");td.append(btn("Cancel document",()=>cancelExpense(row.document)));tr.append(td);}
        body.append(tr);
      });table.append(body);wrap.append(table);return wrap;
    }
    async function cancelExpense(name){
      if(!global.confirm(t("Cancel this expense?")))return;
      await perform(async()=>{await api("cancel_expense",{name});notice=t("Completed successfully");await load();});
    }
    function startExpense(){
      if(draft)return;
      draft={expense_date:to,category:"Other",payee:"",amount:"",mode:"Cash",reference_no:"",remarks:"",request_id:uuid()};render();
    }
    function expenseForm(){
      const box=el("section","ra-editor"), form=el("form","ra-form"),grid=el("div","ra-fields");
      box.append(el("h3","",t("Add expense")));
      const opts=items=>items.map(x=>[x,x]);
      const definitions=[["expense_date","Expense Date","date",true],["category","Expense Category","text",true,opts(["Rent","Salary","Electricity","Transport","Packaging","Maintenance","Other"])],
        ["payee","Paid To","text",true],["amount","Amount","number",true],["mode","Payment Mode","text",true,opts(["Cash","Bank","UPI","Card"])],["reference_no","Reference No","text",false],["remarks","Remarks","text",false]];
      for(const [key,label,type,required,options] of definitions)grid.append(field(label,type,draft[key],v=>{draft[key]=v;},required,options));
      form.append(grid,btn("Cancel",()=>{if(global.confirm(t("Discard unsaved changes?"))){draft=null;render();}}),btn("Save expense",()=>{
        if(!form.reportValidity())return;
        if(draft.expense_date<from||draft.expense_date>to){error=t("Expense date must be inside the selected period.");render();return;}
        perform(async()=>{const result=await api("add_expense",{branch:selected,...draft});draft=null;notice=t("Saved successfully")+" · "+result.name;await load();});
      },true));form.addEventListener("submit",e=>e.preventDefault());box.append(form);return box;
    }
    function render(){
      if(root.hidden)return;root.replaceChildren();updateToggle();
      const head=el("div","ra-heading");head.append(el("h2","",t("Accounts & GST")),btn("Back to billing",close));root.append(head);
      if(error)root.append(el("div","ra-error",error));if(notice)root.append(el("div","ra-notice",notice));
      if(!navigator.onLine){root.append(el("div","ra-error",t("Management requires an internet connection.")));return;}
      if(!access){if(busy)root.append(el("p","rp-muted",t("Loading…")));else root.append(btn("Refresh",()=>perform(async()=>{access=await api("get_access");selected=access.branches[0]?.name||"";if(selected)await load();})));return;}
      if(!access.branches.length){root.append(el("p","ra-empty",t("No management access")));return;}
      const filter=el("div","ra-fields ra-period");
      const changeFilter=(key,v)=>{if(draft){render();return;}if(key==="branch")selected=v;else if(key==="from")from=v;else to=v;reset();notice="";render();};
      const opts=access.branches.map(b=>[b.name,b.branch_name||b.name]);
      filter.append(field("Branch","text",selected,v=>changeFilter("branch",v),true,opts,true),
        field("From Date","date",from,v=>changeFilter("from",v),true),
        field("To Date","date",to,v=>changeFilter("to",v),true),btn("Run report",()=>perform(load),true,!!draft));
      root.append(filter);
      if(busy)root.append(el("p","rp-muted",t("Loading…")));
      if(!report)return;
      if(RetailSync.getState && RetailSync.getState().pending) root.append(el("div","ra-error",t("Sync queued bills before reviewing reports.")));
      const tabs=el("div","ra-account-tabs");for(const key of Object.keys(labels))tabs.append(btn(labels[key],()=>{if(!draft){tab=key;page=0;render();}},key===tab,!!draft));root.append(tabs);
      const content=el("div","ra-content");
      if(tab==="overview"){content.append(overview());}
      else {
        const rows=report[tab]||[], top=el("div","ra-line");
        top.append(el("h3","",t(labels[tab])),btn("Download CSV",()=>download(tab),false,!!draft));
        if(tab==="expenses"&&access.can_expense)top.append(btn("Add expense",startExpense,true,!!draft));
        content.append(top);
        if(tab==="tax"||tab==="reconciliation"||tab==="purchases"){
          content.append(el("div","ra-notice",t("Recorded purchase GST is not verified ITC. Reconcile with GSTR-2B before claiming.")));
          if(report.unrecorded_purchase_documents)content.append(el("p","ra-error",t("Purchases without recorded GST")+": "+report.unrecorded_purchase_documents));
          if(report.missing_hsn_documents)content.append(el("p","ra-error",t("Documents missing HSN")+": "+report.missing_hsn_documents));
        }
        if(tab==="reconciliation")content.append(el("p","rp-muted",t("Download and complete the worksheet using your GSTR-2B statement. Review mismatches before filing.")));
        if(tab==="expenses"&&draft)content.append(expenseForm());
        content.append(table(schema[tab],rows.slice(page*pageSize,(page+1)*pageSize),!draft));
        const paging=el("div","ra-line");paging.append(btn("Previous",()=>{page--;render();},false,page===0||!!draft),
          el("span","rp-muted",rows.length?String(page*pageSize+1)+"–"+String(Math.min((page+1)*pageSize,rows.length))+" / "+rows.length:"0"),
          btn("Next",()=>{page++;render();},false,(page+1)*pageSize>=rows.length||!!draft));content.append(paging);
      }
      root.append(content);
      root.append(el("p","ra-account-foot",t("Working papers only. Check GSTIN, invoice dates, rates, HSN and official return requirements with your accountant.")));
    }
    toggle.addEventListener("click",()=>root.hidden?open():close());
    document.getElementById("rp-language").addEventListener("change",()=>{updateToggle();render();});
    global.addEventListener("offline",()=>{if(!root.hidden)render();else toggle.hidden=true;});
    global.addEventListener("online",()=>{if(!root.hidden)render();else verify();});
    global.addEventListener("beforeunload",event=>{if(draft){event.preventDefault();event.returnValue="";}});
    updateToggle();verify();
  });
})(window);
