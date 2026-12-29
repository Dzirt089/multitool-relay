import assert from "node:assert/strict";
import {run,clearSessionCache} from "./engine.mjs";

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
const first=await run(h.ctx,".",job1,models,()=>{});
assert.equal(first.call.name,"bash");
assert.equal(h.creates,1);
assert.match(h.prompts[0].body.parts[0].text,/Check git|conversation/i);

const history2=[
  ...job1.messages,
  {role:"assistant",content:null,tool_calls:[{id:"call_1",type:"function",function:{name:"bash",arguments:'{"command":"git status"}'}}]},
  {role:"tool",tool_call_id:"call_1",content:"clean"},
  {role:"user",content:"Теперь итог"},
];
const second=await run(h.ctx,".",{...job1,messages:history2},models,()=>{});
assert.equal(second.answer,"Все готово.");
assert.equal(h.creates,1,"must reuse the OpenCode session");
assert.equal(h.prompts.length,2);
assert.match(h.prompts[1].body.parts[0].text,/Continuation/);
assert.match(h.prompts[1].body.parts[0].text,/Теперь итог/);
assert.ok(!h.prompts[1].body.parts[0].text.includes("Разбери проект"));
console.log("PASS DSH session cache reuses one OpenCode session with delta history");

const history3=[
  ...history2,
  {role:"assistant",content:"Все готово."},
  {role:"user",content:"Ещё шаг"},
];
const third=await run(h.ctx,".",{...job1,messages:history3},models,()=>{});
assert.equal(third.answer,"Fallback done.");
assert.equal(h.creates,2,"fallback after native path failure must create a fresh session");
console.log("PASS native-path failure falls back to full JSON path");
