import pytest

from app.core import decision as d
from app.core.class_names import resolve_caps, resolve_selected
from app.core.config import DEFAULT_CONFIG
from app.core.settings_schema import SettingsError, validate_settings

A = {"dhash": 0, "phash": 0}
FAR = {"dhash": 2**64 - 1, "phash": 2**64 - 1}


def det(conf=0.9, name="CAR"):
    return {"class_name": name, "class_id": 0, "conf": conf}


def run(dets, state=None, frame=100, blur=500.0, frame_hash=A, selected=None, caps=None, **cfg):
    return d.decide(
        frame, dets, {**DEFAULT_CONFIG, **cfg}, state or d.SaveState(),
        blur_fn=lambda: blur, hash_fn=lambda: frame_hash, selected=selected, caps=caps,
    )


def saved(frame=0, frame_hash=FAR, **class_frames):
    state = d.SaveState(class_frames=class_frames)
    state.record(frame, frame_hash, set(), 30)
    return state


def test_first_good_frame_is_saved_without_waiting_for_cooldown():
    r = run([det()], frame=0)
    assert (r.save, r.trigger) == (True, d.STANDARD)


@pytest.mark.parametrize("expected, kwargs", [
    (d.NO_VEHICLES, dict(dets=[])),
    (d.NO_VEHICLES, dict(dets=[det(name="BUS")], selected={"CAR"})),
    (d.BELOW_CONFIDENCE, dict(dets=[det(0.3)], active_learning_enabled=False)),
    (d.BELOW_CONFIDENCE, dict(dets=[det(0.1)])),
    (d.TOO_FEW, dict(dets=[det()], min_vehicle_count=2)),
    (d.BLUR, dict(dets=[det()], blur=50)),
    (d.COOLDOWN, dict(dets=[det()], state=saved(80))),
    (d.DUPLICATE, dict(dets=[det()], state=saved(0, A))),
    (d.CLASS_CAP, dict(dets=[det()], state=saved(0, CAR=3), caps={"CAR": 3})),
])
def test_each_rejection_reason(expected, kwargs):
    r = run(**kwargs)
    assert (r.save, r.reason) == (False, expected)


def test_checks_run_in_the_documented_order():
    state = saved(99, A, CAR=3)
    kw = dict(state=state, caps={"CAR": 3}, active_learning_enabled=False)
    assert run([det(0.3)], blur=1, **kw).reason == d.BELOW_CONFIDENCE
    assert run([det()], blur=1, min_vehicle_count=2, **kw).reason == d.TOO_FEW
    assert run([det()], blur=1, **kw).reason == d.BLUR
    assert run([det()], **kw).reason == d.COOLDOWN
    assert run([det()], frame=500, **kw).reason == d.DUPLICATE
    assert run([det()], frame=500, frame_hash=FAR, **kw).reason == d.CLASS_CAP


def test_low_confidence_path_is_marked_and_still_filtered():
    r = run([det(0.3)])
    assert (r.save, r.trigger) == (True, d.LOW_CONFIDENCE)
    assert run([det(0.3)], blur=1).reason == d.BLUR
    assert run([det(0.3)], state=saved(80)).reason == d.COOLDOWN
    assert run([det(0.3)], state=saved(0, A)).reason == d.DUPLICATE


def test_low_confidence_save_keeps_the_confident_boxes_too():
    r = run([det(0.9), det(0.3)], min_vehicle_count=2)
    assert r.trigger == d.LOW_CONFIDENCE and len(r.detections) == 2


def test_detector_is_asked_for_uncertain_hits():
    assert d.detection_floor(DEFAULT_CONFIG) == 0.25


def test_dedup_distance_boundary_and_disable():
    five = {"dhash": 0b11111, "phash": 2**64 - 1}
    six = {"dhash": 0b111111, "phash": 2**64 - 1}
    assert run([det()], state=saved(0, A), frame_hash=five).reason == d.DUPLICATE
    assert run([det()], state=saved(0, A), frame_hash=six).save
    assert run([det()], state=saved(0, A), dedup_enabled=False).save


def test_rare_class_uses_short_cooldown():
    state = saved(90, CAR=20)
    assert run([det(name="JEEP")], state=state).trigger == d.RARE
    assert run([det()], state=state).reason == d.COOLDOWN
    assert run([det(name="JEEP")], state=state, rare_class_boost=False).reason == d.COOLDOWN


def test_cap_allows_frame_with_one_open_class_and_keeps_all_boxes():
    r = run([det(), det(name="BUS")], state=saved(0, CAR=3, BUS=3), caps={"CAR": 3})
    assert r.save and len(r.detections) == 2


def test_zero_cap_means_unlimited():
    assert resolve_caps({"CAR": 0, "Micro Bus": 5}, ["CAR", "MICROBUS"]) == {"MICROBUS": 5}


def test_hash_window_is_bounded():
    state = d.SaveState()
    for i in range(10):
        state.record(i, {"dhash": i, "phash": i}, {"CAR"}, 3)
    assert len(state.recent_hashes) == 3 and state.class_frames == {"CAR": 10}


def test_class_names_match_models():
    avc = ["Tempu-Cng-Auto", "Private Car-Sedan Car", "Microbus", "Motor Cycle", "Mini Truck"]
    assert resolve_selected(["Micro Bus"], avc) == ({"Microbus"}, [])
    assert resolve_selected(["Car", "Auto Rickshaw"], avc)[0] == {"Private Car-Sedan Car", "Tempu-Cng-Auto"}
    assert resolve_selected(["MOTORCYCLE", "Tractor"], avc) == ({"Motor Cycle"}, ["Tractor"])
    assert resolve_selected([], avc) == (None, [])


def test_settings_validation_and_migration():
    assert validate_settings({"dedup_threshold": 0.92})["dedup_threshold"] == 5
    assert validate_settings({"dedup_threshold": 64})["dedup_threshold"] == 64
    for bad in ({"dedup_threshold": 65}, {"dedup_threshold": 5.5}, {"frame_step": 0}, {"confidence": "x"},
                {"low_conf_min": 0.6, "low_conf_max": 0.5}, {"per_class_caps": {"CAR": -1}}):
        with pytest.raises(SettingsError):
            validate_settings(bad)
