import test from "node:test";
import assert from "node:assert/strict";
import {ZoneSimulation} from "../nextgen-contextual-tech/assets/runtime/zone-simulation.mjs";

const zones=[{id:"A",distanceM:0,counts:{workers:10}},
  {id:"B",distanceM:200,counts:{workers:5}},{id:"C",distanceM:5000,counts:{workers:2}}];
const setup=(extra={})=>new ZoneSimulation({zones,settings:{periodsMs:[10,20,50,100]},...extra});
const move=(sequence,atMs,from="A",to="C")=>({sequence,atMs,from,to,kind:"workers",count:2});

test("forecast matches real reducer steps across transfers, tiers, partial intervals and flush",()=>{
  let calls=0;
  const w=setup({integrate:({data,elapsedMs})=>{calls++;return {elapsed:(data.elapsed??0)+elapsedMs};}});
  w.scheduleTransfer(move(1,13));w.scheduleTransfer(move(2,37,"C","B"));
  for(const [to,distances,options] of [[11,{},{}],[25,{B:0},{}],[50,{A:5000},{}],[123,{}, {flush:true}]]) {
    const before=w.snapshot(), priorCalls=calls;
    const d=w.diagnostics(to,distances,options);
    assert.equal(calls,priorCalls);assert.deepEqual(w.snapshot(),before);
    const actual=w.advance(to,distances,options);
    assert.equal(d.requiredSteps,actual.steps);
    assert.equal(calls-priorCalls,d.requiredSteps);
    assert.equal(d.dueTransfers,actual.transfers.length);
    for(const z of d.zones) {
      assert.equal(z.integratedMsAfter,w.read(z.id).integratedMs);
      assert.equal(z.tierAfter,w.read(z.id).tier);
    }
    assert.deepEqual(w.totals(),{workers:17});
  }
});

test("over-budget forecast preserves transfers, clock and population without invoking reducer",()=>{
  const w=setup({settings:{periodsMs:[10,20,50,100],maxSteps:4},
                 integrate:()=>{throw new Error("must not run during diagnostics");}});
  w.scheduleTransfer(move(1,13));
  const before=w.snapshot(), d=w.diagnostics(100);
  assert.equal(d.overBudget,true);assert.ok(d.requiredSteps>4);
  assert.equal(d.remainingBudgetSteps,0);
  assert.deepEqual(w.snapshot(),before);assert.deepEqual(w.totals(),{workers:17});
});

test("deferred unloaded backlog is explicit and flush prediction settles one interval",()=>{
  const w=new ZoneSimulation({zones:[{id:"far",distanceM:5000,counts:{people:5}}]});
  w.advance(1000000);
  const d=w.diagnostics();
  assert.equal(d.currentBacklogMs,1000000);assert.equal(d.requiredSteps,0);
  assert.equal(d.remainingBacklogMs,1000000);
  const flush=w.diagnostics(w.nowMs,{}, {flush:true});
  assert.equal(flush.requiredSteps,1);assert.equal(flush.remainingBacklogMs,0);
  assert.equal(w.read("far").integratedMs,0);
  assert.deepEqual(w.totals(),{people:5});
});

test("huge forecast is bounded arithmetic and reports exact counts beyond safe number range",()=>{
  const w=new ZoneSimulation({zones:[{id:"a",distanceM:0},{id:"b",distanceM:0}],
                             settings:{periodsMs:[1,2,3,4],maxSteps:1}});
  const saved=w.snapshot();
  const d=w.diagnostics(Number.MAX_SAFE_INTEGER);
  assert.equal(d.requiredSteps,null);
  assert.equal(d.requiredStepsDecimal,String(2n*BigInt(Number.MAX_SAFE_INTEGER)));
  assert.equal(d.overBudget,true);assert.deepEqual(w.snapshot(),saved);
  assert.doesNotThrow(()=>JSON.stringify(d));
});

test("same-timestamp transfers and transition-to-loaded forecasts match execution",()=>{
  const w=setup();w.scheduleTransfer(move(1,0));w.scheduleTransfer(move(2,0));
  const d=w.diagnostics(0,{C:0});
  assert.equal(d.requiredSteps,0);assert.equal(d.dueTransfers,2);
  assert.equal(w.advance(0,{C:0}).steps,d.requiredSteps);
  assert.deepEqual(w.totals(),{workers:17});
});

test("invalid diagnostics inputs reject without modifying state",()=>{
  const w=setup();w.advance(10);const saved=w.snapshot();
  for(const args of [[9],[Infinity],[11.5],[20,{missing:1}],[20,{A:-1}],[20,{}, {flush:"yes"}],
                    [20,{}, {typo:true}],[20,{},null]]) assert.throws(()=>w.diagnostics(...args));
  assert.deepEqual(w.snapshot(),saved);
});

