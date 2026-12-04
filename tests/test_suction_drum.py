"""후속 펌프 흡입 드럼(탑·드럼 대용모델) — 다섯 공장 연결 회로 (2026-12-04 CDU·RHDS·VRDS 추가, synthetic).

입력 펌프 변화가 후속 펌프 흡입압으로 바로 전달되던 직결 가정을 없앴는지, 정상점·시간 완충 정착값이 맞는지 본다.
"""
import pytest

from simulator.dynamic_buffer import DynamicRegistry
from simulator.static_calc import Registry, flow_control_off
from scripts.twin_expectations import PLANTS
from scripts.verify_circuits import open_plant

NEW = ("cdu", "rhds", "vrds")


def product(a, *amounts):
    r = a.solve(*amounts)
    return r, next(b for b in r.branches if b.branch_id == a.case.downstream_branch)


@pytest.mark.parametrize("key", PLANTS)
def test_every_coupled_circuit_has_a_steady_suction_drum_at_the_normal_point(key):
    a = open_plant(key)[3]
    branch = next(b for b in a.case.network.branches if b.branch_id == a.case.downstream_branch)
    assert branch.drum is not None and branch.drum.level_valve_share == 0.5
    _, p = product(a, *(0,) * 7)
    assert p.drum_state == "steady" and p.level_valve_opening == pytest.approx(0.5, rel=1e-6)
    assert p.booster_suction_abs_pa == pytest.approx(branch.drum.inlet_abs_pa, rel=1e-9)
    assert p.booster_flow_m3_s == pytest.approx(p.flow_m3_s, rel=1e-9)        # 정상: 유출 = 유입


@pytest.mark.parametrize("key", PLANTS)
@pytest.mark.parametrize("index", [0, 1, 2, 5, 6])          # 입력 펌프·둘째 펌프 막힘·마모, 밸브 제한
def test_input_pump_fault_does_not_reach_the_downstream_suction(key, index):
    a = open_plant(key)[3]
    _, base = product(a, *(0,) * 7)
    _, p = product(a, *(1.0 if j == index else 0 for j in range(7)))
    # 드럼 액위가 받아 흡입압은 드럼 압력 그대로다(직결 때는 RHDS P-3101 마모 최대에서 PI-S-P3102 −7σ).
    assert p.booster_suction_abs_pa == pytest.approx(base.booster_suction_abs_pa, rel=1e-9)
    assert p.drum_state == "steady"


@pytest.mark.parametrize("key", PLANTS)
@pytest.mark.parametrize("index", [3, 4])                   # 후속 펌프 막힘·마모
def test_downstream_pump_fault_does_not_move_the_input_pumps(key, index):
    a = open_plant(key)[3]
    base = a.sensor_centers(a.solve(*(0,) * 7))
    moved = a.sensor_centers(a.solve(*(1.0 if j == index else 0 for j in range(7))))
    for pump in (a.primary, a.second):
        for signal in ("flow", "discharge_pressure", "current"):
            tag = a.keys[pump].get(signal)
            if tag is not None:
                assert moved[tag] == pytest.approx(base[tag], rel=1e-9), (pump, signal)


REG = Registry(plants=("hou", *NEW))
DYN = DynamicRegistry(REG)


def settle(key: str, pid: str) -> tuple[dict, dict, dict]:
    """입력 펌프 원인 최대를 60초에 넣고 2시간 뒤 시간 정착값, 같은 조건(개방 회로)의 정적값, 정상값."""
    m = DYN.get(key)
    changes = {"causes": [{"parameter": pid, "value": 1.0}]}
    run = m.simulate({"timeline": [{"at_sec": 60, "changes": changes}], "duration_sec": 7200, "sample_sec": 600})
    with flow_control_off():
        st = REG.get(key).calculate(changes)
    rows = [t for t in st["tags"] if t["equip_id"] == m.cfg.target]
    return run["samples"][-1], {t["tag_id"]: t["value"] for t in rows}, {t["tag_id"]: t["normal"] for t in rows}


@pytest.mark.parametrize("key", ("hou", *NEW))
def test_buffer_holds_the_setpoint_at_the_normal_point(key):
    m = DYN.get(key)
    run = m.simulate({"timeline": [], "duration_sec": 1800, "sample_sec": 300})
    assert all(s["level_m"] == pytest.approx(m.cfg.vessel.setpoint_m, abs=1e-9) for s in run["samples"])


@pytest.mark.parametrize("key,feed", [("hou", "P-2101"), ("rhds", "P-3101"), ("vrds", "P-4101")])
@pytest.mark.parametrize("kind", ["strainer_blockage", "impeller_wear"])
def test_buffer_settles_to_the_static_drum_value(key, feed, kind):
    """시간 완충 정착값 = 정적 드럼 계산값(같은 방향·같은 크기). RHDS·VRDS 직결 때는 후속 토출압이 반대로 갔다(정적 −, 시간 +)."""
    last, static, normal = settle(key, f"{feed}/{kind}")
    for tag, value in last["tags"].items():
        if tag not in static:
            continue
        span = abs(static[tag] - normal[tag])
        assert value == pytest.approx(static[tag], abs=max(0.05 * span, 1e-3)), tag
        assert (value - normal[tag]) * (static[tag] - normal[tag]) >= 0, tag


@pytest.mark.parametrize("kind", ["strainer_blockage", "impeller_wear"])
def test_cdu_buffer_direction_matches_static_but_fixed_split_flow_gap_remains(kind):
    """CDU(open-issues 80): 시간 완충은 제품 유입을 alpha × 입력 유량(고정 분배 0.26)으로 두고, 정적 드럼은 헤더 수압으로
    나눈다. 방향은 같아졌지만(직결 때 후속 토출압이 반대) 유량 차이는 남는다. 고치면 이 기대를 바꾼다."""
    last, static, normal = settle("cdu", f"P-8101A/{kind}")
    for tag in ("FI-8401A", "PI-8401B", "II-8401A"):
        assert (last["tags"][tag] - normal[tag]) * (static[tag] - normal[tag]) > 0, tag
    gap = abs(last["tags"]["FI-8401A"] - static["FI-8401A"])
    assert 1.0 < gap < 12.0
