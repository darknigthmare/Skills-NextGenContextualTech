"""Normalize engine/profiler CSV exports into a strict local capture format.

This tool does not launch a game, collect GPU timings or authenticate provenance.
"""
import argparse
import csv
import json
import math
import stat
from pathlib import Path

CONFIG_FIELDS = ("scene", "hardware", "resolution", "settings", "build_mode",
                 "camera_path", "seed", "clock", "measurement_scope")
METRICS = ("frame_ms", "cpu_ms", "gpu_ms", "memory_mib", "draw_calls",
           "triangles", "active_entities", "load_ms")
INTEGER_METRICS = {"draw_calls", "triangles", "active_entities"}
ORIGINS = {"runtime", "synthetic", "unknown"}
MAX_FRAMES = 1_000_000
MAX_INPUT_BYTES = 64 * 1024 * 1024


def checked_number(value, name):
    if type(value) not in (int, float) or not -1e12 <= value <= 1e12 or not math.isfinite(value):
        raise ValueError(f"{name} must be finite and within the supported metric range")
    if value < 0 or (name == "frame_ms" and value <= 0):
        raise ValueError(f"{name} is outside its valid range")
    if name in INTEGER_METRICS and not float(value).is_integer():
        raise ValueError(f"{name} must be integral")
    return value


def nonblank(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")


def validate_config(config):
    if not isinstance(config, dict):
        raise ValueError("config must be an object")
    missing = [key for key in CONFIG_FIELDS if config.get(key) in (None, "")]
    if missing:
        raise ValueError("missing configuration: " + ", ".join(missing))
    for key in ("scene", "hardware", "build_mode", "camera_path", "clock", "measurement_scope"):
        nonblank(config[key], key)
    resolution = config["resolution"]
    if not isinstance(resolution, list) or len(resolution) != 2 or any(
            type(n) is not int or n <= 0 for n in resolution):
        raise ValueError("resolution must be [width, height] in pixels")
    if not isinstance(config["settings"], dict):
        raise ValueError("settings must be an object")
    if type(config["seed"]) not in (int, str):
        raise ValueError("seed must be an integer or explicit string")
    # JSON serialization also rejects non-finite custom setting values.
    json.dumps(config, allow_nan=False, sort_keys=True)


def validate_capture(data):
    if not isinstance(data, dict) or type(data.get("version")) is not int or data["version"] != 1:
        raise ValueError("unsupported capture version")
    for key in ("capture_id", "source", "revision"):
        nonblank(data.get(key), key)
    if data.get("origin") not in ORIGINS:
        raise ValueError("invalid origin")
    validate_config(data.get("config"))
    for key in ("warmup_frames", "invalidated_intervals"):
        if type(data.get(key)) is not int or data[key] < 0:
            raise ValueError(key + " must be a non-negative integer")
    if "normalization" in data:
        norm = data["normalization"]
        if not isinstance(norm, dict) or set(norm) != {"columns", "scales"}:
            raise ValueError("invalid normalization metadata")
        columns, scales = norm["columns"], norm["scales"]
        if (not isinstance(columns, dict) or not isinstance(scales, dict) or
                any(not isinstance(k,str) or not k or not isinstance(v,str) or v not in METRICS for k,v in columns.items()) or
                "frame_ms" not in columns.values() or len(set(columns.values())) != len(columns) or
                set(scales) != set(columns.values()) or any(type(v) not in (int,float) or not 0 < v <= 1e12 or not math.isfinite(v) for v in scales.values())):
            raise ValueError("invalid normalization metadata")
    frames = data.get("frames")
    if not isinstance(frames, list) or not 1 <= len(frames) <= MAX_FRAMES:
        raise ValueError("frames must be a non-empty bounded list")
    for i, frame in enumerate(frames, 1):
        if not isinstance(frame, dict) or "frame_ms" not in frame or set(frame) - set(METRICS):
            raise ValueError(f"invalid metrics in frame {i}")
        for key, value in frame.items():
            if value is None and key != "frame_ms":
                continue
            checked_number(value, key)
    return data


def checked_path(path, cap=MAX_INPUT_BYTES):
    path = Path(path)
    if not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError("expected a regular input file")
    if path.stat().st_size > cap:
        raise ValueError("input byte limit exceeded")
    return path


def load_json(path, cap=MAX_INPUT_BYTES):
    path = checked_path(path, cap)
    with path.open("rb") as stream:
        raw = stream.read(cap + 1)
    if len(raw) > cap:
        raise ValueError("input byte limit exceeded")
    def reject_constant(value):
        raise ValueError("invalid JSON number: " + value)
    return json.loads(raw.decode("utf-8-sig"), parse_constant=reject_constant)


def from_csv(path, config, *, capture_id, source, revision, origin, warmup_frames=0,
             invalidated_intervals=0, column_map=None, scales=None):
    validate_config(config)
    if type(warmup_frames) is not int or not 0 <= warmup_frames < MAX_FRAMES:
        raise ValueError("invalid warmup frame count")
    path = checked_path(path)
    column_map = dict(column_map or {})
    scales = dict(scales or {})
    if any(key not in METRICS or type(value) not in (int,float) or
           not 0 < value <= 1e12 or not math.isfinite(value) for key,value in scales.items()):
        raise ValueError("metric scales must be positive finite numbers")
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        fields = reader.fieldnames or []
        if len(fields) != len(set(fields)):
            raise ValueError("duplicate CSV headers")
        mapping = column_map or {name:name for name in fields}
        if (set(mapping) - set(fields) or set(mapping.values()) - set(METRICS) or
                len(set(mapping.values())) != len(mapping) or "frame_ms" not in mapping.values() or
                set(scales) - set(mapping.values())):
            raise ValueError("invalid CSV column mapping; require frame_ms and unique metric targets")
        frames = []
        for i, row in enumerate(reader):
            if i >= MAX_FRAMES:
                raise ValueError("input frame limit exceeded")
            if None in row or any(value is None for value in row.values()):
                raise ValueError(f"malformed CSV row {i+2}")
            frame = {}
            for column, key in mapping.items():
                raw = row[column]
                if not raw.strip() and key != "frame_ms":
                    frame[key] = None
                else:
                    try:
                        frame[key] = checked_number(float(raw) * scales.get(key, 1), key)
                    except ValueError as exc:
                        raise ValueError(f"CSV row {i+2}: {exc}") from exc
            if i >= warmup_frames:
                frames.append(frame)
    return validate_capture({
        "version": 1, "capture_id": capture_id, "source": source, "revision": revision,
        "origin": origin, "config": config, "warmup_frames": warmup_frames,
        "invalidated_intervals": invalidated_intervals, "frames": frames,
        "normalization": {"columns": mapping, "scales": {key:scales.get(key,1) for key in mapping.values()}}
    })


def parse_pairs(items, convert=str):
    result = {}
    for item in items:
        key, separator, value = item.partition("=")
        if not separator or not key or not value or key in result:
            raise ValueError("expected unique NAME=VALUE mappings")
        result[key] = convert(value)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--capture-id", required=True)
    parser.add_argument("--source", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--origin", choices=sorted(ORIGINS), default="unknown")
    parser.add_argument("--column", action="append", default=[], help="CSV_HEADER=canonical_metric; repeat for mapped columns")
    parser.add_argument("--scale", action="append", default=[], help="canonical_metric=multiplier; explicit unit conversion")
    parser.add_argument("--warmup-frames", type=int, default=0)
    parser.add_argument("--invalidated-intervals", type=int, default=0)
    args = parser.parse_args()
    try:
        data = from_csv(args.csv, load_json(args.config, 1_000_000),
                        capture_id=args.capture_id, source=args.source, revision=args.revision,
                        origin=args.origin, warmup_frames=args.warmup_frames,
                        invalidated_intervals=args.invalidated_intervals,
                        column_map=parse_pairs(args.column), scales=parse_pairs(args.scale,float))
        print(json.dumps(data, indent=2, allow_nan=False))
    except (ValueError, KeyError, TypeError, csv.Error, OSError) as exc:
        parser.error(str(exc))
