import test from "node:test";
import assert from "node:assert/strict";
import {AdaptiveQuality, hardwareHints} from "../nextgen-contextual-tech/assets/runtime/adaptive-quality.mjs";

const controls=[
  {key:"reflectionSamples",affects:["gpu","thermal"],levels:[2,4,8]},
  {key:"resolutionScale",affects:["gpu","thermal"],levels:[0.8,0.9,1]},
  {key:"decorativePoseRate",affects:["cpu"],levels:[15,30,60]},
  {key:"texturePool",affects:["memory"],levels:[128,256]}
];
const setup=(opts={})=>new AdaptiveQuality({targetMs:16.67,controls,windowFrames:4,downWindows:2,
  upWindows:3,cooldownFrames:0,...opts});
const gpu={frame_ms:25,cpu_ms:8,gpu_ms:21};
const cpu={frame_ms:28,cpu_ms:24,gpu_ms:8};
const cool={frame_ms:16.67,cpu_ms:8,gpu_ms:9};
function sample(q,frame,count=4) {
  let last;
  for (let i=0;i<count;i++) last=q.sample(frame);
  return last;
}
test("optional hints return conservative values without requiring a device",()=>{
  const hints=hardwareHints({navigator:{hardwareConcurrency:8,deviceMemory:4,gpu:{requestAdapter(){throw Error();}}},
    gl:{MAX_TEXTURE_SIZE:12,getParameter:k=>k===12?4096:null}});
  assert.deepEqual(hints,{logicalProcessors:8,approximateMemoryGiB:4,webGpuApiPresent:true,
    maxTextureSize:4096,gpuPerformanceVerified:false});
  assert.equal(hardwareHints({navigator:null}).webGpuApiPresent,null);
  assert.equal(hardwareHints({navigator:{get deviceMemory(){throw Error();}}}).approximateMemoryGiB,null);
});
test("sustained GPU pressure lowers optional effects first then scale, holds at floor",()=>{
  const q=setup();
  assert.equal(sample(q,gpu).action,"hold");
  const decision=sample(q,gpu);
  assert.equal(decision.reason,"gpu");
  assert.equal(decision.action,"lower");
  assert.equal(decision.settings.reflectionSamples,4);
  assert.equal(decision.settings.resolutionScale,1);
  assert.equal(sample(q,gpu,8).settings.reflectionSamples,2);
  assert.equal(sample(q,gpu,8).settings.resolutionScale,0.9);
  assert.equal(sample(q,gpu,8).settings.resolutionScale,0.8);
  assert.equal(sample(q,gpu,4).atLimit,true);
  assert.equal(q.settings.decorativePoseRate,60);
});
test("CPU bottleneck chooses only approved CPU render controls",()=>{
  const q=setup();
  assert.equal(sample(q,cpu,8).key,"decorativePoseRate");
  assert.equal(q.settings.reflectionSamples,8);
});
test("no GPU inference from frame time, partial sensor or steady data below target",()=>{
  const q=setup();
  for (const s of [{frame_ms:50},{frame_ms:50,cpu_ms:7,gpu_ms:8}]) {
    const r=sample(q,s,8);assert.equal(r.action,"hold");assert.equal(r.reason,"unattributed");
  }
  sample(q,gpu,3);
  assert.equal(q.sample({frame_ms:25}).p95.gpu_ms,null);
  assert.equal(sample(q,gpu).action,"hold");
});
test("sustained recovery at a frame cap, cooldown and control ceilings",()=>{
  const q=setup({cooldownFrames:3});
  sample(q,gpu,8);
  assert.equal(sample(q,cool,3),null);
  assert.equal(sample(q,cool,8).action,"hold");
  assert.equal(sample(q,cool,4).action,"raise");
  assert.equal(q.settings.reflectionSamples,8);
  assert.equal(sample(q,cool,15).action,"hold");
});
test("alternating pressure and lost telemetry do not oscillate or recover early",()=>{
  const q=setup();
  for(let i=0;i<8;i++) assert.equal(sample(q,i%2?gpu:cpu).action,"hold");
  assert.equal(sample(q,gpu).action,"lower");
  assert.equal(sample(q,{frame_ms:16},16).action,"hold");
  sample(q,cool,8); q.resetWindow();
  assert.equal(sample(q,cool,4).action,"hold");
});
test("explicit thermal and memory evidence lower distinct controls and recover in reverse order",()=>{
  const q=setup({memoryBudgetMiB:1024});
  assert.equal(sample(q,{...cool,memory_mib:1220},8).key,"texturePool");
  assert.equal(sample(q,{...cool,thermal:"serious"},8).key,"reflectionSamples");
  assert.equal(sample(q,cool,16).action,"hold");
  assert.equal(sample(q,{...cool,thermal:"nominal"},12).key,"reflectionSamples");
  assert.equal(sample(q,cool,16).action,"hold");
  assert.equal(sample(q,{...cool,memory_mib:750},12).key,"texturePool");
});
test("manual lock, preference round trip, ceiling and isolated results",()=>{
  const q=setup();
  const prefs=q.preferences(); prefs.mode="manual";prefs.ceilings.reflectionSamples=1;
  q.setPreferences(prefs);prefs.ceilings.reflectionSamples=2;
  assert.equal(q.settings.reflectionSamples,4);
  assert.equal(sample(q,gpu,16),null);
  const q2=setup({preferences:JSON.parse(JSON.stringify(q.preferences()))});
  assert.deepEqual(q2.settings,q.settings);
  q2.setPreferences({...q.preferences(),mode:"auto"});
  sample(q2,gpu,8);sample(q2,cool,24);
  assert.equal(q2.settings.reflectionSamples,4);
  assert.equal(q2.preferences().mode,"auto");
});
test("p95 ignores one outlier in a 20-frame window, counts sustained pressure",()=>{
  const q=setup({windowFrames:20});
  sample(q,gpu,1);assert.equal(sample(q,cool,19).p95.frame_ms,cool.frame_ms);
  sample(q,gpu,2);assert.equal(sample(q,cool,18).p95.frame_ms,gpu.frame_ms);
});
test("reject invalid samples, controls, bounds and preferences",()=>{
  const q=setup();
  for(const s of [{},{frame_ms:0},{frame_ms:1,cpu_ms:NaN},{frame_ms:1,gpu_ms:-1},{frame_ms:1,thermal:"?"}])
    assert.throws(()=>q.sample(s));
  for (const opts of [{targetMs:0},{controls:[]},{controls:[controls[0],controls[0]]},{windowFrames:0},
                      {recoveryRatio:1},{overloadRatio:0},{cooldownFrames:-1},{memoryBudgetMiB:Infinity}])
    assert.throws(()=>setup(opts));
  assert.throws(()=>q.setPreferences({mode:"auto",ceilings:{}}));
});
test("host may assume an axis when the platform exposes no timer",()=>{
  const q=setup({assumeAxis:"gpu"});
  const r=sample(q,{frame_ms:25},8);
  assert.deepEqual([r.action,r.reason,r.assumed,r.key],["lower","gpu",true,"reflectionSamples"]);
  // A capped frame gives no evidence of headroom. A much faster frame does.
  assert.equal(sample(q,{frame_ms:16.67},40).action,"hold");
  assert.equal(sample(q,{frame_ms:8},12).action,"raise");
  // A real timer always wins over the assumption.
  assert.equal(sample(q,cpu,8).key,"decorativePoseRate");
  assert.equal(sample(setup({assumeAxis:"gpu"}),{frame_ms:25,cpu_ms:5},8).reason,"unattributed");
  assert.throws(()=>setup({assumeAxis:"memory"}));
});
