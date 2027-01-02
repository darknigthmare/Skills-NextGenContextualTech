/** Measured renderer-quality policy. Never schedules frames, allocates a GPU
 * device, changes a simulation tick or writes preferences automatically. */
function read(fn, valid) {
  try {
    const value = fn();
    return valid(value) ? value : null;
  } catch { return null; }
}
const positive = x => Number.isFinite(x) && x > 0;
const positiveInt = x => Number.isSafeInteger(x) && x > 0;

/** Advisory local observations only. Avoid collecting renderer IDs. */
export function hardwareHints({navigator: nav = read(() => globalThis.navigator, Boolean), gl} = {}) {
  return {
    logicalProcessors: read(() => nav.hardwareConcurrency, positiveInt),
    approximateMemoryGiB: read(() => nav.deviceMemory, positive),
    webGpuApiPresent: read(() => nav == null ? null : typeof nav.gpu?.requestAdapter === "function",
                           v => typeof v === "boolean"),
    maxTextureSize: read(() => gl.getParameter(gl.MAX_TEXTURE_SIZE), positiveInt),
    gpuPerformanceVerified: false
  };
}

const axes = ["thermal","memory","gpu","cpu"];
const plain = x => x && typeof x === "object" && Object.getPrototypeOf(x) === Object.prototype;
function exact(value, keys, label) {
  if (!plain(value) || Object.keys(value).length !== keys.length || keys.some(k => !Object.hasOwn(value,k)))
    throw new TypeError("invalid saved " + label);
  return value;
}
function checkSample(sample) {
  if (!plain(sample) || !positive(sample.frame_ms)) throw new RangeError("frame_ms required");
  for (const k of ["cpu_ms","gpu_ms","memory_mib"]) {
    if (sample[k] != null && (!Number.isFinite(sample[k]) || sample[k] < 0))
      throw new RangeError("invalid " + k);
  }
  if (sample.thermal != null && !["nominal","serious","critical"].includes(sample.thermal))
    throw new RangeError("thermal must be nominal, serious, critical or null");
}
function percentile(samples,key) {
  const values = samples.map(s => s[key]);
  if (values.some(x => x == null)) return null;
  values.sort((a,b) => a-b);
  return values[Math.ceil(values.length * 0.95)-1];
}
function control(raw) {
  const {key,levels,affects} = raw;
  if (typeof key !== "string" || !/^[a-zA-Z][a-zA-Z0-9_]{0,63}$/.test(key) ||
      !Array.isArray(levels) || levels.length < 2 || levels.length > 32 ||
      Array.from(levels).some(x => !(Number.isFinite(x) || typeof x === "boolean" ||
                                (typeof x === "string" && x.trim() && x.length <= 256))) ||
      new Set(levels).size !== levels.length || !Array.isArray(affects) || !affects.length || affects.length > axes.length ||
      Array.from(affects).some(axis => !axes.includes(axis)) || new Set(affects).size !== affects.length)
    throw new TypeError("invalid quality control");
  return {key,levels:[...levels],affects:[...affects]};
}

export class AdaptiveQuality {
  #policy;
  #controls;
  #mode;
  #ceilings;
  #values;
  #samples = [];
  #streak = 0;
  #previous = null;
  #cooldown = 0;
  #debt = [];
  #serial = 0;

  constructor({targetMs, controls, memoryBudgetMiB = null, windowFrames = 60, downWindows = 2,
               upWindows = 5, cooldownFrames = 120, overloadRatio = 1.10,
               recoveryRatio = 0.80, assumeAxis = null, preferences}) {
    if (!positive(targetMs) || !Number.isFinite(targetMs * overloadRatio) ||
        (memoryBudgetMiB !== null && !positive(memoryBudgetMiB)) ||
        !positive(overloadRatio) || overloadRatio <= 1 || !positive(recoveryRatio) || recoveryRatio >= 1 ||
        !positiveInt(windowFrames) || windowFrames > 10000 || !positiveInt(downWindows) ||
        (assumeAxis !== null && !["cpu","gpu"].includes(assumeAxis)) ||
        !positiveInt(upWindows) || !Number.isSafeInteger(cooldownFrames) || cooldownFrames < 0)
      throw new RangeError("invalid quality policy");
    if (!Array.isArray(controls) || !controls.length || controls.length > 64) throw new RangeError("controls required");
    this.#controls = Array.from(controls,control);
    if (new Set(this.#controls.map(c => c.key)).size !== controls.length) throw new Error("duplicate control");
    this.#policy = {targetMs,memoryBudgetMiB,windowFrames,downWindows,upWindows,cooldownFrames,overloadRatio,recoveryRatio,assumeAxis};
    this.setPreferences(preferences === undefined ? {mode:"auto", ceilings:Object.fromEntries(
      this.#controls.map(c => [c.key,c.levels.length-1]))} : preferences);
  }

  get settings() {
    return Object.fromEntries(this.#controls.map(c => [c.key,c.levels[this.#values[c.key]]]));
  }
  preferences() { return {mode:this.#mode, ceilings:{...this.#ceilings}}; }

  /** Versioned JSON state, including unfinished observations and adaptation
   * debt. This does not read or write host renderer state or persistence. */
  snapshot() {
    return {version:1,policy:{...this.#policy},
      controls:this.#controls.map(c => ({key:c.key,levels:[...c.levels],affects:[...c.affects]})),
      preferences:this.preferences(),indices:{...this.#values},
      samples:this.#samples.map(s => Object.fromEntries(
        ["frame_ms","cpu_ms","gpu_ms","memory_mib","thermal"].map(k => [k,s[k] ?? null]))),
      streak:this.#streak,previous:this.#previous,cooldown:this.#cooldown,
      debt:this.#debt.map(d => ({...d})),serial:this.#serial};
  }

  static restore(saved) {
    exact(saved,["version","policy","controls","preferences","indices","samples","streak",
                 "previous","cooldown","debt","serial"],"snapshot");
    if (saved.version !== 1) throw new RangeError("unsupported adaptive snapshot version");
    exact(saved.policy,["targetMs","memoryBudgetMiB","windowFrames","downWindows","upWindows",
                        "cooldownFrames","overloadRatio","recoveryRatio",
                        // Snapshots written before this option existed stay readable.
                        ...(plain(saved.policy) && !Object.hasOwn(saved.policy,"assumeAxis") ? [] : ["assumeAxis"])],"policy");
    exact(saved.preferences,["mode","ceilings"],"preferences");
    if (!Array.isArray(saved.controls) || saved.controls.length > 64)
      throw new TypeError("invalid saved controls");
    for (const c of saved.controls) exact(c,["key","levels","affects"],"control");
    const restored = new AdaptiveQuality({...saved.policy,controls:saved.controls,preferences:saved.preferences});
    const keys = restored.#controls.map(c => c.key);
    exact(saved.indices,keys,"indices");
    if (!Array.isArray(saved.samples) || saved.samples.length >= restored.#policy.windowFrames ||
        !Array.isArray(saved.debt) || saved.debt.length > restored.#controls.reduce((n,c) => n + restored.#ceilings[c.key],0))
      throw new RangeError("invalid saved window or debt length");
    const samples = saved.samples.map(s => {
      exact(s,["frame_ms","cpu_ms","gpu_ms","memory_mib","thermal"],"sample");
      checkSample(s);
      return {...s};
    });
    const indices = {...restored.#ceilings};
    const debt = saved.debt.map(d => {
      exact(d,["axis","key"],"debt");
      const c = restored.#controls.find(c => c.key === d.key);
      if (!c || !c.affects.includes(d.axis) || --indices[d.key] < 0)
        throw new RangeError("inconsistent saved debt");
      return {...d};
    });
    if (keys.some(k => !Number.isInteger(saved.indices[k]) || saved.indices[k] !== indices[k]))
      throw new RangeError("saved indices must exactly match ceilings minus debt");
    if (!Number.isSafeInteger(saved.serial) || saved.serial < 0 || saved.serial < samples.length ||
        !Number.isSafeInteger(saved.cooldown) || saved.cooldown < 0 || saved.cooldown > saved.policy.cooldownFrames ||
        !Number.isSafeInteger(saved.streak) || saved.streak < 0 ||
        ![null,"stable","unattributed","recover",...axes].includes(saved.previous))
      throw new RangeError("invalid saved counters");
    const threshold = saved.previous === "recover" ? saved.policy.upWindows : saved.policy.downWindows;
    if (saved.streak >= threshold ||
        (saved.streak && !["recover",...axes].includes(saved.previous)) ||
        (saved.streak && saved.previous === "recover" && !debt.length) ||
        (saved.streak && axes.includes(saved.previous) && !restored.#controls.some(c => c.affects.includes(saved.previous) && indices[c.key] > 0)) ||
        (saved.cooldown && (samples.length || saved.streak || !["recover",...axes].includes(saved.previous))) ||
        (saved.preferences.mode === "manual" && (samples.length || debt.length || saved.streak || saved.previous !== null || saved.cooldown)))
      throw new RangeError("inconsistent saved adaptation state");
    const minimumSamples = BigInt(samples.length) + BigInt(saved.streak) * BigInt(saved.policy.windowFrames) +
      BigInt(debt.length) * BigInt(saved.policy.windowFrames) * BigInt(saved.policy.downWindows);
    if (BigInt(saved.serial) < minimumSamples) throw new RangeError("saved sample counter cannot support adaptation history");
    restored.#values = {...saved.indices}; restored.#samples = samples; restored.#debt = debt;
    restored.#streak = saved.streak; restored.#previous = saved.previous;
    restored.#cooldown = saved.cooldown; restored.#serial = saved.serial;
    return restored;
  }

  /** In manual mode the ceilings select exact values. Switching preferences
   * starts a fresh observation period and clears past automatic adjustments. */
  setPreferences(prefs) {
    if (!plain(prefs) || !["auto","manual"].includes(prefs.mode) ||
        !plain(prefs.ceilings) || Object.keys(prefs.ceilings).length !== this.#controls.length)
      throw new TypeError("mode and all control ceilings required");
    for (const {key,levels} of this.#controls) {
      const index = prefs.ceilings[key];
      if (!Object.hasOwn(prefs.ceilings,key) || !Number.isInteger(index) || index < 0 || index >= levels.length)
        throw new RangeError("invalid ceiling for " + key);
    }
    this.#mode = prefs.mode;
    this.#ceilings = {...prefs.ceilings};
    this.#values = {...prefs.ceilings};
    this.#debt = [];
    this.resetWindow();
    return this.settings;
  }

  /** Discard noncomparable intervals after pauses, scene changes or invalid profiler samples. */
  resetWindow() {
    this.#samples = [];
    this.#previous = null;
    this.#streak = 0;
    this.#cooldown = 0;
  }

  /** Return null during sampling/cooldown/manual operation. Otherwise return
   * one measured-window decision. Caller owns renderer changes and logging. */
  sample(sample) {
    if (this.#mode === "manual") return null;
    checkSample(sample);
    if (!Number.isSafeInteger(this.#serial + 1)) throw new RangeError("sample counter overflow");
    this.#serial++;
    if (this.#cooldown > 0) { this.#cooldown--; return null; }
    const p = this.#policy;
    const {frame_ms,cpu_ms,gpu_ms,memory_mib,thermal} = sample;
    this.#samples.push({frame_ms,cpu_ms,gpu_ms,memory_mib,thermal});
    if (this.#samples.length < p.windowFrames) return null;
    const samples = this.#samples;
    this.#samples = [];
    const metrics = {
      frame_ms:percentile(samples,"frame_ms"), cpu_ms:percentile(samples,"cpu_ms"),
      gpu_ms:percentile(samples,"gpu_ms"), memory_mib:percentile(samples,"memory_mib"),
      thermal:samples.some(x => x.thermal === "critical") ? "critical"
        : samples.some(x => x.thermal === "serious") ? "serious"
        : samples.every(x => x.thermal === "nominal") ? "nominal" : null
    };
    const {thermal:thermalState,...p95} = metrics;
    const report = {sampleNumber:this.#serial,p95,thermal:thermalState,action:"hold",settings:this.settings};
    let reason = "stable";
    if (["critical","serious"].includes(metrics.thermal)) reason = "thermal";
    else if (p.memoryBudgetMiB != null && metrics.memory_mib != null &&
             metrics.memory_mib > p.memoryBudgetMiB) reason = "memory";
    else if (metrics.frame_ms > p.targetMs * p.overloadRatio) {
      const cpu = metrics.cpu_ms ?? 0, gpu = metrics.gpu_ms ?? 0;
      reason = Math.max(cpu,gpu) < p.targetMs ? "unattributed" : (gpu >= cpu ? "gpu" : "cpu");
      // Browsers often expose neither timer. Only an explicit host choice fills that gap.
      if (p.assumeAxis && metrics.cpu_ms == null && metrics.gpu_ms == null) {
        reason = p.assumeAxis;
        report.assumed = true;
      }
    } else if (this.#debt.length && metrics.frame_ms <= p.targetMs * 1.02) {
      // Only restore when the original pressure sensor confirms headroom.
      const last = this.#debt[this.#debt.length-1];
      const low = (v,cap) => v != null && v <= cap * p.recoveryRatio;
      const margin = {
        thermal: metrics.thermal === "nominal",
        memory: p.memoryBudgetMiB != null && low(metrics.memory_mib,p.memoryBudgetMiB),
        cpu: low(metrics.cpu_ms,p.targetMs),
        gpu: low(metrics.gpu_ms,p.targetMs)
      };
      if (last.axis === p.assumeAxis && metrics.cpu_ms == null && metrics.gpu_ms == null)
        margin[last.axis] = low(metrics.frame_ms,p.targetMs);
      if (margin[last.axis] && [metrics.cpu_ms,metrics.gpu_ms].every(v => v == null || low(v,p.targetMs)) &&
          (p.memoryBudgetMiB == null || metrics.memory_mib == null || low(metrics.memory_mib,p.memoryBudgetMiB)))
        reason = "recover";
    }
    const up = reason === "recover";
    const key = up ? this.#debt[this.#debt.length-1].key :
      this.#controls.find(c => c.affects.includes(reason) && this.#values[c.key] > 0)?.key;
    this.#streak = !key ? 0 : this.#previous === reason ? this.#streak + 1 : 1;
    this.#previous = reason;
    Object.assign(report,{reason,streak:this.#streak,atLimit:!key && axes.includes(reason)});
    if (!key || this.#streak < (up ? p.upWindows : p.downWindows)) return report;
    const old = this.#values[key];
    this.#values[key] += up ? 1 : -1;
    if (up) this.#debt.pop();
    else this.#debt.push({axis:reason,key});
    this.#streak = 0;
    this.#cooldown = p.cooldownFrames;
    return Object.assign(report,{action:up ? "raise" : "lower", key, fromIndex:old,
                                 toIndex:this.#values[key],settings:this.settings});
  }
}
