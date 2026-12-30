extends RefCounted
## Godot 4.x opt-in interval recorder. Call sample() once from the same existing
## frame callback, on the main thread. This is NOT a GPU/CPU execution timer.
## No automatic hooks, file writes, or second render loop.

const MAX_FRAMES := 1000000
var _samples := PackedFloat64Array()
var _last_us: int = -1
var _max_frames: int
var _invalid: int = 0
var _valid_limit: bool

func _init(max_frames: int = 1200) -> void:
	_valid_limit = max_frames > 0 and max_frames <= MAX_FRAMES
	_max_frames = max_frames if _valid_limit else 0
	if _valid_limit:
		_samples.resize(_max_frames)

var _count: int = 0

func sample() -> bool:
	return sample_timestamp(Time.get_ticks_usec())

## Explicit timestamp entry allows deterministic testing; callers using it must
## supply one monotonic microsecond clock at equivalent frame boundaries.
func sample_timestamp(now_us: int) -> bool:
	if not _valid_limit or is_complete():
		return false
	if now_us < 0 or (_last_us >= 0 and now_us <= _last_us):
		invalidate()
		return false
	if _last_us < 0:
		_last_us = now_us
		return true
	var interval_ms := float(now_us - _last_us) / 1000.0
	_last_us = now_us
	if interval_ms > 1e12:
		invalidate()
		return false
	_samples[_count] = interval_ms
	_count += 1
	return true

## Invalidate on any intentional interruption (pause, focus loss, debugger).
## Do not invalidate an ordinary long uninterrupted stall.
func invalidate() -> void:
	_invalid += 1
	_last_us = -1

func is_complete() -> bool:
	return _valid_limit and _count == _max_frames

func invalidated_intervals() -> int:
	return _invalid

func frame_count() -> int:
	return _count

## CSV text only; integration owns file permissions, export location and
## provenance. Export after collection, never per frame.
## Refuses incomplete or interrupted trials.
func csv_text() -> String:
	if not is_complete() or _invalid != 0:
		return ""
	var lines := PackedStringArray(["frame_ms"])
	for i in range(_count):
		lines.append(String.num(_samples[i], 6))
	return "\n".join(lines) + "\n"
