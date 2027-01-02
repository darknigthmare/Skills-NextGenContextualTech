import test from "node:test";
import assert from "node:assert/strict";
import {AdaptiveQuality} from "../nextgen-contextual-tech/assets/runtime/adaptive-quality.mjs";

const controls = [{key:"reflections",levels:[1,2,4],affects:["gpu","thermal"]},
                  {key:"texturePool",levels:[128,256],affects:["memory"]}];
const setup = (extra={}) => new AdaptiveQuality({targetMs:16,controls,windowFrames:3,
  downWindows:2,upWindows:3,cooldownFrames:4,memoryBudgetMiB:1024,...extra});
const hot = {frame_ms:25,cpu_ms:8,gpu_ms:22,memory_mib:500};
const cool = {frame_ms:16,cpu_ms:5,gpu_ms:5,memory_mib:500};
const feed = (q,s,n) => {let result;for(let i=0;i<n;i++) result=q.sample(s);return result;};
const json = x => JSON.parse(JSON.stringify(x));

test("full state round trip preserves settings, preferences, debt and cooldown",()=>{
  const q=setup(); feed(q,hot,6); feed(q,cool,1);
  const saved=json(q.snapshot());
  assert.equal(saved.cooldown,3); assert.equal(saved.debt.length,1);
  const restored=AdaptiveQuality.restore(saved);
  assert.deepEqual(restored.snapshot(),saved);
  assert.deepEqual(restored.settings,q.settings);
  assert.deepEqual(restored.preferences(),q.preferences());
  for(let i=0;i<30;i++) assert.deepEqual(restored.sample(cool),q.sample(cool));
  assert.deepEqual(restored.snapshot(),q.snapshot());
});

test("partial window and pressure streak survive JSON restore",()=>{
  const q=setup(); feed(q,hot,4);
  assert.equal(q.snapshot().samples.length,1);
  assert.equal(q.snapshot().streak,1);
  const restored=AdaptiveQuality.restore(json(q.snapshot()));
  assert.deepEqual(restored.sample(hot),q.sample(hot));
  assert.equal(restored.sample(hot).action,"lower");
  assert.equal(q.sample(hot).action,"lower");
  assert.deepEqual(restored.snapshot(),q.snapshot());
});

test("missing sensor samples normalize to null without changing decisions",()=>{
  const q=setup(); q.sample({frame_ms:25});
  const saved=json(q.snapshot());
  assert.equal(saved.samples[0].gpu_ms,null);
  const restored=AdaptiveQuality.restore(saved);
  assert.deepEqual(feed(restored,hot,2),feed(q,hot,2));
  assert.deepEqual(restored.snapshot(),q.snapshot());
});

test("manual preferences remain locked and returned snapshots are isolated",()=>{
  const q=setup({preferences:{mode:"manual",ceilings:{reflections:1,texturePool:0}}});
  const saved=q.snapshot(), restored=AdaptiveQuality.restore(saved);
  saved.preferences.ceilings.reflections=2; saved.indices.reflections=2;
  saved.controls[0].levels[1]=999; saved.policy.targetMs=100;
  assert.deepEqual(restored.settings,{reflections:2,texturePool:128});
  assert.equal(restored.sample(hot),null);
  assert.deepEqual(restored.snapshot(),q.snapshot());
});

test("resetWindow state with remaining adaptation debt restores",()=>{
  const q=setup();feed(q,hot,6);q.resetWindow();
  const restored=AdaptiveQuality.restore(json(q.snapshot()));
  assert.deepEqual(restored.snapshot(),q.snapshot());
  assert.equal(restored.snapshot().debt.length,1);
});

test("corrupt version, settings, debt, counters, samples and policy reject",()=>{
  const q=setup();feed(q,hot,6);
  for(const corrupt of [
    s=>s.version++,s=>delete s.policy.targetMs,s=>s.policy.extra=true,s=>s.indices.reflections++,
    s=>s.debt[0].axis="cpu",s=>s.debt[0].key="missing",s=>s.debt.push(...Array(100).fill(s.debt[0])),
    s=>s.cooldown=-1,s=>s.cooldown=5,s=>s.serial=Infinity,s=>s.serial=0,s=>s.streak=2,
    s=>s.samples.push({frame_ms:1,cpu_ms:null,gpu_ms:null,memory_mib:null,thermal:null}),
    s=>s.preferences.mode="manual",s=>s.extra=true,s=>s.previous="unknown",s=>s.previous=null,
    s=>s.controls[0].levels[0]="x".repeat(257)
  ]) {
    const saved=json(q.snapshot());corrupt(saved);
    assert.throws(()=>AdaptiveQuality.restore(saved));
  }
});

test("restoring sample counter at safe integer limit cannot overflow on sample",()=>{
  const saved=setup().snapshot();saved.serial=Number.MAX_SAFE_INTEGER;
  const q=AdaptiveQuality.restore(saved), before=q.snapshot();
  assert.throws(()=>q.sample(hot),/overflow/);
  assert.deepEqual(q.snapshot(),before);
});


test("assumed axis survives restore and older snapshots without it stay readable",()=>{
  const controls=[{key:"scale",levels:[0.5,1],affects:["gpu"]}];
  const saved=new AdaptiveQuality({targetMs:16,controls,assumeAxis:"gpu"}).snapshot();
  assert.equal(AdaptiveQuality.restore(saved).snapshot().policy.assumeAxis,"gpu");
  delete saved.policy.assumeAxis;
  assert.equal(AdaptiveQuality.restore(saved).snapshot().policy.assumeAxis,null);
  saved.policy.assumeAxis="memory";
  assert.throws(()=>AdaptiveQuality.restore(saved));
});
