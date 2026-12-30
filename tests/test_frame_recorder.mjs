import assert from "node:assert/strict";
import { test } from "node:test";
import { FrameRecorder } from "../nextgen-contextual-tech/assets/runtime/frame-recorder.mjs";
const options = () => ({captureId:"test", source:"fixture", revision:"r", origin:"synthetic",
                         config:{scene:"fixture"}, warmupFrames:1,maxFrames:2});
test("warmup, bounded samples, missing optional metrics and copy", () => {
  const recorder = new FrameRecorder(options());
  assert.equal(recorder.sample(0),false);
  assert.equal(recorder.sample(50),false);
  assert.equal(recorder.sample(66,{draw_calls:0}),true);
  assert.equal(recorder.sample(82,{gpu_ms:null}),true);
  assert.equal(recorder.sample(100),false);
  const capture=recorder.finish();
  assert.equal(capture.frames.length,2);
  assert.deepEqual(capture.frames,[{frame_ms:16,draw_calls:0},{frame_ms:16,gpu_ms:null}]);
  capture.frames[0].frame_ms=999;
  assert.equal(recorder.finish().frames[0].frame_ms,16);
});
test("intentional pause invalidates intervals but keeps real stalls", () => {
  const recorder=new FrameRecorder({...options(),warmupFrames:0,maxFrames:10});
  recorder.sample(10);
  recorder.sample(25);
  recorder.sample(250); // a real stall, not silently discarded
  recorder.invalidate();
  recorder.sample(5000);
  recorder.sample(5016);
  const capture=recorder.finish();
  assert.equal(capture.invalidated_intervals,1);
  assert.deepEqual(capture.frames.map(x=>x.frame_ms),[15,225,16]);
});
test("reject invalid inputs", () => {
  const recorder=new FrameRecorder({...options(),warmupFrames:0});
  assert.throws(()=>recorder.sample(NaN),RangeError);
  recorder.sample(0);
  assert.throws(()=>recorder.sample(0),RangeError);
  assert.throws(()=>recorder.sample(16,{draw_calls:0.5}),RangeError);
  assert.throws(()=>recorder.sample(16,{guess_gpu:4}),TypeError);
  assert.throws(()=>recorder.finish());
});
