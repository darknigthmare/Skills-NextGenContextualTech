extends SceneTree

const Recorder = preload("res://frame_interval_recorder.gd")
var recorder = Recorder.new(5)
var failed := false

func check(condition: bool, message: String) -> void:
	if not condition:
		push_error(message)
		failed = true

func _initialize() -> void:
	var deterministic = Recorder.new(2)
	check(deterministic.sample_timestamp(1000), "anchor")
	check(deterministic.sample_timestamp(17000), "first interval")
	check(deterministic.csv_text().is_empty(), "incomplete must not export")
	check(deterministic.sample_timestamp(117000), "long stall")
	check(deterministic.csv_text() == "frame_ms\n16.0\n100.0\n" or deterministic.csv_text() == "frame_ms\n16\n100\n", "stall preserved")
	check(not deterministic.sample_timestamp(120000), "bounded")
	var interrupted = Recorder.new(1)
	interrupted.sample_timestamp(1000)
	interrupted.invalidate()
	interrupted.sample_timestamp(10000)
	interrupted.sample_timestamp(20000)
	check(interrupted.is_complete() and interrupted.csv_text().is_empty(), "interrupted trial rejected")
	var invalid = Recorder.new(1)
	invalid.sample_timestamp(1000)
	check(not invalid.sample_timestamp(1000) and invalid.invalidated_intervals() == 1, "duplicate timestamp")
	check(not Recorder.new(0).sample_timestamp(100), "invalid size")

func _process(_delta: float) -> bool:
	recorder.sample()
	if recorder.is_complete():
		check(not recorder.csv_text().is_empty(), "real process intervals exported")
		print("CAPTURE_CSV_BEGIN\n" + recorder.csv_text() + "CAPTURE_CSV_END")
		quit(1 if failed else 0)
	return false
