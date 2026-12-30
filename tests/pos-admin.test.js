// Workflow smoke tests without a running Frappe site or browser.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { test } = require("node:test");
const source = fs.readFileSync(path.join(__dirname, "../retail_ops/public/js/pos-admin.js"), "utf8");

class Node {
  constructor(tag, text = "") { this.tag = tag; this.textContent = text; this.children = []; this.handlers = {}; this.value = ""; this.hidden = false; this.disabled = false; this.classList = {add(){},remove(){}}; }
  append(...nodes) { this.children.push(...nodes); }
  replaceChildren(...nodes) { this.children = nodes; }
  setAttribute() {}
  addEventListener(type, fn) { (this.handlers[type] ||= []).push(fn); }
  async fire(type) { for (const fn of this.handlers[type] || []) await fn({preventDefault(){}}); }
  reportValidity() { return true; }
  find(fn) { if (fn(this)) return this; for (const child of this.children) { const found = child.find(fn); if (found) return found; } }
  querySelector(selector) { return this.find(n => selector === "form.ra-form" && n.tag === "form" && n.className === "ra-form"); }
}
const field = (name, label, type = "Data", extra={}) => ({name,label,type,...extra});

function setup(isAdmin=true) {
  const calls = [];
  const root = new Node("section"); root.hidden = true;
  const nodes = {"rp-admin": isAdmin ? root : null, "rp-admin-toggle": isAdmin ? new Node("button") : null,
    "rp-app": new Node("div"), "rp-language": new Node("select"), "rp-branch": Object.assign(new Node("select"),{value:"Store"}),
    "rp-warehouse": Object.assign(new Node("select"),{value:"WH"})};
  const document = new Node("document"); document.getElementById = key=>nodes[key]; document.createElement = tag=>new Node(tag);
  const win = new Node("window"); win.confirm=()=>true; win.RetailPOS={translate:x=>x,language:()=>"en",refresh:async()=>{calls.push(["refresh"]);}};
  const caps = {create:true,write:true,submittable:false,submit:false,cancel:false,delete:false};
  const resources = [{key:"products",label:"Products",group:"Catalog",can:caps},{key:"purchases",label:"Purchase receipts",group:"Purchasing",can:{...caps,submittable:true}}];
  const purchasesFields = [field("branch","Branch","Link"),field("warehouse","Warehouse","Link"),field("supplier","Supplier","Link"),
    field("items","Items","Table",{fields:[field("product","Product","Link"),field("qty","Qty","Float"),field("rate","Rate","Currency"),field("amount","Amount","Currency",{readonly:true})]})];
  win.RetailSync={api:async(method,args)=>{calls.push([method,args]);switch(method){
    case "admin.get_workspace": return resources;
    case "admin.get_reports": return [];
    case "admin.list_records": return {rows:[],columns:[{name:"name",label:"ID"}],page_size:30,more:false};
    case "admin.get_record": return args.resource==="products" ? {name:null,fields:[field("product_name","Product Name"),field("rate","Rate","Currency")],values:{},can:caps,docstatus:0} :
      {name:null,fields:purchasesFields,values:{branch:"",warehouse:"",supplier:"",items:[]},can:{...caps,submittable:true},docstatus:0};
    case "admin.save_record": return {name:args.resource==="products"?"SKU-1":"PR-1",modified:"now",fields:args.resource==="products"?[field("product_name","Product Name"),field("rate","Rate","Currency")]:purchasesFields,values:args.values,can:{...caps,submittable:args.resource==="purchases",submit:args.resource==="purchases"},docstatus:0};
    case "admin.document_action": return {name:"PR-1",fields:purchasesFields,values:{items:[{product:"SKU-1",qty:"3",rate:"50"}]},can:{...caps,submittable:true,write:false,cancel:true},docstatus:1};
    default: throw new Error(method);
  }}};
  vm.runInNewContext(source,{window:win,document,RetailPOS:win.RetailPOS,RetailSync:win.RetailSync,navigator:{onLine:true},setTimeout,clearTimeout,URLSearchParams});
  return {root,nodes,document,calls,findButton:label=>root.find(n=>n.tag==="button"&&n.textContent===label),
    field:label=>root.find(n=>n.tag==="label"&&n.children[0]?.textContent===label)?.children[1]};
}

test("cashier HTML has no management workspace or calls",async()=>{
  const env=setup(false);await env.document.fire("DOMContentLoaded");assert.deepEqual(env.calls,[]);
});
test("administrator creates product, receives purchase, and submits using server APIs", async()=>{
  const env=setup();await env.document.fire("DOMContentLoaded");await env.nodes["rp-admin-toggle"].fire("click");
  await env.findButton("Add product").fire("click");
  let input=env.field("Product Name");input.value="Rice";await input.fire("input");
  input=env.field("Rate");input.value="50";await input.fire("input");
  await env.findButton("Save").fire("click");
  let saved=env.calls.find(([name])=>name==="admin.save_record")[1];assert.equal(saved.values.product_name,"Rice");
  await env.findButton("Purchase receipts").fire("click");await env.findButton("New purchase receipt").fire("click");
  assert.equal(env.field("Branch").value,"Store");assert.equal(env.field("Warehouse").value,"WH");
  input=env.field("Supplier");input.value="Vendor";await input.fire("input");
  await env.findButton("Add row").fire("click");
  for (const [label,value] of [["Product","SKU-1"],["Qty","3"],["Rate","50"]]) {input=env.field(label);input.value=value;await input.fire("input");}
  await env.findButton("Save draft").fire("click");
  saved=env.calls.filter(([name])=>name==="admin.save_record").at(-1)[1];
  assert.equal(saved.values.items[0].qty,"3");assert.equal(saved.values.items[0].amount,undefined);
  await env.findButton("Submit").fire("click");
  assert.ok(env.calls.some(([name,args])=>name==="admin.document_action"&&args.action==="submit"));
  assert.ok(env.calls.filter(([name])=>name==="refresh").length>=3);
});
