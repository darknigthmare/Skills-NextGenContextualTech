import test from "node:test";
import assert from "node:assert/strict";
import {ZoneSimulation, TIERS} from "../nextgen-contextual-tech/assets/runtime/zone-simulation.mjs";

const integrate = ({data,counts,elapsedMs}) => ({
  elapsed:(data.elapsed ?? 0) + elapsedMs,
  workerTime:(data.workerTime ?? 0) + elapsedMs * (counts.workers ?? 0)
});
const setup = (overrides = {}) => new ZoneSimulation({
  zones:[{id:"A",distanceM:0,counts:{workers:10}},{id:"B",distanceM:5000,counts:{workers:2}}],
  settings:{periodsMs:[10,20,50,100]},integrate,...overrides
});
const transfer = {sequence:1,atMs:13,from:"A",to:"B",kind:"workers",count:4};

test("tier changes settle elapsed time once and retain hysteresis", () => {
  const w = setup();
  assert.equal(w.advance(13,{A:31}).steps,1);
  assert.equal(w.read("A").tier,"immediate");
  assert.equal(w.advance(15,{A:35}).transitions[0].to,"near");
  assert.equal(w.read("A").data.elapsed,15);
  assert.equal(w.advance(20,{A:29}).transitions.length,0);
  assert.equal(w.advance(22,{A:24}).transitions[0].to,"immediate");
  assert.equal(w.advance(22,{A:5000}).transitions[0].to,"unloaded");
  assert.equal(w.advance(1000022).steps,0);
  assert.equal(w.read("A").integratedMs,22);
  assert.equal(w.advance(1000022,{A:0}).steps,1);
  assert.equal(w.read("A").data.elapsed,1000022);
  assert.equal(w.advance(1000022).steps,0);
});

test("fixed periods and exact flush across all five tiers", () => {
  const w=setup({zones:[0,80,200,900,5000].map((distanceM,i)=>({id:String(i),distanceM}))});
  assert.deepEqual(w.snapshot().zones.map(z=>z.tier),TIERS);
  assert.equal(w.advance(101).steps,10+5+2+1);
  assert.equal(w.advance(101,{}, {flush:true}).steps,5);
  assert.ok(w.snapshot().zones.every(z=>z.data.elapsed===101));
});

test("migration accounts for both sides on the same instant even offscreen", () => {
  const w=setup();
  w.scheduleTransfer(transfer);
  assert.deepEqual(w.advance(30,{}, {flush:true}).transfers,[{...transfer,moved:4,shortfall:0}]);
  assert.equal(w.read("A").data.workerTime,13*10+17*6);
  assert.equal(w.read("B").data.workerTime,13*2+17*6);
  assert.deepEqual(w.totals(),{workers:12});
  assert.equal(w.advance(30).transfers.length,0);
  assert.throws(()=>w.scheduleTransfer({...transfer,atMs:40}),/sequence/);
});

test("out of order scheduling, deterministic tie break and shortages", () => {
  const w=setup();
  w.scheduleTransfer({...transfer,atMs:20,count:9});
  w.scheduleTransfer({...transfer,sequence:2,atMs:10,count:7});
  w.scheduleTransfer({...transfer,sequence:3,atMs:20,count:3});
  const result=w.advance(30);
  assert.deepEqual(result.transfers.map(e=>[e.sequence,e.moved,e.shortfall]),[[2,7,0],[1,3,6],[3,0,3]]);
  assert.deepEqual(w.totals(),{workers:12});
  assert.equal(w.read("A").counts.workers,0);
});

test("persist partial intervals, tier near boundary, pending and consumed transfers", () => {
  const w=setup();
  w.scheduleTransfer(transfer);
  w.scheduleTransfer({...transfer,sequence:2,atMs:37});
  w.advance(17,{A:32});
  const snapshot=JSON.parse(JSON.stringify(w.snapshot()));
  const restored=ZoneSimulation.restore(snapshot,{integrate});
  assert.deepEqual(restored.snapshot(),snapshot);
  assert.throws(()=>restored.scheduleTransfer({...transfer,atMs:40}),/sequence/);
  w.advance(100,{B:0});
  restored.advance(28); restored.advance(100,{B:0});
  assert.deepEqual(restored.snapshot(),w.snapshot());
  assert.equal(restored.read("B").counts.workers,10);
});

test("step budget failure rolls back events and clock, retry with slices", () => {
  const w=setup({settings:{maxSteps:4,periodsMs:[10,20,50,100]}});
  w.scheduleTransfer(transfer);
  const old=w.snapshot();
  assert.throws(()=>w.advance(100),/budget/);
  assert.deepEqual(w.snapshot(),old);
  for (let i=10;i<=100;i+=10) w.advance(i);
  assert.equal(w.read("B").counts.workers,6);
});

test("failing reducer, nested mutation, invalid data and reentry cannot commit", () => {
  let world;
  for (const integrate of [
    ({counts,data})=>{ counts.workers++;data.bad=true;throw new Error("failed"); },
    ()=>({bad:Infinity}),()=>world.advance(20),()=>world.scheduleTransfer(transfer),()=>Promise.resolve({})
  ]) {
    world=setup({integrate});
    const before=world.snapshot();
    assert.throws(()=>world.advance(100));
    assert.deepEqual(world.snapshot(),before);
  }
});

test("copies returned states, settings and transfer arguments", () => {
  const w=setup();
  const e={...transfer};
  w.scheduleTransfer(e);e.count=10;
  w.snapshot().zones[0].counts.workers=0;
  w.read("A").counts.workers=99;
  assert.equal(w.advance(20).transfers[0].moved,4);
  assert.equal(w.read("A").counts.workers,6);
});

test("invalid migration, time, counts, save corruption and boundaries rejected", () => {
  const w=setup(); w.advance(10);
  for (const e of [{to:"A"},{atMs:5},{kind:""},{count:-2},{from:"Z"},{sequence:0}])
    assert.throws(()=>w.scheduleTransfer({...transfer,...e}));
  for (const t of [NaN,8,2.5,Infinity]) assert.throws(()=>w.advance(t));
  assert.throws(()=>w.advance(20,{C:20}));
  assert.throws(()=>setup({settings:{bandsM:[1,2,3,4],marginM:1}}));
  assert.throws(()=>setup({zones:[{id:"X",distanceM:0,counts:{x:-1}}]}));
  w.scheduleTransfer(transfer);
  for (const corrupt of [
    s=>s.version++,s=>s.zones[0].integratedMs++,s=>s.zones[0].tier="far",
    s=>s.pending.push(s.pending[0]),s=>s.lastSequence--,s=>delete s.settings.maxSteps
  ]) {
    const s=w.snapshot();corrupt(s);
    assert.throws(()=>ZoneSimulation.restore(s,{integrate}));
  }
});

test("restore requires the same reducer policy and preserves a count-only world",()=>{
  assert.throws(()=>ZoneSimulation.restore(setup().snapshot()),/reducer/);
  const populationOnly=setup({integrate:undefined});
  const restored=ZoneSimulation.restore(populationOnly.snapshot());
  restored.scheduleTransfer(transfer);
  restored.advance(20);
  assert.deepEqual(restored.totals(),{workers:12});
  assert.equal(restored.read("B").counts.workers,6);
});

test("persistent large jumps preserve timeline after migration across multiple zones",()=>{
  const w=setup({zones:Array.from({length:100},(_,i)=>({id:String(i),distanceM:5000,counts:{workers:20}}))});
  for(let i=0;i<100;i++)
    w.scheduleTransfer({...transfer,sequence:i+1,atMs:i*1000,from:String(i),to:String((i+1)%100),count:2});
  const end=24*3600*1000;
  const result=w.advance(end,{}, {flush:true});
  assert.equal(result.transfers.length,100);
  assert.deepEqual(w.totals(),{workers:2000});
  assert.equal(w.snapshot().zones.reduce((sum,z)=>sum+z.data.workerTime,0),2000*end);
  assert.equal(result.steps,298);
});
