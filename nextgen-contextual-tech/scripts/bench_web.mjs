#!/usr/bin/env node
/* Measure or compare an unmodified browser game in headless Chromium. Needs Playwright.

   node bench_web.mjs capture DIR --tag before --out captures [--cpu 4 --runs 3 --frames 150 --warmup 30 --raster yes]
   node bench_web.mjs cadence DIR [--hz 30,60,120 --seconds 5]
   node bench_web.mjs compare OLD NEW [--hz 60 --seconds 5 --tolerance 0 --offset 0]
   node bench_web.mjs phone DIR --out screens [--seconds 1]

   capture : real frames; writes files accepted by evaluate_runtime.py.
             --raster yes forces a 2D canvas to finish drawing inside cpu_ms (blur is otherwise invisible there).
   cadence : hand-driven clock; does the same duration give the same image at every refresh rate?
   compare : hand-driven clock; does the new version draw the same image as the old one?
             --offset N gives the new version N more frames (negative: fewer), to compare equal step counts.
   phone   : emulated phone, portrait and landscape; does the canvas fit, does a finger drag change the image?
   Shared options: --page index.html --viewport 960x540 --seed 7 --selector canvas
   --pointer X,Y in page pixels, or X%,Y% of the canvas (keeps its meaning when the layout changes)
   Exit codes: 0 done or identical, 1 images differ or the phone check fails, 2 unusable input or page. */
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import {execFileSync} from 'node:child_process';
import {createRequire} from 'node:module';

// Playwright may be a project or global package, which a plain import would not find.
const require = createRequire(import.meta.url);

const TYPES = {'.html': 'text/html', '.js': 'text/javascript', '.mjs': 'text/javascript', '.css': 'text/css',
  '.json': 'application/json', '.wasm': 'application/wasm', '.svg': 'image/svg+xml', '.png': 'image/png',
  '.jpg': 'image/jpeg', '.webp': 'image/webp', '.ogg': 'audio/ogg', '.mp3': 'audio/mpeg'};
const DEFAULTS = {page: 'index.html', viewport: '960x540', seed: '7', selector: 'canvas', pointer: '', cpu: '1', runs: '3',
  frames: '150', warmup: '30', tag: '', out: 'captures', hz: '', seconds: '5', tolerance: '0', offset: '0', raster: 'no'};

class Unusable extends Error {}

function parse(argv) {
  const [mode, ...rest] = argv, dirs = [], o = {...DEFAULTS};
  for (let i = 0; i < rest.length; i++) {
    if (!rest[i].startsWith('--')) { dirs.push(path.resolve(rest[i])); continue; }
    const key = rest[i].slice(2);
    if (!(key in DEFAULTS) || rest[i + 1] === undefined) throw new Unusable('unknown or incomplete option: ' + rest[i]);
    o[key] = rest[++i];
  }
  const wanted = {capture: 1, cadence: 1, phone: 1, compare: 2}[mode];
  if (!wanted || dirs.length !== wanted) throw new Unusable('usage: capture DIR --tag NAME | cadence DIR | compare OLD NEW | phone DIR');
  for (const d of dirs) if (!fs.existsSync(path.join(d, o.page))) throw new Unusable('page not found: ' + path.join(d, o.page));
  const positive = (key, integer) => {
    const n = Number(o[key]);
    if (!(n > 0) || !Number.isFinite(n) || (integer && !Number.isInteger(n))) throw new Unusable('invalid --' + key);
    o[key] = n;
  };
  for (const k of ['runs', 'frames', 'warmup', 'seed']) positive(k, true);
  for (const k of ['cpu', 'seconds']) positive(k, false);
  o.tolerance = Number(o.tolerance);
  o.offset = Number(o.offset);
  if (!Number.isInteger(o.offset) || (o.offset && mode !== 'compare')) throw new Unusable('invalid --offset: whole number, compare only');
  if (!['yes', 'no'].includes(o.raster) || (o.raster === 'yes' && mode !== 'capture')) throw new Unusable('invalid --raster: yes or no, capture only');
  o.size = o.viewport.split('x').map(Number);
  o.hz = (o.hz || (mode === 'cadence' ? '30,60,120' : '60')).split(',').map(Number);
  if (o.size.length !== 2 || [...o.size, ...o.hz].some(n => !Number.isInteger(n) || n <= 0) || !(o.tolerance >= 0))
    throw new Unusable('invalid --viewport, --hz or --tolerance');
  if (o.pointer && !/^\d+(\.\d+)?(%?),\d+(\.\d+)?\2$/.test(o.pointer)) throw new Unusable('invalid --pointer: X,Y or X%,Y%');
  if (mode === 'cadence' && o.hz.length < 2) throw new Unusable('cadence needs at least two --hz values');
  if (mode === 'capture' && !/^[\w.-]+$/.test(o.tag)) throw new Unusable('capture needs --tag NAME');
  return {mode, dirs, o};
}

function serve(root) {
  const real = fs.realpathSync(root);
  return new Promise(done => {
    const server = http.createServer((req, res) => {
      let file;
      try {
        file = fs.realpathSync(path.join(real, decodeURIComponent(req.url.split('?')[0])));
        if (file !== real && !file.startsWith(real + path.sep)) throw 0;
        const body = fs.readFileSync(file);
        res.writeHead(200, {'content-type': TYPES[path.extname(file).toLowerCase()] || 'application/octet-stream'});
        res.end(body);
      } catch { res.writeHead(404); res.end(); }
    }).listen(0, '127.0.0.1', () => done({url: `http://127.0.0.1:${server.address().port}/`, close: () => server.close()}));
  });
}

// Injected before the page's own scripts.
function seeded(seed) {
  let s = seed % 2147483647 || 1;
  Math.random = () => (s = (s * 16807) % 2147483647) / 2147483647;
}
// Chromium may send a stray mouse event at (0,0) while a page loads, which would move the player in some runs only.
function guardInput() {
  const names = ['pointermove', 'pointerover', 'pointerenter', 'pointerrawupdate', 'mousemove', 'mouseover', 'mouseenter'];
  for (const name of names) window.addEventListener(name, e => { if (!window.__input) e.stopImmediatePropagation(); }, true);
}
function recordFrames([selector, raster]) {
  const raf = window.requestAnimationFrame.bind(window), rec = window.__bench = {t: [], cpu: []};
  let last = -1;
  // Several callbacks can share one frame: add their cost instead of counting extra frames.
  window.requestAnimationFrame = f => raf(t => {
    const start = performance.now();
    f(t);
    if (raster) document.querySelector(selector)?.getContext('2d')?.getImageData(0, 0, 1, 1);
    const cost = performance.now() - start;
    if (t === last) rec.cpu[rec.cpu.length - 1] += cost;
    else { rec.t.push(t); rec.cpu.push(cost); last = t; }
  });
}
function manualClock() {
  let now = 0, queue = new Map(), id = 0;
  const epoch = 1.7e12;
  performance.now = () => now;
  Date.now = () => epoch + now;
  window.requestAnimationFrame = f => { queue.set(++id, f); return id; };
  window.cancelAnimationFrame = n => queue.delete(n);
  window.__pump = t => {
    now = t;
    const run = queue; queue = new Map();
    run.forEach(f => f(t));
    return run.size;
  };
}

async function locate(page, o, point) {
  const [x, y] = point.split(',').map(parseFloat);
  if (!point.includes('%')) return [x, y];
  const box = await page.locator(o.selector).first().boundingBox({timeout: 2000}).catch(() => null);
  if (!box) throw new Unusable('no visible canvas matches ' + o.selector);
  return [box.x + box.width * x / 100, box.y + box.height * y / 100];
}

async function open(browser, url, o, scripts, device = {}) {
  const page = await browser.newPage({viewport: {width: o.size[0], height: o.size[1]}, ...device});
  page.problems = [];
  page.on('pageerror', e => page.problems.push(e.message));
  await page.addInitScript(seeded, o.seed);
  await page.addInitScript(guardInput);
  for (const [script, value] of scripts) await page.addInitScript(script, value);
  await page.goto(url + o.page, {waitUntil: 'load'});
  if (o.pointer) {
    const target = await locate(page, o, o.pointer);
    await page.evaluate(() => { window.__input = true; });
    await page.mouse.move(...target);
  }
  return page;
}

async function finalImage(browser, dir, hz, o, extra = 0) {
  const server = await serve(dir);
  const page = await open(browser, server.url, o, [[manualClock]]);
  try {
    // Modules and decoded assets may start the loop after load.
    await page.waitForTimeout(200);
    const result = await page.evaluate(([hz, seconds, selector, extra]) => {
      const n = Math.round(hz * seconds) + extra; let called = 0;
      for (let i = 0; i <= n; i++) called += window.__pump(i * 1000 / hz);
      const c = document.querySelector(selector);
      return {called, image: c && c.toDataURL ? c.toDataURL() : null};
    }, [hz, o.seconds, o.selector, extra]);
    if (page.problems.length) throw new Unusable('page error: ' + page.problems[0]);
    if (!result.called) throw new Unusable('no requestAnimationFrame callback: this page has no measurable loop');
    if (!result.image) throw new Unusable('no canvas matches ' + o.selector);
    return result.image;
  } finally { await page.close(); server.close(); }
}

async function difference(browser, a, b, tolerance) {
  const page = await browser.newPage();
  try {
    return await page.evaluate(async ([a, b, tolerance]) => {
      const read = async src => {
        const i = new Image(); i.src = src; await i.decode();
        const c = document.createElement('canvas'); c.width = i.width; c.height = i.height;
        const x = c.getContext('2d'); x.drawImage(i, 0, 0);
        return x.getImageData(0, 0, c.width, c.height);
      };
      const [p, q] = [await read(a), await read(b)];
      if (p.width !== q.width || p.height !== q.height) return {size_mismatch: [[p.width, p.height], [q.width, q.height]], changed_pixels: p.width * p.height};
      let changed = 0, max = 0;
      for (let i = 0; i < p.data.length; i += 4) {
        let d = 0;
        for (let k = 0; k < 4; k++) d = Math.max(d, Math.abs(p.data[i + k] - q.data[i + k]));
        if (d > tolerance) changed++;
        max = Math.max(max, d);
      }
      return {changed_pixels: changed, total_pixels: p.width * p.height, max_channel_difference: max};
    }, [a, b, tolerance]);
  } finally { await page.close(); }
}

async function phone(browser, dir, o) {
  fs.mkdirSync(o.out, {recursive: true});
  const server = await serve(dir), rows = [];
  const pump = (page, from, to) => page.evaluate(([from, to, selector]) => {
    for (let i = from; i <= to; i++) window.__pump(i * 1000 / 60);
    return document.querySelector(selector)?.toDataURL?.() ?? null;
  }, [from, to, o.selector]);
  try {
    for (const [name, width, height] of [['portrait', 390, 844], ['landscape', 844, 390]]) {
      const images = [], n = Math.ceil(o.seconds * 60);
      let box, scroll;
      for (const touch of [false, true]) {
        const page = await open(browser, server.url, {...o, pointer: ''}, [[manualClock]],
          {viewport: {width, height}, hasTouch: true, isMobile: true, deviceScaleFactor: 2});
        await page.waitForTimeout(200);
        await pump(page, 0, 1);
        box = await page.locator(o.selector).first().boundingBox({timeout: 2000}).catch(() => null);
        if (!box) throw new Unusable('no visible canvas matches ' + o.selector);
        scroll = await page.evaluate(() => [document.documentElement.scrollWidth, document.documentElement.scrollHeight, innerWidth, innerHeight]);
        if (touch) {
          const cdp = await page.context().newCDPSession(page);
          await page.evaluate(() => { window.__input = true; });
          const at = k => [{x: Math.min(width - 1, box.x + box.width * k), y: Math.min(height - 1, box.y + box.height * k)}];
          await cdp.send('Input.dispatchTouchEvent', {type: 'touchStart', touchPoints: at(.5)});
          for (let k = .55; k < .85; k += .05) await cdp.send('Input.dispatchTouchEvent', {type: 'touchMove', touchPoints: at(k)});
          await page.waitForTimeout(150); // move events reach the page with the next real frame
        }
        images.push(await pump(page, 2, n));
        if (page.problems.length) throw new Unusable('page error: ' + page.problems[0]);
        if (touch) await page.screenshot({path: path.join(o.out, name + '.png')});
        await page.close();
      }
      if (!images[0]) throw new Unusable('no canvas matches ' + o.selector);
      const fits = box.x >= -1 && box.y >= -1 && box.x + box.width <= scroll[2] + 1 && box.y + box.height <= scroll[3] + 1;
      rows.push({name, viewport: [width, height], layout: scroll.slice(2), canvas: [box.x, box.y, box.width, box.height].map(Math.round),
        fits, page_overflow: scroll[0] > scroll[2] + 1 || scroll[1] > scroll[3] + 1, drag_changes_image: images[0] !== images[1]});
    }
  } finally { server.close(); }
  const ok = rows.every(r => r.fits && !r.page_overflow && r.drag_changes_image && r.layout[0] === r.viewport[0]);
  console.log(JSON.stringify({mode: 'phone', ok, screens: rows, note: 'Emulation only. layout wider than viewport means the viewport meta tag is missing.'}));
  return ok ? 0 : 1;
}

const at = (list, p) => +[...list].sort((x, y) => x - y)[Math.ceil(p * list.length) - 1].toFixed(2);

async function capture(browser, dir, o) {
  fs.mkdirSync(o.out, {recursive: true});
  const server = await serve(dir), need = o.warmup + o.frames + 1;
  try {
    for (let run = 1; run <= o.runs; run++) {
      const page = await open(browser, server.url, o, [[recordFrames, [o.selector, o.raster === 'yes']]]);
      const cdp = await page.context().newCDPSession(page);
      await cdp.send('Emulation.setCPUThrottlingRate', {rate: o.cpu});
      // Playwright polls with requestAnimationFrame by default, which would add callbacks to the measured loop.
      await page.waitForFunction(() => window.__bench.t.length > 0, null, {polling: 250, timeout: 10000})
        .catch(() => { throw new Unusable('no requestAnimationFrame callback: this page has no measurable loop'); });
      await page.waitForFunction(n => window.__bench.t.length >= n, need, {polling: 250, timeout: 0});
      if (o.raster === 'yes' && !await page.evaluate(s => !!document.querySelector(s)?.getContext?.('2d'), o.selector))
        throw new Unusable('--raster needs a 2D canvas matching ' + o.selector);
      const {t, cpu} = await page.evaluate(() => window.__bench);
      if (page.problems.length) throw new Unusable('page error: ' + page.problems[0]);
      const frames = [];
      for (let i = o.warmup + 1; i < need; i++) frames.push({frame_ms: t[i] - t[i - 1], cpu_ms: cpu[i]});
      const id = `${o.tag}-x${o.cpu}${o.raster === 'yes' ? '-raster' : ''}-${String(run).padStart(2, '0')}`, file = path.join(o.out, id + '.json');
      fs.writeFileSync(file, JSON.stringify({
        version: 1, capture_id: id, source: 'bench-web-raf', revision: o.tag, origin: 'runtime',
        warmup_frames: o.warmup, invalidated_intervals: 0,
        config: {
          scene: `${o.page}, initial state`,
          hardware: `${os.cpus()[0]?.model || 'unknown CPU'}, ${os.cpus().length} cores, headless Chromium ${browser.version()}`,
          resolution: o.size, settings: {quality: 'page default', vsync: 'browser default', frame_cap: 'requestAnimationFrame', cpu_throttle: o.cpu, forced_raster: o.raster},
          build_mode: 'as served', camera_path: o.pointer ? 'pointer fixed at ' + o.pointer : 'no input', seed: o.seed,
          clock: 'requestAnimationFrame timestamp', measurement_scope: 'frame_ms: callback interval; cpu_ms: callback duration, ' + (o.raster === 'yes' ? 'canvas drawing forced, readback included' : 'deferred canvas drawing not included')},
        frames}));
      const F = frames.map(f => f.frame_ms), C = frames.map(f => f.cpu_ms);
      console.log(JSON.stringify({file, frame_ms: {p50: at(F, .5), p95: at(F, .95), p99: at(F, .99)}, cpu_ms: {p50: at(C, .5), p95: at(C, .95), p99: at(C, .99)}}));
      await page.close();
    }
  } finally { server.close(); }
  return 0;
}

async function main() {
  const {mode, dirs, o} = parse(process.argv.slice(2));
  let chromium;
  const globalRoot = () => execFileSync('npm', ['root', '-g'], {encoding: 'utf8', shell: process.platform === 'win32'}).trim();
  for (const from of [() => 'playwright', () => path.join(process.cwd(), 'node_modules/playwright'), () => path.join(globalRoot(), 'playwright')]) {
    try { ({chromium} = require(from())); break; } catch { /* try the next location */ }
  }
  if (!chromium) throw new Unusable('Playwright not found here, in the current project or among global packages. Install it, or set NODE_PATH to its node_modules folder.');
  const browser = await chromium.launch();
  try {
    if (mode === 'capture') return await capture(browser, dirs[0], o);
    if (mode === 'phone') return await phone(browser, dirs[0], o);
    if (mode === 'compare') {
      const [a, b] = [await finalImage(browser, dirs[0], o.hz[0], o), await finalImage(browser, dirs[1], o.hz[0], o, o.offset)];
      const d = await difference(browser, a, b, o.tolerance);
      console.log(JSON.stringify({mode, hz: o.hz[0], seconds: o.seconds, tolerance: o.tolerance, offset: o.offset, identical: !d.changed_pixels, ...d}));
      return d.changed_pixels ? 1 : 0;
    }
    const images = [];
    for (const hz of o.hz) images.push(await finalImage(browser, dirs[0], hz, o));
    const rows = [];
    for (let i = 1; i < images.length; i++) rows.push({hz: [o.hz[0], o.hz[i]], ...await difference(browser, images[0], images[i], o.tolerance)});
    const same = rows.every(r => !r.changed_pixels);
    console.log(JSON.stringify({mode, seconds: o.seconds, independent_of_refresh_rate: same, comparisons: rows}));
    return same ? 0 : 1;
  } finally { await browser.close(); }
}

main().then(code => { process.exitCode = code; })
  .catch(e => { console.error(e instanceof Unusable ? e.message : e.stack); process.exitCode = 2; });
