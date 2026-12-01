"""연쇄 고장 규칙 R1~R8 (BING-145, 사용자 확정 2026-12-01, 수치는 시연용).

앞 설비 고장이 오래·세게 이어지면 뒤(또는 같은) 설비에 새 손상 사건을 연다. 순수 계산만 한다(사건 장부가 부른다).
- 원인 강도 I(t) = 원인 사건의 그 파라미터 크기 / 세기 1 의 최종 크기 = 세기 배율 × 진행도(0~1). 원인이 진행 중일 때만 잰다.
- 노출 E: I > CASCADE_THRESHOLD 인 동안 I × 진행 속도 × 초를 더한다. E ≥ EXPOSURE_TRIGGER 면 연쇄 사건을 연다
  (강 1.0 → 약 10분, 중 0.6 → 약 16.7분, 하 0.3 → 문턱 아래라 번지지 않는다).
- 연쇄 손상 크기 = DAMAGE_PER_I × I(시작 시점), 상승 시간 = RISE_PER_I / I 초(진행 속도로 나눈다. 강 20분 → 0.5, 중 33분 → 0.3).
- 원인이 멈추면 연쇄 사건도 멈춘다(손상은 수리 전까지 남는다). 연쇄만 고치고 원인이 살아 있으면 노출을 0 부터 다시 모은다(재발).
- 연쇄 사건은 다시 원인이 되지 않는다(사슬 없음). R7 은 손상이 아닌 온도 전달이다(이송 지연, 원인이 멈추면 회복).
시간(10분·20분)은 시연용으로 압축한 값이다. 실제 마모 진행은 수 주~수 개월이다.
"""
from __future__ import annotations

from dataclasses import dataclass

from simulator.fault import FaultEvent, FaultMode, HydraulicEffect, Stage, event_tag_effect, hydraulic_plan

CASCADE_THRESHOLD = 0.4
EXPOSURE_TRIGGER = 600.0
DAMAGE_PER_I = 0.5
RISE_PER_I = 1200.0
R7_LAG_SEC = 120.0          # 흡입 온도 이송 지연 (1~3분의 가운데)
R7_RISE_SEC = 600.0         # 전달된 온도가 오르는 시간 (원인 PM-SUCTION-HOT 과 같다)
STEP_SEC = 1

RULES = {
    "R1": "흡입 손실 → 같은 펌프 마모",
    "R2": "앞 펌프 마모 파편 → 뒤 펌프 스트레이너 막힘",
    "R3": "병렬 펌프 한쪽 고장 → 다른 쪽 과부하 마모",
    "R4": "앞 펌프 막힘·마모 → 뒤 펌프 NPSH 부족 → 뒤 펌프 마모",
    "R5": "토출 제한 저유량 → 같은 펌프 마모",
    "R6": "상류 회로 유량 저하 → 하류 단일 펌프 저유량 마모(회로 간)",
    "R7": "흡입 유체 온도 → 뒤 펌프 흡입 온도 전달(손상 아님)",
    "R8": "원심 압축기 흡입 제한 → 서지 → 임펠러 손상",
}
# 원인 하나에 걸 수 있는 규칙이 여럿이면 이 순서로 하나만 연다(사용자 확정 2026-12-01: 원인과 가까운 손상부터).
# 같은 펌프(R1·R5·R8) > 뒤 펌프 마모(R4) > 뒤 스트레이너(R2) > 병렬 짝(R3) > 회로 간(R6) > 온도 전달(R7)
PRIORITY = {"R1": 0, "R5": 1, "R8": 2, "R4": 3, "R2": 4, "R3": 5, "R6": 6, "R7": 7}
SUCTION = frozenset({"PM-SUCTION-LOSS", "PM-SUCTION-HOT"})
FLOW_LOSS = frozenset({"PM-SUCTION-LOSS", "PM-SUCTION-HOT", "PM-IMPELLER-WEAR", "PM-DISCHARGE-VALVE-RESTRICTION"})


@dataclass(frozen=True)
class Link:
    """연쇄 규칙 한 쌍: 원인 설비의 cause_modes 사건이 drivers 파라미터로 target 설비의 target_mode(parameter)를 연다."""

    rule: str
    cause_equip: str
    cause_modes: frozenset[str]
    drivers: frozenset[str]
    target_equip: str
    target_mode: str
    parameter: str
    damage: bool = True


def derive_links(plant, physics, modes: dict[str, FaultMode]) -> list[Link]:
    """공장 물리 회로(결합·단일·압축기)와 시나리오 매핑에서 실제로 걸 수 있는 연쇄 쌍만 만든다."""
    adapters = getattr(physics, "adapters", None)
    if physics is None or adapters is None:
        return []
    from simulator.physics_adapter import PhysicsAdapter
    from simulator.physics_compressor import CompressorAdapter
    from simulator.physics_single import SingleAdapter
    by_id = plant.equipment_by_id()

    def params(eid: str, mode_id: str) -> set[str]:
        mode = modes.get(mode_id)
        if mode is None or eid not in by_id or not mode.applies_to(by_id[eid]):
            return set()
        return set(physics.physical_parameters(mode, eid))

    links: list[Link] = []

    def add(rule, cause, cause_modes, drivers, target, target_mode, parameter, damage=True):
        usable = frozenset(m for m in cause_modes if params(cause, m) & drivers)
        if usable and parameter in params(target, target_mode):
            links.append(Link(rule, cause, usable, frozenset(drivers), target, target_mode, parameter, damage))

    pumps: list[str] = []
    upstream: list[tuple[str, str]] = []
    for a in adapters:
        if isinstance(a, PhysicsAdapter):
            pumps += [a.primary, a.second, a.downstream]
            if a.case.station.topology == "parallel":
                upstream += [(a.primary, a.downstream), (a.second, a.downstream)]
                for x, y in ((a.primary, a.second), (a.second, a.primary)):
                    add("R3", x, FLOW_LOSS, {"strainer_blockage", "impeller_wear", "valve_restriction",
                                             "suction_temperature_rise"}, y, "PM-IMPELLER-WEAR", "impeller_wear")
            else:
                upstream += [(a.primary, a.second), (a.second, a.downstream)]
        elif isinstance(a, SingleAdapter) and a.case.kind == "pump":
            pumps.append(a.primary)
    for x in pumps:
        add("R1", x, SUCTION, {"strainer_blockage", "suction_temperature_rise"}, x, "PM-IMPELLER-WEAR", "impeller_wear")
    for u, d in upstream:
        add("R2", u, {"PM-IMPELLER-WEAR"}, {"impeller_wear"}, d, "PM-SUCTION-LOSS", "strainer_blockage")
        add("R4", u, {"PM-SUCTION-LOSS", "PM-IMPELLER-WEAR"}, {"strainer_blockage", "impeller_wear"}, d,
            "PM-IMPELLER-WEAR", "impeller_wear")
    for x in pumps:
        add("R5", x, {"PM-DISCHARGE-VALVE-RESTRICTION"}, {"valve_restriction"}, x, "PM-IMPELLER-WEAR", "impeller_wear")
    for si, ci in getattr(physics, "follow", {}).items():
        single, coupled = adapters[si], adapters[ci]
        if isinstance(single, SingleAdapter) and single.case.kind == "pump":
            for m in coupled.roles:
                add("R6", m, FLOW_LOSS, {"strainer_blockage", "impeller_wear", "valve_restriction"}, single.primary,
                    "PM-IMPELLER-WEAR", "impeller_wear")
    for x in pumps:
        for d, (hop, via) in plant.downstream([x], 1).items():
            if via == "process" and d in pumps:
                add("R7", x, {"PM-SUCTION-HOT"}, {"suction_temperature_rise"}, d, "PM-SUCTION-HOT",
                    "suction_temperature_rise", damage=False)
    for a in adapters:
        if isinstance(a, CompressorAdapter) and a.case.kind == "centrifugal":
            add("R8", a.primary, {"CC-SUCTION-RESTRICTION"}, {"strainer_blockage"}, a.primary, "CC-FOULING", "impeller_wear")
    return links


def _drivers(event: FaultEvent, drivers: frozenset[str]) -> list[tuple]:
    """원인 사건의 강도 파라미터별 (적용 목록, 세기 1 의 최종 크기)."""
    full: dict[str, float] = {}
    for stage in event.mode.stages:
        for change in stage.hydraulic:
            full[change.parameter] = full.get(change.parameter, 0.0) + change.amount
    return [(tp, full[name]) for name, tp in hydraulic_plan(event.mode).items() if name in drivers and full.get(name)]


def intensity(event: FaultEvent, drivers: frozenset[str] | list, at: float) -> float:
    """원인 강도 I = 세기 배율 × 진행도. 원인이 멈춘 뒤는 0 (성장 멈춤)."""
    if at < event.start or (event.stop is not None and at >= event.stop):
        return 0.0
    parts = _drivers(event, drivers) if isinstance(drivers, frozenset) else drivers
    return max((event_tag_effect(tp, event, at)[0] / full for tp, full in parts), default=0.0)


def cascade_mode(base: FaultMode, rule: str, parameter: str, amount: float, rise_sec: float, damage: bool) -> FaultMode:
    """연쇄 사건의 고장 모드: 원래 모드(정답 분류·시나리오 매핑 ID)를 그대로 쓰고 단계만 그 파라미터 하나로 바꾼다.
    경험 효과·교호작용은 싣지 않는다(물리 회로 해만 따른다)."""
    lag = 0.0 if damage else R7_LAG_SEC
    stage = Stage(id="C1", name=f"연쇄 {rule}: {RULES[rule]}", at_sec=lag, damage=damage,
                  hydraulic=[HydraulicEffect(parameter=parameter, amount=min(1.0, amount), rise_sec=rise_sec)])
    return base.model_copy(update={"stages": [stage], "scale": 1.0, "boost": None, "expect": None})


def advance(event: FaultEvent, drivers: frozenset[str], t: float, exposure: float, end: float,
            ) -> tuple[float, float, float | None, float]:
    """t 부터 end(원인이 멈췄으면 멈춤)까지 노출을 모은다. (다음 t, 노출, 연쇄 시작 시각 또는 None, 그때 강도)."""
    limit = end if event.stop is None else min(end, event.stop)
    parts = _drivers(event, drivers)
    while t < limit:
        i = intensity(event, parts, t)
        if i > CASCADE_THRESHOLD:
            exposure += i * event.speed * STEP_SEC
            if exposure >= EXPOSURE_TRIGGER:
                return t + STEP_SEC, exposure, t, i
        t += STEP_SEC
    return t, exposure, None, 0.0
