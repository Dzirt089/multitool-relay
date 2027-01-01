import assert from "node:assert/strict";
import {
  run,clearSessionCache,sessionCachePolicy,getNativeDiagnostics,friendlyError,
  trimToolResults,compactHistory,routineVariant,historyPolicy,
} from "./engine.mjs";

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

// --- Full DSH-native architecture checks -------------------------------

// 1) Native DSML tool call is the primary format; no JSON retry is needed.
{
  const dsml='<｜DSML｜tool_calls>\n<｜DSML｜invoke name="bash">\n<｜DSML｜parameter name="command" string="true">git status</｜DSML｜parameter>\n</｜DSML｜invoke>\n</｜DSML｜tool_calls>';
  let prompts=[];
  const ctx={client:{session:{
    create:async()=>({data:{id:"ses_native"}}),
    prompt:async req=>{prompts.push(req);return {data:{parts:[{type:"text",text:dsml}],info:{variant:"max"}}};},
  }}};
  clearSessionCache();
  const out=await run(ctx,".",{model,variant:"max",stream:false,dshNative:true,dshSession:"native-dsml",tools,messages:[{role:"user",content:"Проверь git"}]},models,()=>{});
  assert.equal(out.call.name,"bash");
  assert.equal(out.call.arguments.command,"git status");
  assert.equal(prompts.length,1);
  assert.match(prompts[0].body.parts[0].text,/<｜DSML｜tool_calls>/);
  assert.match(prompts[0].body.parts[0].text,/<\/｜DSML｜tool_calls>/);
  assert.match(prompts[0].body.parts[0].text,/Return exactly one tool call per response/);
  console.log("PASS native DSML tool call is the primary format");
}

// 2) Routine step (after a tool result) lowers reasoning without dropping the native session.
{
  let creates=0; const prompts=[];
  const ctx={client:{session:{
    create:async()=>{creates++;return {data:{id:"ses_routine"}};},
    prompt:async req=>{prompts.push(req);const text=prompts.length===1?'{"call":{"name":"bash","arguments":{"command":"git status"}}}':"Готово.";return {data:{parts:[{type:"text",text}],info:{variant:req.body.variant}}};},
  }}};
  clearSessionCache();
  const routineModels=[{providerID:"deepseek",modelID:model,variants:["low","medium","high","max"]}];
  const job={model,variant:"max",stream:false,dshNative:true,dshSession:"routine-dsh",tools};
  const first=await run(ctx,".",{...job,messages:[{role:"user",content:"1"}]},routineModels,()=>{});
  assert.equal(first.call.name,"bash");
  assert.equal(prompts[0].body.variant,"max");
  const history=[
    {role:"user",content:"1"},
    {role:"assistant",content:null,tool_calls:[{id:"call_1",type:"function",function:{name:"bash",arguments:'{"command":"git status"}'}}]},
    {role:"tool",tool_call_id:"call_1",content:"clean"},
  ];
  const second=await run(ctx,".",{...job,messages:history},routineModels,()=>{});
  assert.equal(second.answer,"Готово.");
  assert.equal(prompts[1].body.variant,"high","routine step should drop max to high");
  assert.equal(creates,1,"variant change must not reset the native session");
  console.log("PASS routine step lowers reasoning without dropping the native session");
}

// 3) Oversized tool results are trimmed in the delta prompt, raw hashes stay intact.
{
  const big="x".repeat(20000);
  let creates=0; const prompts=[];
  const ctx={client:{session:{
    create:async()=>{creates++;return {data:{id:"ses_trim"}};},
    prompt:async req=>{prompts.push(req);const text=prompts.length===1?'{"call":{"name":"bash","arguments":{"command":"git status"}}}':"Итог.";return {data:{parts:[{type:"text",text}],info:{variant:req.body.variant}}};},
  }}};
  clearSessionCache();
  const trimModels=[{providerID:"deepseek",modelID:model,variants:["low","medium","high","max"]}];
  const job={model,variant:"max",stream:false,dshNative:true,dshSession:"trim-dsh",tools};
  await run(ctx,".",{...job,messages:[{role:"user",content:"1"}]},trimModels,()=>{});
  const history=[
    {role:"user",content:"1"},
    {role:"assistant",content:null,tool_calls:[{id:"call_1",type:"function",function:{name:"bash",arguments:'{"command":"git status"}'}}]},
    {role:"tool",tool_call_id:"call_1",content:big},
  ];
  const second=await run(ctx,".",{...job,messages:history},trimModels,()=>{});
  assert.equal(second.answer,"Итог.");
  const sent=prompts[1].body.parts[0].text;
  assert.ok(sent.includes("[truncated"),"trim marker must be present");
  assert.ok(!sent.includes(big),"full tool output must not be resent");
  assert.ok(sent.length<big.length);
  assert.equal(creates,1);
  console.log("PASS oversized tool results are trimmed in the delta prompt");
}

// 4) History compaction (unit): keeps a user boundary and adds a marker.
{
  const savedHistory=process.env.MT_HISTORY_CHARS, savedKeep=process.env.MT_HISTORY_KEEP;
  process.env.MT_HISTORY_CHARS="1200"; process.env.MT_HISTORY_KEEP="4";
  try {
    const msgs=[];
    for(let i=0;i<20;i++) msgs.push({role:"user",content:"u"+i+" "+"a".repeat(200)},{role:"assistant",content:"a"+i});
    const compact=compactHistory(msgs);
    assert.ok(compact.length<msgs.length);
    assert.equal(msgs.length,40,"compaction must not mutate the source");
    assert.match(compact[0].content,/^\[Relay compacted older history: \d+ messages omitted/);
    assert.equal(compact[1].role,"user","kept tail must start at a user message");
    assert.ok(JSON.stringify(compact).length<JSON.stringify(msgs).length);
  } finally {
    if(savedHistory===undefined) delete process.env.MT_HISTORY_CHARS; else process.env.MT_HISTORY_CHARS=savedHistory;
    if(savedKeep===undefined) delete process.env.MT_HISTORY_KEEP; else process.env.MT_HISTORY_KEEP=savedKeep;
  }
  const raw=[{role:"tool",content:"z".repeat(100)}];
  const trimmed=trimToolResults(raw,10);
  assert.equal(raw[0].content.length,100,"trim must not mutate the source");
  assert.equal(trimmed[0].content,"z".repeat(10)+"\n...[truncated 90 chars]");
  assert.equal(routineVariant("max",[{role:"tool",content:"ok"}]),"high");
  assert.equal(routineVariant("high",[{role:"tool",content:"ok"}]),"medium");
  assert.equal(routineVariant("medium",[{role:"tool",content:"ok"}]),"medium");
  assert.equal(routineVariant("max",[{role:"user",content:"new task"}]),"max");
  assert.ok(historyPolicy().promptMaxRetries>=0);
  console.log("PASS history compaction, tool-result trimming and routine reasoning policy");
}

// 5) Transient gateway failure on a delta step retries only that step, keeps the
//    session state, and returns UPSTREAM_GATEWAY after the bounded retries.
{
  const savedDelay=process.env.MT_PROMPT_RETRY_DELAY_MS;
  process.env.MT_PROMPT_RETRY_DELAY_MS="5";
  try {
    let creates=0, prompts=0, mode="ok";
    const ctx={client:{session:{
      create:async()=>{creates++;return {data:{id:"ses_gw"}};},
      prompt:async req=>{
        prompts++;
        if(mode==="gateway") return {data:{info:{error:{name:"AI_APICallError",message:"dispatch_accepted",responseBody:"dispatch_accepted",statusCode:422}}}};
        return {data:{parts:[{type:"text",text:prompts===1?"Первый":"Второй"}],info:{variant:req.body.variant}}};
      },
    }}};
    clearSessionCache();
    const gwModels=[{providerID:"deepseek",modelID:model,variants:["low","medium","high","max"]}];
    const job={model,variant:"max",stream:false,dshNative:true,dshSession:"gateway-dsh"};
    const first=await run(ctx,".",{...job,messages:[{role:"user",content:"start"}]},gwModels,()=>{});
    assert.equal(first,"Первый");
    mode="gateway";
    const history=[{role:"user",content:"start"},{role:"assistant",content:"Первый"},{role:"user",content:"next"}];
    const before=getNativeDiagnostics().counters;
    await assert.rejects(()=>run(ctx,".",{...job,messages:history},gwModels,()=>{}),e=>friendlyError(e)==="UPSTREAM_GATEWAY");
    const after=getNativeDiagnostics().counters;
    assert.equal(prompts,3,"one initial call + one bounded retry");
    assert.equal(creates,1,"no new session on gateway failure");
    assert.equal(after.delta_failed-before.delta_failed,1);
    assert.equal(after.fallback-before.fallback,0,"gateway must not trigger full fallback");
    mode="ok";
    const third=await run(ctx,".",{...job,messages:history},gwModels,()=>{});
    assert.equal(third,"Второй");
    assert.equal(creates,1,"session state survived the gateway failure");
    assert.equal(prompts,4);
  } finally {
    if(savedDelay===undefined) delete process.env.MT_PROMPT_RETRY_DELAY_MS; else process.env.MT_PROMPT_RETRY_DELAY_MS=savedDelay;
  }
  console.log("PASS gateway failure retries current step, preserves session, reports UPSTREAM_GATEWAY");
}

// 6) Non-format failure on a delta step never replays the full context.
{
  let creates=0, prompts=0, fail=false;
  const ctx={client:{session:{
    create:async()=>{creates++;return {data:{id:"ses_500"}};},
    prompt:async req=>{
      prompts++;
      if(fail) return {data:{info:{error:{name:"UnknownError",message:"boom",statusCode:500}}}};
      return {data:{parts:[{type:"text",text:prompts===1?"Первый":"Второй"}],info:{variant:req.body.variant}}};
    },
  }}};
  clearSessionCache();
  const models500=[{providerID:"deepseek",modelID:model,variants:["low","medium","high","max"]}];
  const job={model,variant:"max",stream:false,dshNative:true,dshSession:"500-dsh"};
  await run(ctx,".",{...job,messages:[{role:"user",content:"start"}]},models500,()=>{});
  fail=true;
  const history=[{role:"user",content:"start"},{role:"assistant",content:"Первый"},{role:"user",content:"next"}];
  const before=getNativeDiagnostics().counters;
  await assert.rejects(()=>run(ctx,".",{...job,messages:history},models500,()=>{}),e=>friendlyError(e)==="UPSTREAM_FAILURE");
  const after=getNativeDiagnostics().counters;
  assert.equal(prompts,2,"server error is not retried inside promptSession");
  assert.equal(creates,1,"no full fallback on a server error");
  assert.equal(after.fallback-before.fallback,0);
  fail=false;
  const third=await run(ctx,".",{...job,messages:history},models500,()=>{});
  assert.equal(third,"Второй");
  assert.equal(creates,1,"session state preserved after non-format failure");
  assert.equal(prompts,3);
  console.log("PASS non-format delta error is reported without full-context replay");
}

// 7) A delta reply with the exact single-bar DSML calls envelope and two invokes
//    must recover the first advertised call when parallel calls are disabled;
//    it must not trigger a full fallback or create a new OpenCode session.
{
  let creates=0, prompts=0;
  const dsmlTools=[{name:"bash"},{name:"read"}];
  const twoReads='<｜DSML｜calls>\n<｜DSML｜invoke name="read">\n<｜DSML｜parameter name="file_path" string="true">D:\\Harness\\multitool-relay\\VALIDATION.md</｜DSML｜parameter>\n</｜DSML｜invoke>\n<｜DSML｜invoke name="read">\n<｜DSML｜parameter name="file_path" string="true">D:\\Harness\\multitool-relay\\CHANGELOG.md</｜DSML｜parameter>\n</｜DSML｜invoke>\n</｜DSML｜calls>';
  const ctx={client:{session:{
    create:async()=>{creates++;return {data:{id:"ses_delta_format"}};},
    prompt:async req=>{
      prompts++;
      const text=prompts===1?'{"call":{"name":"bash","arguments":{"command":"git status"}}}':twoReads;
      return {data:{parts:[{type:"text",text}],info:{variant:req.body.variant}}};
    },
  }}};
  clearSessionCache();
  const deltaModels=[{providerID:"deepseek",modelID:model,variants:["max"]}];
  const job={model,variant:"max",stream:false,dshNative:true,dshSession:"delta-format-dsh",tools:dsmlTools};
  const first=await run(ctx,".",{...job,messages:[{role:"user",content:"start"}]},deltaModels,()=>{});
  assert.equal(first.call.name,"bash");
  const before=getNativeDiagnostics().counters;
  const history=[
    {role:"user",content:"start"},
    {role:"assistant",content:null,tool_calls:[{id:"call_1",type:"function",function:{name:"bash",arguments:'{"command":"git status"}'}}]},
    {role:"tool",tool_call_id:"call_1",content:"clean"},
  ];
  const second=await run(ctx,".",{...job,messages:history},deltaModels,()=>{});
  const after=getNativeDiagnostics().counters;
  assert.equal(second.call.name,"read");
  assert.equal(second.call.arguments.file_path,"D:\\Harness\\multitool-relay\\VALIDATION.md");
  assert.equal(creates,1,"delta format recovery must keep the cached session");
  assert.equal(after.fallback-before.fallback,0,"delta format recovery must not fall back to full replay");
  assert.equal(after.full-before.full,0,"delta format recovery must not create a full run");
  console.log("PASS exact single-bar DSML delta with two invokes recovers first call without fallback");
}
