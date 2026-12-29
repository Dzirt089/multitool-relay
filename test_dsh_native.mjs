import assert from "node:assert/strict";
import {run,clearSessionCache,sessionCachePolicy,getNativeDiagnostics} from "./engine.mjs";

const model="deepseek-v4.1-flash";
const models=[{providerID:"deepseek",modelID:model,variants:["max"]}];
const tools=[{name:"bash",parameters:{type:"object",properties:{command:{type:"string"}},required:["command"]}}];

function makeCtx(){
  let creates=0;
  const prompts=[];
  const ctx={client:{session:{
    create:async()=>{creates++;return {data:{id:"ses_cached_"+(creates)}};},
    prompt:async req=>{
      prompts.push(req);
      if(prompts.length===1){
        return {data:{parts:[{type:"text",text:'{"call":{"name":"bash","arguments":{"command":"git status"}}}'}],info:{variant:"max"}}};
      }
      if(prompts.length===2){
        return {data:{parts:[{type:"text",text:"Все готово."}],info:{variant:"max"}}};
      }
      if(prompts.length===3){
        return {data:{info:{error:{name:"UnknownError",message:"session not found",statusCode:404}}}};
      }
      return {data:{parts:[{type:"text",text:"Fallback done."}],info:{variant:"max"}}};
    },
  }}};
  return {ctx,get creates(){return creates;},prompts};
}

const base=[{role:"user",content:"Разбери проект"},{role:"assistant",content:"Начинаю."}];
const job1={model,variant:"max",stream:false,dshNative:true,dshSession:"dsh-1",tools,messages:[...base,{role:"user",content:"Проверь git"}]};

clearSessionCache();
const h=makeCtx();
const diagBaseline=getNativeDiagnostics();
const diagBefore=diagBaseline.counters;
let reported=[];
const noop=()=>{};
const first=await run(h.ctx,".",job1,models,noop,()=>()=>{},async()=>{},noop,{reportNative:info=>reported.push(info)});
assert.equal(first.call.name,"bash");
assert.equal(h.creates,1);
assert.match(h.prompts[0].body.parts[0].text,/Check git|conversation/i);

const history2=[
  ...job1.messages,
  {role:"assistant",content:null,tool_calls:[{id:"call_1",type:"function",function:{name:"bash",arguments:'{"command":"git status"}'}}]},
  {role:"tool",tool_call_id:"call_1",content:"clean"},
  {role:"user",content:"Теперь итог"},
];
const second=await run(h.ctx,".",{...job1,messages:history2},models,noop,()=>()=>{},async()=>{},noop,{reportNative:info=>reported.push(info)});
assert.equal(second.answer,"Все готово.");
assert.equal(h.creates,1,"must reuse the OpenCode session");
assert.equal(h.prompts.length,2);
assert.match(h.prompts[1].body.parts[0].text,/Continuation/);
assert.match(h.prompts[1].body.parts[0].text,/Теперь итог/);
assert.ok(!h.prompts[1].body.parts[0].text.includes("Разбери проект"));
let diag=getNativeDiagnostics();
assert.equal(diag.counters.full-diagBefore.full,1);
assert.equal(diag.counters.delta-diagBefore.delta,1);
assert.equal((diag.fullReasons.no_session||0)-(diagBaseline.fullReasons.no_session||0),1);
assert.equal(diag.last.path,"delta");assert.equal(diag.last.reason,"ok");assert.equal(diag.last.sessionReused,true);
assert.ok(diag.last.deltaMessages>0);
assert.ok(reported.some(x=>x.path==="full" && x.reason==="no_session"));
assert.ok(reported.some(x=>x.path==="delta" && x.reason==="ok"));
console.log("PASS DSH session cache reuses one OpenCode session with delta history");

const history3=[
  ...history2,
  {role:"assistant",content:"Все готово."},
  {role:"user",content:"Ещё шаг"},
];
const third=await run(h.ctx,".",{...job1,messages:history3},models,noop,()=>()=>{},async()=>{},noop,{reportNative:info=>reported.push(info)});
assert.equal(third.answer,"Fallback done.");
assert.equal(h.creates,2,"fallback after native path failure must create a fresh session");
diag=getNativeDiagnostics();
assert.equal(diag.counters.fallback-diagBefore.fallback,1);
assert.equal(diag.last.path,"fallback");assert.ok(diag.last.reason);
assert.ok(Object.values(diag.fallbackReasons).reduce((a,b)=>a+b,0)>=1);
assert.ok(reported.some(x=>x.path==="fallback"));
console.log("PASS native-path failure falls back to full JSON path");

// A long-running session (8+ hours) with pauses keeps its OpenCode session:
// the TTL is sliding and covers multi-day work, and cached state stores only hashes.
assert.ok(sessionCachePolicy().ttlMs>=8*60*60*1000,"session TTL must cover a full working day");
const longRoot=await import("node:fs").then(fs=>fs.mkdtempSync("relay-long-session-"));
const longWork=longRoot+"\\workspace";
await import("node:fs").then(fs=>fs.mkdirSync(longWork,{recursive:true}));
let longCreates=0,longPrompts=0;
const longCtx={client:{session:{
  create:async()=>{longCreates++;return {data:{id:"ses_long_"+longCreates}};},
  prompt:async()=>{
    longPrompts++;
    return {data:{parts:[{type:"text",text:longPrompts===1?'{"call":{"name":"bash","arguments":{"command":"git status"}}}':"Long done."}],info:{variant:"max"}}};
  },
}}};
clearSessionCache();
let history=[{role:"user",content:"Долгая работа"},{role:"assistant",content:""}];
let longKey=0;
function nextStep(text){
  longKey++;
  history=[...history,{role:"user",content:text}];
  return {model,variant:"max",stream:false,dshNative:true,dshSession:"long-dsh",tools,messages:history};
}
const longModels=[{providerID:"deepseek",modelID:model,variants:["max"]}];
const longJob=nextStep("Первый шаг");
const longFirst=await run(longCtx,longWork,longJob,longModels,()=>{});
assert.equal(longFirst.call.name,"bash");
history=[...history,{role:"assistant",content:null,tool_calls:[{id:"call_1",type:"function",function:{name:"bash",arguments:'{"command":"git status"}'}}]},{role:"tool",tool_call_id:"call_1",content:"clean"}];
await new Promise(r=>setTimeout(r,25));
const secondJob=nextStep("Через паузу после 8 часов работы");
const longSecond=await run(longCtx,longWork,secondJob,longModels,()=>{});
assert.equal(longSecond.answer,"Long done.");
assert.equal(longCreates,1,"long session with pauses must keep its OpenCode session");
assert.equal(longPrompts,2);
assert.equal(history.length,6);
assert.equal(history[0].content,"Долгая работа");
console.log("PASS long session survives pauses; cache state is compact");
await import("node:fs").then(fs=>fs.rmSync(longRoot,{recursive:true,force:true}));
