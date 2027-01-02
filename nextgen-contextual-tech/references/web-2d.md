# Small 2D and Canvas browser games

For a game drawn with Canvas 2D, or a small WebGL sprite game. Check the causes in this order: most slow small games need the first four, not WebGPU or WebAssembly.

## Causes to look for

| Look for in the code | Consequence | Usual fix |
| --- | --- | --- |
| One simulation step per `requestAnimationFrame` call | Twice as fast at 120 Hz | Fixed timestep |
| `filter`, `find` or a second loop over all entities inside the entity loop | Cost grows with the square of the count | Uniform grid |
| `shadowBlur`, `filter`, gradients or composed paths drawn per object | Same pixels recomputed every frame | Pre-rendered sprite |
| Everything drawn, including objects outside the screen | Wasted drawing that grows as objects scatter | Skip a sprite whose whole box, glow included, is off screen |
| Objects, arrays or closures created per entity per frame | Garbage collection stalls | Reused buffers |
| Mouse events only, fixed canvas size | Unplayable on a phone | Pointer events, scaled viewport |

Measure which one dominates before fixing: with a few hundred objects, a quadratic search may cost nothing.

## Fixed timestep

```js
const STEP = 1000 / 60;             // the rate the game was tuned at
let last = null, acc = 0;
function frame(t) {
  if (last === null) last = t;
  acc += Math.min(t - last, 250);   // a hidden tab must not trigger thousands of steps
  last = t;
  while (acc >= STEP - 1) { step(world); acc -= STEP; }
  render(ctx, world);
  requestAnimationFrame(frame);
}
```

Keep the rate the gameplay was tuned at, or every speed changes. If one step costs more than `STEP`, the loop can never catch up: fix the step cost first. On a display faster than 60 Hz, motion stays at 60 positions per second; interpolate between the last two states at draw time only if the art direction benefits.

The 1 ms tolerance absorbs timestamp jitter: without it, a real 60 Hz screen can alternate between no step and two steps. `acc` may then be slightly negative, which is harmless.

## Neighbor search

Use cells as wide as the search radius and visit the nine surrounding cells. Two traps change gameplay:
- **Order.** A floating-point sum depends on the order of its terms. To stay bit-identical, visit neighbors in the original index order: collect the candidate indexes from the nine cells, sort them (or mark them in a reused bit array), then apply the original distance test.
- **Mutation.** If the original loop moves entities while it searches, later entities see new positions. Keep the grid in step with each move, or accept and announce a behavior change.

In a hot search loop, read positions from `Float64Array` copies instead of objects. Use `Float64Array`, not `Float32Array`, to stay bit-identical, and update the copy whenever an entity moves.

Check the cost after a long session too: entities that gather or drift away change the density, and with it the cost.

## Pixel art and effects

- Round positions when drawing, never in the simulation: rounding state changes the physics.
- Use `image-rendering: pixelated` on the canvas and `imageSmoothingEnabled = false` for scaled sprites. Prefer whole-number scales when the screen allows it, counted in physical pixels: choose the largest whole `k` for which the canvas fits, with a CSS width of `WIDTH * k / devicePixelRatio`. Recompute it on `resize`.
- Draw a repeated glow once per variant (color, state) on an offscreen canvas, then use `drawImage` at rounded coordinates. Leave a margin of at least twice the blur radius around the shape.
- An effect drawn at fractional positions cannot match a sprite drawn at whole ones. Compare against the original renderer fed with rounded positions, and say so in the report. Recipe: on one page, import both versions as modules, advance one world, draw it with the new renderer, draw a copy with rounded positions with the old one, and compare `getImageData`.

## Touch and screen

Listen to `pointerdown` and `pointermove`, plus `pointerup` and `pointercancel` when a press holds a state to release; set `touch-action: none` on the canvas; convert with `getBoundingClientRect()`. Add the viewport meta tag. Limit the canvas by width **and** height; `100vw` alone overflows in landscape. Then run `bench_web.mjs phone`.

## Measure and prove

Keep the original in its own folder, then run from any directory:

```bash
node scripts/bench_web.mjs cadence OLD
node scripts/bench_web.mjs cadence NEW
node scripts/bench_web.mjs compare OLD NEW --hz 60 --seconds 5
node scripts/bench_web.mjs phone NEW --out screens
node scripts/bench_web.mjs capture OLD --tag before --out captures --pointer 62%,55%
node scripts/bench_web.mjs capture NEW --tag after --out captures --pointer 62%,55%
python -B scripts/evaluate_runtime.py --before captures/before-x1-*.json --after captures/after-x1-*.json --budgets budgets.json
```

Write `budgets.json` before the first capture, from `assets/runtime/runtime-budgets.example.json`; the bench provides `frame_ms` and `cpu_ms` only, so remove the memory gate. Chromium reports 16.7 or 16.8 ms at a perfect 60 Hz: use 17.5 rather than 16.67 for `frame_ms.p95`. Without a project value, half a frame (8 ms) is a reasonable `cpu_ms.p95` budget.

**`cpu_ms` does not see all the drawing.** Canvas 2D may postpone `shadowBlur`, filters and large copies until after the callback, so an expensive glow can look free. Before clearing an effect, capture once more with `--raster yes`, which forces the drawing inside the measurement. Use these files to find the cause and compare versions with each other, not against a budget: reading pixels back has its own cost.

Use `--cpu 4` for a second series that approximates a slow phone, and evaluate it separately (`before-x4-*.json`): configurations cannot be mixed. Decide before measuring whether that series must meet the budget or is only informative. To find which part dominates, time `step` and `render` separately with `performance.now()` in a copy of the game, and call `ctx.getImageData(0, 0, 1, 1)` before stopping the `render` timer.

- `cadence` drives the clock by hand and compares the final image at 30, 60 and 120 Hz. Exit code 1 means that the game depends on the refresh rate. A variable timestep also fails: its result really does differ.
- `compare` shows how far the new version drifts from the old one. Exit code 1 calls for an explanation, not always a fix: a rounded position is a known change, a different trajectory is a regression. Correcting the loop also shifts the number of steps: an original that steps at load or on its first frame is one or two steps ahead. Check that first at equal step counts: count the extra steps in the old code, then add them to the new version, for example `compare OLD NEW --offset 2`.
- `phone` emulates a touch screen in portrait and landscape, saves screenshots in `--out`, and fails if the canvas overflows or a finger drag changes nothing.
- Without `--pointer`, the bench blocks stray mouse moves, so the player stays at its initial position.
- Simulation timers such as `setInterval` are not driven by the manual clock. Randomness is seeded; network and audio are not controlled.
- To prove that an optimized `step` is equivalent, run old and new from the same seeded state for several hundred steps in the project's tests and compare every field.

Headless Chromium usually renders in software. Throttling slows the main thread, not a phone's GPU, memory or heat. Report real phones, Safari and Firefox as untested unless they were tested.

## What to refuse

WebGL2, WebGPU, WebAssembly, workers and a new engine are worth considering only when the measured budget still fails after the causes above are fixed. Measure which part is still too slow first: WebGL2 sprite batching helps drawing, WebAssembly or a worker helps simulation. WebGL2 is usually the first candidate for drawing because its support is the widest. All of them change the architecture: propose them with the numbers and wait for approval. Say so to a user who asks for "the best technologies", with the numbers.

Sources: [Canvas optimization](https://developer.mozilla.org/en-US/docs/Web/API/Canvas_API/Tutorial/Optimizing_canvas), [requestAnimationFrame](https://developer.mozilla.org/en-US/docs/Web/API/Window/requestAnimationFrame), [pointer events](https://developer.mozilla.org/en-US/docs/Web/API/Pointer_events), [fixed timestep](https://gafferongames.com/post/fix_your_timestep/).
