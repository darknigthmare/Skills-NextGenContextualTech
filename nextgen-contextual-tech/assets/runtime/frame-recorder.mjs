/** Engine-neutral timestamp sampler. Call from an existing, instrumented loop.
 * Never interprets frame intervals as GPU execution time.
 */
const METRICS = new Set(["cpu_ms", "gpu_ms", "memory_mib", "draw_calls",
                         "triangles", "active_entities", "load_ms"]);
const COUNTS = new Set(["draw_calls", "triangles", "active_entities"]);
const ORIGINS = new Set(["runtime", "synthetic", "unknown"]);
const LIMIT = 1_000_000;
const finite = value => typeof value === "number" && Number.isFinite(value);

function copy(value) {
  return JSON.parse(JSON.stringify(value));
}

export class FrameRecorder {
  constructor({captureId, source, revision, config, origin = "unknown",
               warmupFrames = 0, maxFrames = 3000}) {
    for (const [key, value] of Object.entries({captureId, source, revision})) {
      if (typeof value !== "string" || !value.trim()) throw new TypeError(key + " is required");
    }
    if (!config || Array.isArray(config) || typeof config !== "object")
      throw new TypeError("config must be an object");
    if (!ORIGINS.has(origin)) throw new TypeError("invalid origin");
    if (!Number.isInteger(maxFrames) || maxFrames < 1 || maxFrames > LIMIT ||
        !Number.isInteger(warmupFrames) || warmupFrames < 0 || warmupFrames >= LIMIT)
      throw new RangeError("invalid frame cap or warmup");
    this.data = {version: 1, capture_id: captureId, source, revision,
                 config: copy(config), origin, warmup_frames: warmupFrames,
                 invalidated_intervals: 0, frames: []};
    this.remainingWarmup = warmupFrames;
    this.maxFrames = maxFrames;
    this.previous = null;
    this.finished = false;
  }

  get full() { return this.data.frames.length >= this.maxFrames; }

  /** Return true only if a measured interval was stored. */
  sample(timestampMs, metrics = {}) {
    if (this.finished || this.full) return false;
    if (!finite(timestampMs) || timestampMs < 0) throw new RangeError("invalid timestamp");
    if (!metrics || Array.isArray(metrics) || typeof metrics !== "object")
      throw new TypeError("metrics must be an object");
    for (const [key, value] of Object.entries(metrics)) {
      if (!METRICS.has(key)) throw new TypeError("unknown metric: " + key);
      if (value !== null && (!finite(value) || value < 0 || value > 1e12 ||
          (COUNTS.has(key) && !Number.isInteger(value))))
        throw new RangeError("invalid metric: " + key);
    }
    if (this.previous === null) {
      this.previous = timestampMs;
      return false;
    }
    const interval = timestampMs - this.previous;
    if (!finite(interval) || interval <= 0 || interval > 1e12)
      throw new RangeError("timestamps must increase within the capture");
    this.previous = timestampMs;
    if (this.remainingWarmup > 0) {
      this.remainingWarmup--;
      return false;
    }
    this.data.frames.push({frame_ms: interval, ...metrics});
    return true;
  }

  /** Call on visibility changes, debugger stops or intentional pauses. */
  invalidate() {
    if (!this.finished && !this.full && this.previous !== null) {
      this.data.invalidated_intervals++;
      this.previous = null;
    }
  }

  /** Return an independent JSON-compatible capture and stop recording. */
  finish() {
    if (!this.data.frames.length) throw new Error("no measured frames");
    this.finished = true;
    return copy(this.data);
  }
}
