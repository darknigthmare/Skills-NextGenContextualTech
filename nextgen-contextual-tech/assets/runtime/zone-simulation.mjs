/** Deterministic offscreen zone clock and population ledger. Supply pure game
 * reducers and an explicit monotonic game clock. No wall clock or file IO. */
export const TIERS = Object.freeze(["immediate", "near", "middle", "far", "unloaded"]);
const MAX_ZONES = 10000, MAX_EVENTS = 10000;
function integer(n, min = 0) {
  if (!Number.isSafeInteger(n) || n < min) throw new RangeError("invalid integer or overflow");
  return n;
}
function distance(n) {
  if (!Number.isFinite(n) || n < 0) throw new RangeError("expected finite nonnegative distance");
  return n;
}
function name(s) {
  if (typeof s !== "string" || !/^[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,127}$/.test(s))
    throw new TypeError("expected a stable identifier");
  return s;
}
function record(obj) {
  if (!obj || typeof obj !== "object" || Object.getPrototypeOf(obj) !== Object.prototype)
    throw new TypeError("expected a plain object");
  return obj;
}
function copy(obj, depth = 0) {
  if (depth > 64) throw new TypeError("too deep or cyclic");
  if (obj === null || typeof obj === "string" || typeof obj === "boolean" || Number.isFinite(obj)) return obj;
  if (Array.isArray(obj)) return Array.from(obj, x => copy(x, depth + 1));
  return Object.fromEntries(Object.entries(record(obj)).map(([k,v]) => [k, copy(v, depth + 1)]));
}
function population(counts, kind) {
  return Object.hasOwn(counts, kind) ? counts[kind] : 0;
}
function migrate(event, zones, minimumTime) {
  const {sequence, atMs, from, to, kind, count} = record(event);
  integer(sequence, 1); integer(atMs, minimumTime); integer(count, 1);
  name(from); name(to); name(kind);
  if (from === to || !zones.has(from) || !zones.has(to)) throw new RangeError("bad transfer endpoints");
  return {sequence, atMs, from, to, kind, count};
}
const order = (a,b) => a.atMs - b.atMs || a.sequence - b.sequence;
function classify(d, current, {bandsM, marginM}) {
  if (current === undefined) return bandsM.filter(x => d >= x).length;
  while (current < bandsM.length && d >= bandsM[current] + marginM) current++;
  while (current > 0 && d < bandsM[current - 1] - marginM) current--;
  return current;
}
function makeSettings({bandsM = [30, 120, 500, 2000], marginM = 5,
                      periodsMs = [16, 100, 500, 5000], maxSteps = 20000}) {
  distance(marginM); integer(maxSteps, 1);
  if (!Array.isArray(bandsM) || bandsM.length !== 4 || !Array.isArray(periodsMs) || periodsMs.length !== 4)
    throw new TypeError("expected four thresholds and four periods");
  for (let i=0; i<4; i++) {
    if (distance(bandsM[i]) <= (i ? bandsM[i-1] + 2 * marginM : marginM) ||
        !Number.isFinite(bandsM[i] + marginM)) throw new RangeError("overlapping or invalid bands");
    integer(periodsMs[i], i ? periodsMs[i-1] : 1);
  }
  return {bandsM:[...bandsM], marginM, periodsMs:[...periodsMs], maxSteps};
}
const keepData = ({data}) => data;

export class ZoneSimulation {
  #zones = new Map();
  #queue = [];
  #last = 0;
  #clock;
  #settings;
  #busy = false;
  #integrate;

  constructor({zones, nowMs = 0, settings = {}, integrate = keepData}) {
    this.#settings = makeSettings(record(settings));
    this.#clock = integer(nowMs);
    if (typeof integrate !== "function") throw new TypeError("expected a synchronous zone reducer");
    this.#integrate = integrate;
    if (!Array.isArray(zones) || !zones.length || zones.length > MAX_ZONES) throw new RangeError("zone count");
    for (const raw of zones) {
      const {id, distanceM, counts = {}, data = {}} = record(raw);
      if (this.#zones.has(name(id))) throw new Error("duplicate zone");
      const tier = TIERS[classify(distance(distanceM), undefined, this.#settings)];
      for (const [k,v] of Object.entries(record(counts))) { name(k); integer(v); }
      this.#zones.set(id, {id,distanceM,tier,integratedMs:nowMs,counts:copy(counts),data:copy(record(data))});
    }
    this.totals(); // Reject totals that cannot be represented exactly.
  }

  get nowMs() { return this.#clock; }
  read(id) {
    if (!this.#zones.has(id)) throw new RangeError("unknown zone");
    return copy(this.#zones.get(id));
  }
  totals() {
    const totals = {};
    for (const z of this.#zones.values())
      for (const [k,v] of Object.entries(z.counts)) totals[k] = integer(population(totals,k) + v);
    return totals;
  }
  scheduleTransfer(event) {
    if (this.#busy || this.#queue.length >= MAX_EVENTS) throw new Error("busy or transfer queue full");
    const e = migrate(event, this.#zones, this.#clock);
    if (e.sequence <= this.#last) throw new RangeError("sequence already accepted or out of order");
    this.#last = e.sequence;
    this.#queue.push(e);
    this.#queue.sort(order);
  }

  /** Forecast reducer-call counts arithmetically, never invoke a reducer or
   * consume transfers. Work is bounded by zones plus pending events, not by
   * simulated elapsed time. This predicts step counts, not CPU milliseconds. */
  diagnostics(toMs = this.#clock, distances = {}, options = {}) {
    integer(toMs,this.#clock); record(options);
    if (this.#busy || Object.keys(options).some(k => k !== "flush") ||
        (Object.hasOwn(options,"flush") && typeof options.flush !== "boolean"))
      throw new TypeError("invalid diagnostics or re-entry");
    const flush = options.flush ?? false;
    for (const [id,d] of Object.entries(record(distances))) {
      if (!this.#zones.has(id)) throw new RangeError("unknown zone");
      distance(d);
    }
    const state = new Map([...this.#zones].map(([id,z]) => [id,{
      id,tier:z.tier,distanceM:z.distanceM,integratedMs:z.integratedMs,steps:0n,
      lagBeforeMs:this.#clock - z.integratedMs
    }]));
    let required = 0n, dueTransfers = 0;
    const settle = (id,target,exact) => {
      const zone = state.get(id), delta = BigInt(target - zone.integratedMs);
      if (!delta) return;
      const period = this.#settings.periodsMs[TIERS.indexOf(zone.tier)];
      let steps;
      if (period === undefined) {
        steps = exact ? 1n : 0n;
        if (exact) zone.integratedMs = target;
      } else {
        const p = BigInt(period);
        steps = delta / p + (exact && delta % p ? 1n : 0n);
        zone.integratedMs = exact ? target : Number(BigInt(zone.integratedMs) + steps * p);
      }
      zone.steps += steps; required += steps;
    };
    for (const event of this.#queue) {
      if (event.atMs > toMs) break;
      settle(event.from,event.atMs,true); settle(event.to,event.atMs,true);
      dueTransfers++;
    }
    const count = value => value <= BigInt(Number.MAX_SAFE_INTEGER) ? Number(value) : null;
    const zones = [];
    let currentLag = 0n, remainingLag = 0n;
    for (const [id,z] of state) {
      const nextDistance = Object.hasOwn(distances,id) ? distances[id] : z.distanceM;
      const nextTier = TIERS[classify(nextDistance,TIERS.indexOf(z.tier),this.#settings)];
      settle(id,toMs,flush || nextTier !== z.tier);
      const lagAfterMs = toMs - z.integratedMs;
      currentLag += BigInt(z.lagBeforeMs); remainingLag += BigInt(lagAfterMs);
      zones.push({id,tierBefore:z.tier,tierAfter:nextTier,lagBeforeMs:z.lagBeforeMs,lagAfterMs,
                  integratedMsAfter:z.integratedMs,requiredSteps:count(z.steps),requiredStepsDecimal:String(z.steps)});
    }
    const budget = BigInt(this.#settings.maxSteps);
    return {nowMs:this.#clock,toMs,flush,zoneCount:state.size,dueTransfers,
      remainingPendingTransfers:this.#queue.length - dueTransfers,
      nextPendingTransferMs:this.#queue[dueTransfers]?.atMs ?? null,
      maxSteps:this.#settings.maxSteps,requiredSteps:count(required),requiredStepsDecimal:String(required),
      overBudget:required > budget,remainingBudgetSteps:count(required < budget ? budget-required : 0n),
      currentBacklogMs:count(currentLag),currentBacklogMsDecimal:String(currentLag),
      remainingBacklogMs:count(remainingLag),remainingBacklogMsDecimal:String(remainingLag),zones,
      note:"Exact reducer-call forecast if callbacks succeed, not a CPU-duration forecast. Unloaded lag is deferred work, not lost population. No reducer or transfer executed."};
  }

  /** New distances take effect at toMs. Boundary changes settle all residual
   * elapsed time in the previous tier. Unloaded zones settle in one interval. */
  advance(toMs, distances = {}, {flush = false} = {}) {
    integer(toMs, this.#clock);
    if (this.#busy || typeof flush !== "boolean") throw new TypeError("invalid advance or re-entry");
    for (const [id,d] of Object.entries(record(distances))) {
      if (!this.#zones.has(id)) throw new RangeError("unknown zone");
      distance(d);
    }
    const zones = new Map(this.#zones), transitions = [], transfers = [];
    let steps = 0;
    const settle = (id, target, exact) => {
      let zone = zones.get(id);
      const period = this.#settings.periodsMs[TIERS.indexOf(zone.tier)] ?? Infinity;
      while (zone.integratedMs < target) {
        const elapsedMs = Math.min(period, target - zone.integratedMs);
        if (!exact && elapsedMs < period) break;
        if (++steps > this.#settings.maxSteps) throw new RangeError("step budget exceeded; advance in smaller slices");
        const fromMs = zone.integratedMs;
        const data = this.#integrate({id, tier:zone.tier, fromMs, toMs:fromMs + elapsedMs,
          elapsedMs, counts:copy(zone.counts), data:copy(zone.data)});
        zone = {...zone, data:copy(record(data)), integratedMs:fromMs + elapsedMs};
        zones.set(id, zone);
      }
      return zone;
    };
    this.#busy = true;
    try {
      for (const e of this.#queue) {
        if (e.atMs > toMs) break;
        const src = settle(e.from,e.atMs,true), dst = settle(e.to,e.atMs,true);
        const available = population(src.counts,e.kind);
        const moved = Math.min(available,e.count);
        zones.set(e.from,{...src,counts:{...src.counts,[e.kind]: available - moved}});
        zones.set(e.to,{...dst,counts:{...dst.counts,[e.kind]:integer(population(dst.counts,e.kind) + moved)}});
        transfers.push({...e,moved,shortfall:e.count - moved});
      }
      for (const [id,zone] of zones) {
        const d = Object.hasOwn(distances,id) ? distances[id] : zone.distanceM;
        const tier = TIERS[classify(d,TIERS.indexOf(zone.tier),this.#settings)];
        const settled = settle(id,toMs,flush || tier !== zone.tier);
        if (tier !== zone.tier) transitions.push({id,from:zone.tier,to:tier,atMs:toMs});
        if (d !== zone.distanceM || tier !== zone.tier) zones.set(id,{...settled,distanceM:d,tier});
      }
      this.#zones = zones;
      this.#queue = this.#queue.slice(transfers.length);
      this.#clock = toMs;
      return {nowMs:toMs,steps,transfers,transitions};
    } finally { this.#busy = false; }
  }

  snapshot() {
    return copy({version:1, usesReducer:this.#integrate !== keepData, nowMs:this.#clock, settings:this.#settings, zones:[...this.#zones.values()],
                 pending:this.#queue, lastSequence:this.#last});
  }
  static restore(snapshot, {integrate = keepData} = {}) {
    const {version,usesReducer,nowMs,settings,zones,pending,lastSequence} = record(snapshot);
    if (usesReducer !== (integrate !== keepData)) throw new TypeError("restore with the original reducer policy");
    if (version !== 1 || !Array.isArray(pending) || pending.length > MAX_EVENTS) throw new Error("invalid save");
    integer(nowMs); record(settings);
    for (const k of ["bandsM","marginM","periodsMs","maxSteps"])
      if (!Object.hasOwn(settings,k)) throw new TypeError("missing saved policy");
    const world = new ZoneSimulation({nowMs,settings,zones,integrate});
    for (const saved of zones) {
      record(saved.counts); record(saved.data);
      const i = TIERS.indexOf(saved.tier);
      if (i < 0 || classify(saved.distanceM,i,world.#settings) !== i ||
          integer(saved.integratedMs) > nowMs || nowMs - saved.integratedMs >= (settings.periodsMs[i] ?? Infinity))
        throw new RangeError("inconsistent saved zone");
      const z = world.#zones.get(saved.id);
      z.tier = saved.tier; z.integratedMs = saved.integratedMs;
    }
    world.#last = integer(lastSequence);
    const seen = new Set();
    for (const raw of pending) {
      const event = migrate(raw,world.#zones,nowMs);
      if (seen.has(event.sequence) || event.sequence > lastSequence) throw new RangeError("invalid saved sequence");
      seen.add(event.sequence); world.#queue.push(event);
    }
    world.#queue.sort(order);
    return world;
  }
}
