"""압축기 물리 회로(D14a, 2026-11-28)를 기존 태그·고장 사건에 연결한다. 역할은 'compressor'(압축기)와 'driver'(축 구동 사슬).

- 압축기 자신의 흡입·토출 압력, 흡입·토출 온도, 유량(Nm3/h), 단간 압력은 회로 해를 따른다.
- 축 구동 사슬(driven_by: 기어박스 → 전동기·터빈·팽창기)의 회전수 효과는 회로의 회전수 비로 들어간다.
  전동기 전류는 축 동력에 비례한다(마스터 μ × W/W0). 회전수 태그는 기존대로 생성기가 구동기 값을 넘긴다.
- 그 밖의 태그(진동·베어링 온도·축 변위·윤활유)는 기존 경험 효과 그대로다(D14b 에서 바꾼다).
모든 수치는 synthetic assumption 이다. 서지·액체 유입 같은 충격·맥동은 계산하지 않는다.
"""
from __future__ import annotations

from dataclasses import replace
from functools import lru_cache
from pathlib import Path

from common.config_models import ConfigError, PlantConfig, TagKey, load_yaml
from simulator.fault import FaultEvent, FaultMode, TagPlan, event_tag_effect, hydraulic_plan, plan
from simulator.physics import mechanical
from simulator.physics.compressor import CompressorCase, CompressorResult

PRESSURE_PA = {"kg/cm2(g)": 98066.5, "bar(g)": 100_000.0}
TEMP_UNITS = ("DEG C", "°C", "degC")
SIGNALS = ("suction_pressure", "discharge_pressure", "interstage_pressure", "suction_temp", "discharge_temp", "flow")
PARAMETERS = {"centrifugal": frozenset({"strainer_blockage", "impeller_wear", "suction_temperature_rise"}),
              "reciprocating": frozenset({"strainer_blockage", "valve_leak", "suction_temperature_rise"})}
DRIVER_SPEED = "driver_speed"       # 구동기 회전수 효과(σ 배수) → 회전수 비. 고장 카탈로그 물리 파라미터가 아니다
GEARBOX_PARAMETERS = frozenset({"lube_degradation", "gear_wear"})     # 축 사슬 기어박스(트윈-3, 2026-11-30)
OIL_SIGNALS = ("oil_pressure", "oil_temp")


class CompressorAdapter:
    overlay_unmapped = True     # 회로가 계산하지 않는 모드의 경험 효과를 회로 해 위에 얹는다 (PhysicsBundle.tag_plan)

    def __init__(self, plant: PlantConfig, path: Path) -> None:
        self.plant = plant
        self.control = plant.control_by_key()
        try:
            self.case = CompressorCase.model_validate(load_yaml(path)["compressor"])
            self._bind()
            normal = self.solve(0, 0, 0, 0, 1.0)
            for args in ((1, 0, 0, 0, 1.0), (0, 1, 0, 0, 1.0), (0, 0, 1, 0, 1.0), (0, 0, 0, 1, 1.0)):
                self.solve(*args)
            self.normal = normal
        except (OSError, ValueError, KeyError) as exc:
            raise ConfigError(f"physics {path}: {exc}") from exc

    def _bind(self) -> None:
        case, equipment = self.case, self.plant.equipment_by_id()
        e = equipment.get(case.equip_id)
        if case.plant_id != self.plant.plant.plant_id or e is None or e.unit_id != case.unit_id or e.driven_by != case.driver:
            raise ValueError("압축기 회로의 공장·설비·Unit·구동기가 마스터와 일치해야 합니다.")
        self.primary = case.equip_id
        self.circuit_id = f"compressor:{case.equip_id}"
        self.keys: dict[str, TagKey] = {}
        self.units: dict[str, str] = {}
        for t in e.tags:
            if t.signal in SIGNALS:
                ok = (t.unit in PRESSURE_PA if t.signal.endswith("_pressure") else t.unit in TEMP_UNITS if t.signal.endswith("_temp")
                      else t.unit == "Nm3/h")
                if not ok or t.signal in self.keys:
                    raise ValueError(f"{case.equip_id}/{t.tag_id}: 지원하지 않는 단위이거나 신호가 중복됩니다({t.unit}).")
                self.keys[t.signal] = (case.equip_id, t.tag_id)
                self.units[t.signal] = t.unit
        if not {"suction_pressure", "discharge_pressure", "flow"} <= set(self.keys):
            raise ValueError(f"{case.equip_id}: 흡입·토출 압력과 유량 태그가 필요합니다.")
        if case.kind == "reciprocating" and "interstage_pressure" not in self.keys:
            raise ValueError(f"{case.equip_id}: 왕복동 2단은 단간 압력 태그가 필요합니다.")
        # 축 구동 사슬(바로 위 구동기부터 맨 위까지)과 회전수·전류 태그
        self.chain: list[str] = []
        d = e.driven_by
        while d is not None:
            self.chain.append(d)
            d = equipment[d].driven_by
        self.speed_keys = {d: (d, t.tag_id) for d in self.chain for t in equipment[d].tags if t.signal == "speed"}
        self.current_keys = [(d, t.tag_id) for d in self.chain for t in equipment[d].tags if t.signal == "current"]
        self.roles = {case.equip_id: "compressor"} | {d: "driver" for d in self.chain}
        # 축 사슬 기어박스의 윤활유 압력·온도(트윈-3): 윤활 열화 원인 값으로 계산하는 물리 태그
        self.gearboxes = [d for d in self.chain if equipment[d].type == "GB"]
        self.oil_keys = {g: {t.signal: (g, t.tag_id) for t in equipment[g].tags if t.signal in OIL_SIGNALS} for g in self.gearboxes}
        self.tag_keys = set(self.keys.values()) | set(self.current_keys) | {k for ks in self.oil_keys.values() for k in ks.values()}
        self.calc_keys: dict[str, TagKey] = {}
        self.parameters = PARAMETERS[case.kind]
        # 진동·베어링 (D14b): 압축기와 축 사슬(기어박스·구동기). 중심값만 물리, 경험 효과는 위에 얹힌다
        self.machines = [mechanical.machine(equipment[x], "compressor") for x in (case.equip_id, *self.chain)]
        self.mech_keys = {key for m in self.machines for key in m.keys}
        # 윤활 열화가 치면 마모 효과를 키우는 배율(교호작용 I6 와 같은 뜻). 대조 실험에서 I6 를 끄면 0 이 된다(PlantGenerator)
        self.lube_gear_gain = mechanical.LUBE_GEAR_GAIN
        self._solve_cached = lru_cache(maxsize=512)(
            lambda c, w, t, leak, n, ps: self.case.solve(c, w, t, leak, n, ps))

    # --- 기존 어댑터와 같은 이름 ---------------------------------------------------------------
    def circuit_of(self, equip_id: str) -> str | None:
        return self.circuit_id if equip_id in self.roles else None

    def circuits(self) -> list[dict]:
        return [{"id": self.circuit_id, "kind": f"{self.case.kind}_compressor", "equipment": [self.primary, *self.chain],
                 "source": self.primary, "downstream": None, "path": [self.primary],
                 "unit_id": self.case.unit_id, "provenance": self.case.provenance, "cavitation_model": False}]

    def physical_parameters(self, mode: FaultMode, equip_id: str) -> dict[str, TagPlan]:
        if equip_id == self.primary:
            return {name: tp for name, tp in hydraulic_plan(mode).items() if name in self.parameters}
        if equip_id in self.gearboxes:
            gear = {name: tp for name, tp in hydraulic_plan(mode).items() if name in GEARBOX_PARAMETERS}
            if gear:
                return gear
        key = self.speed_keys.get(equip_id)
        if key is None:
            return {}
        tp = plan(self.plant, mode, equip_id, self.control).get(key)
        return {DRIVER_SPEED: tp} if tp is not None else {}

    def tag_plan(self, mode: FaultMode, equip_id: str) -> dict[TagKey, TagPlan]:
        parameters = self.physical_parameters(mode, equip_id)
        result = {key: tp for key, tp in plan(self.plant, mode, equip_id, self.control).items()
                  if key not in self.tag_keys and (not parameters or tp.via != "process")}
        if parameters:
            applied = tuple(change for tp in parameters.values() for change in tp.applied)
            result.update({key: TagPlan(applied, (), via="physics", recovery=max(tp.recovery for tp in parameters.values()))
                           for key in sorted(self.tag_keys)})
        return result

    def parameter_plans(self, events: list[FaultEvent]):
        return [(event, params) for event in events if (params := self.physical_parameters(event.mode, event.equip_id))]

    def state(self, epoch: int, plans) -> CompressorResult:
        amounts: dict[str, float] = {}
        speed = 1.0
        for event, parameters in plans:
            for name, tp in parameters.items():
                amount, _ = event_tag_effect(tp, event, epoch)
                if name == DRIVER_SPEED:
                    speed *= self.speed_ratio(event.equip_id, amount)
                else:
                    amounts[name] = max(amounts.get(name, 0.0), min(1.0, amount))
        r = self.solve(amounts.get("strainer_blockage", 0.0), amounts.get("impeller_wear", 0.0),
                       amounts.get("suction_temperature_rise", 0.0), amounts.get("valve_leak", 0.0), speed)
        if amounts.get("lube_degradation") or amounts.get("gear_wear"):
            r = replace(r, lube=amounts.get("lube_degradation", 0.0), gear=amounts.get("gear_wear", 0.0))
        return r

    def speed_ratio(self, driver: str, z: float) -> float:
        """구동기 회전수 효과(σ 배수) → 회전수 비. 사슬의 회전수는 모두 같은 비로 움직인다."""
        mu, sd = self.control[self.speed_keys[driver]]
        return max(0.05, 1 + z * sd / mu)

    def solve(self, clog: float, wear: float, temp_rise: float, leak: float, speed: float,
              source_abs_pa: float | None = None) -> CompressorResult:
        return self._solve_cached(clog, wear, temp_rise, leak, speed, source_abs_pa)

    def sensor_centers(self, state: CompressorResult, calc_only: bool = False) -> dict[TagKey, float]:
        atm, out = self.case.atmospheric_pa, {}
        for signal, key in self.keys.items():
            unit = self.units[signal]
            if signal == "suction_pressure":
                out[key] = (state.suction_abs_pa - atm) / PRESSURE_PA[unit]
            elif signal == "discharge_pressure":
                out[key] = (state.discharge_abs_pa - atm) / PRESSURE_PA[unit]
            elif signal == "interstage_pressure":
                out[key] = (state.interstage_abs_pa - atm) / PRESSURE_PA[unit]
            elif signal == "suction_temp":
                out[key] = state.suction_temp_k - 273.15
            elif signal == "discharge_temp":
                out[key] = state.discharge_temp_k - 273.15
            else:
                out[key] = state.mass_flow_kg_s / self.case.gas.normal_density * 3600
        for key in self.current_keys:
            out[key] = self.control[key][0] * state.shaft_w / self.normal.shaft_w
        n = self.normal
        for m in self.machines:
            gb = m.equip_id in self.gearboxes
            out.update(mechanical.centers(m, self.control, state.speed_ratio / n.speed_ratio, state.mass_flow_kg_s / n.mass_flow_kg_s,
                                          state.shaft_w / n.shaft_w, state.wear if m.equip_id == self.primary else 0.0,
                                          lube=state.lube if gb else 0.0, gear=state.gear if gb else 0.0,
                                          lube_gain=self.lube_gear_gain,
                                          fluid_dt=state.suction_temp_k - n.suction_temp_k if m.equip_id == self.primary else 0.0))
        for g in self.gearboxes:
            out.update(mechanical.oil_centers(self.oil_keys[g], self.control, state.lube))
        return out
