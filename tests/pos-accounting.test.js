const {test}=require("node:test");
const assert=require("node:assert/strict");
const vm=require("node:vm");
const fs=require("node:fs");
const path=require("node:path");
const window={};
vm.runInNewContext(fs.readFileSync(path.join(__dirname,"../retail_ops/public/js/pos-accounting.js"),"utf8"),{window,document:{addEventListener(){}}});
const {reconcileRows,csv}=window.RetailAccountingTools;
test("worksheet aggregates supplier document lines without combining distinct receipts",()=>{
 const rows=reconcileRows([{document:"PR-1",supplier_document:"INV",gst:9,cgst:4.5,sgst:4.5,net:100,total:109},
   {document:"PR-1",supplier_document:"INV",gst:18,cgst:9,sgst:9,net:200,total:218},
   {document:"PR-2",supplier_document:"INV",gst:9,net:100,total:109},
   {document:"PRET-1",document_type:"Purchase return",gst:-9,net:-100,total:-109}]);
 assert.equal(rows.length,3);assert.equal(rows[0].gst,27);assert.equal(rows[0].total,327);assert.equal(rows[0].review,"Not reviewed");
 assert.equal(rows[0].portal_cgst,"");assert.equal(rows[2].gst,-9);
});
test("CSV escapes quotes/newlines/formulas but preserves numeric refunds",()=>{
 const result=csv([["name","Name"],["amount","Amount"]],[{name:'=HYPERLINK("bad")',amount:-100},{name:"A, B\nC",amount:50}]);
 assert.ok(result.includes("\"'=HYPERLINK(\"\"bad\"\")\""));assert.ok(result.includes('"-100"'));assert.ok(result.includes('"A, B\nC"'));
});
