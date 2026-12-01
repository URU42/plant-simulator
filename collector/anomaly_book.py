"""사건 장부: 수집 서버 DB 의 anomaly_event 에 주입한 고장 모드를 적고 생성기에 외부 사건을 알려 주는 EventSource.

고장 모드 사건은 API 로 주입한 것뿐이며 이 테이블이 정답지다. 계측 이상(켰을 때)은 생성기와 같은 일정을 다시 계산해 정답지에 함께 싣는다.
정답지 코드(code): 1 정상(정상 운전 변화), 0 비정상(설비 고장), 2 계측 이상. 사건이 없는 구간은 정상(1)이다. 주입할 때 태그별 적용(단계·효과 시작)을
plan JSON 으로 함께 적어, 나중에 fault_modes.yaml 이 바뀌어도 정답지는 주입 당시 그대로 남는다.
손상 단계가 있는 고장 모드는 멈춘 뒤에도 손상 효과가 남고, repair 로 수리해야 회복한다 (정답지 damage_remains·repair_requested_at).
재시작하면 테이블에서 다시 읽어 안 멈춘 사건과 안 고친 손상을 이어 간다. 생성기 워커 스레드와 요청 핸들러가 함께 부르므로 자체 락으로 지킨다.
생성기가 이미 물어본 구간 끝(high-water)보다 앞선 주입·멈춤은 그 끝으로 미뤄 이미 만든 표본을 건드리지 않는다.
"""
from __future__ import annotations

import json
import logging
import math
import threading
from dataclasses import replace
from datetime import datetime, timezone

from collector.storage import Storage
from common.config_models import PlantConfig
from common.timefmt import from_db, to_db
from simulator import cascade as cc
from simulator.fault import (MAX_RECOVERY_SEC, RECOVERY_SEC, SEVERITY, SPEEDS, Boost, FaultEvent, FaultMode, effect_start,
                             holds_damage, plan, with_severity)
from simulator import instrument as im
from simulator.model import LAG_SNAP_SIGMA
from simulator.physics_adapter import PhysicsAdapter

log = logging.getLogger("collector.anomaly_book")


class Busy(Exception):
    """그 설비에 안 멈춘 주입 사건이 있다 (먼저 멈춰야 한다)."""


class CircuitBusy(Busy):
    """같은 수력 회로에 진행·회복·미수리 손상 중인 물리 사건이 이미 MAX_PER_CIRCUIT 개 있거나, 같은 설비의 같은 물리 파라미터가
    아직 움직이고 있다(BING-145: 회로당 두 고장까지, 연쇄 사건은 세지 않는다)."""


MAX_PER_CIRCUIT = 2


class NotApplicable(Exception):
    """모르는 고장 모드이거나, 그 설비에 걸 수 없는 고장 모드다."""


def _db(epoch: float) -> str:
    return to_db(datetime.fromtimestamp(epoch, timezone.utc))


def _epoch(s: str | None) -> float | None:
    return None if s is None else from_db(s).timestamp()


def _boost_row(b: Boost) -> dict:
    """정답지의 교호작용 규칙. 요인 곱이 아닌 규칙에는 빈 요인 칸을 싣지 않는다."""
    row = b.model_dump(exclude_none=True)
    return row if b.factors else {k: v for k, v in row.items() if k not in ("factors", "shapes")}


BUFFERED_SIGNALS = ("flow", "discharge_pressure", "redundant_discharge_pressure", "current")
BUFFER_SETTLE_SEC = 900


class AnomalyBook:
    def __init__(self, storage: Storage, plant: PlantConfig, modes: dict[str, FaultMode],
                 instrument: im.InstrumentSchedule | None = None, physics: PhysicsAdapter | None = None,
                 thermal_lag: dict[str, float] | None = None, buffer_target: str | None = None, cascade: bool = False) -> None:
        """cascade: 연쇄 규칙(BING-145)을 켠다. 수집 서버(PlantContext)는 켜고, 평가 묶음·검증 스크립트는 기본(끔)으로
        예전 단일 고장 결과를 그대로 재현한다."""
        self.storage = storage
        # 물리 온도 태그의 1차 지연(실행 설정 thermal_lag_sec, 2026-11-30): 생성기는 남은 차이가 0.1σ 아래로 줄 때 목표에 맞추므로
        # 회복에 τ·ln(Δ/0.1σ) 를 더한다(Δ = 그 태그가 움직인 크기 σ, TagPlan.shift). 예전 3τ 는 큰 변화에서 짧았다
        # (PR #28 리뷰 M1: GB-2301 윤활유 온도 +55.6σ, τ 120 s → 760 s 인데 360 s). 크기를 모르면 3τ.
        signal_of = {(e.equip_id, t.tag_id): t.signal for e in plant.equipment_by_id().values() for t in e.tags}
        self._lag_tau = {key: (thermal_lag or {})[sig] for key, sig in signal_of.items() if sig in (thermal_lag or {})}
        # 실시간 완충(트윈-2): 후속 펌프 유량·토출압·전류는 용기를 거쳐 정착한다(시정수 약 5분 → 5 % 정착 약 11분). 회복에 15분을 더한다.
        self._buffer_keys = {key for key, sig in signal_of.items()
                             if buffer_target is not None and key[0] == buffer_target and sig in BUFFERED_SIGNALS}
        self.instrument = instrument
        self.plant = plant
        self.plant_id = plant.plant.plant_id
        self.physics = physics
        self.modes = {key: mode for key, mode in modes.items()
                      if not mode.physics_only or (physics is not None and any(
                          mode.applies_to(plant.equipment_by_id()[eid]) and physics.physical_parameters(mode, eid)
                          for eid in physics.roles))}
        self.control = plant.control_by_key()
        self._lock = threading.RLock()
        self._events: dict[str, FaultEvent] = {}
        self._tags: dict[str, dict] = {}        # event_id → 태그별 적용 (손상이 남았는지 볼 때)
        self._high = -math.inf                  # 생성기가 external 로 물어본 구간 끝의 최대 (그 앞 표본은 이미 만들었다)
        # 연쇄 규칙(BING-145): 이 공장 물리 회로에서 실제로 이어지는 쌍. 노출 상태는 (원인 사건, 쌍 순번, 그 쌍의 연쇄 수) → [시각, 노출]
        self.links = cc.derive_links(plant, physics, self.modes) if cascade else []
        self._exposure: dict[tuple[str, int, int], list[float]] = {}
        for r in storage.query_dicts("SELECT * FROM anomaly_event ORDER BY start_at"):
            mode = self.modes.get(r["mode"])
            if mode is None:        # 파일에서 빠진 고장 모드: 정답지에는 남고 생성에는 더 쓰지 않는다
                log.warning("anomaly_event %s: unknown fault mode %s, not generated", r["event_id"], r["mode"])
                continue
            p = json.loads(r["plan"])
            severity, link = p.get("severity", "high"), p.get("cascade")      # 세기 기록 전 사건은 강(BING-145)
            mode = (cc.cascade_mode(mode, link["rule"], link["parameter"], link["amount"], link["rise_sec"], link["damage"])
                    if link else with_severity(mode, severity))
            self._events[r["event_id"]] = FaultEvent(r["event_id"], r["equip_id"], mode, _epoch(r["start_at"]),
                                                     _epoch(r["stop_requested_at"]), p.get("speed", 1),
                                                     _epoch(r["repair_requested_at"]), severity,
                                                     link and link["of"], link and link["rule"])
            if not all("damage" in st for st in p["stages"]):
                self._tags[r["event_id"]] = {}      # 손상 단계가 생기기 전(2026-11-23 전)에 주입한 사건: 손상이 남지 않는다

    def applicable(self, equip_id: str) -> list[FaultMode]:
        """그 설비에 걸 수 있는 고장 모드 (효과가 걸리는 태그가 하나라도 있는 것)."""
        e = self.plant.equipment_by_id()[equip_id]
        return [m for m in self.modes.values() if m.applies_to(e) and self._plan(m, equip_id)]

    def _plan(self, mode: FaultMode, equip_id: str):
        result = (self.physics.tag_plan(mode, equip_id) if self.physics
                  else plan(self.plant, mode, equip_id, self.control))
        return {key: replace(tp, recovery=tp.recovery + self._lag_extra(key, tp))
                if tp.via == "physics" and (key in self._lag_tau or key in self._buffer_keys) else tp for key, tp in result.items()}

    def _lag_extra(self, key, tp) -> int:
        extra = BUFFER_SETTLE_SEC if key in self._buffer_keys else 0
        tau = self._lag_tau.get(key)
        if tau is not None:
            extra += math.ceil(tau * math.log(max(tp.shift / LAG_SNAP_SIGMA, 1.0))) if tp.shift else math.ceil(3 * tau)
        return extra

    # --- EventSource ---------------------------------------------------------
    def external(self, start: float, end: float) -> list[FaultEvent]:
        with self._lock:
            self._advance_cascades(end)
            self._high = max(self._high, end)
            return [e for e in self._events.values()
                    if e.start < end and (e.stop is None or e.stop + MAX_RECOVERY_SEC > start
                                          or (e.repair is None or e.repair + MAX_RECOVERY_SEC > start) and self._held(e))]

    def _physical_effect_at(self, e: FaultEvent, at: float) -> bool:
        """이 사건의 물리 파라미터가 at 에 아직 0 이 아닐 수 있는가 (진행 중·멈춘 뒤 회복 중·손상 미수리·수리 뒤 회복 중)."""
        parameters = self.physics.physical_parameters(e.mode, e.equip_id)
        if not parameters:
            return False
        recovery = max(tp.recovery for tp in parameters.values())
        if e.stop is None or e.stop + recovery > at:
            return True
        return self._held(e) and (e.repair is None or e.repair + recovery > at)

    def recovery(self, e: FaultEvent) -> float:
        """고장 설비 자신의 태그 가운데 가장 느린 회복 시간 (하류 전파는 뺀다). 같은 회로 물리 태그가 완충을 거치면 그 정착까지 본다
        (회로가 다 가라앉기 전 다음 고장을 넣지 않게, 2026-11-30 트윈-2)."""
        plan_ = self._plan(e.mode, e.equip_id)
        own = max((tp.recovery for key, tp in plan_.items() if key[0] == e.equip_id and tp.hop == 0), default=RECOVERY_SEC)
        buffered = [tp.recovery for key, tp in plan_.items() if tp.via == "physics" and key in self._buffer_keys]
        return max([own, *buffered])

    def _held(self, e: FaultEvent) -> bool:
        """멈춘 사건에 수리 전까지 남는 손상 효과가 있는가 (고친 뒤에도 True)."""
        if e.event_id not in self._tags:
            self._tags[e.event_id] = self._plan(e.mode, e.equip_id)
        return holds_damage(self._tags[e.event_id], e)

    # --- 주입·멈춤 -------------------------------------------------------------
    def circuit_blockers(self, equip_id: str, mode: FaultMode, at: float) -> list[str]:
        """이 사건을 지금 열 수 없게 막는 같은 회로 물리 사건 (BING-145). 같은 설비의 같은 물리 파라미터가 아직 움직이면 그 사건,
        아니면 연쇄가 아닌 물리 사건이 이미 MAX_PER_CIRCUIT 개면 그 사건들. 막는 것이 없으면 빈 목록."""
        if self.physics is None:
            return []
        mine = set(self.physics.physical_parameters(mode, equip_id))
        if not mine:
            return []
        circuit = self.physics.circuit_of(equip_id)
        live = [e for e in self._events.values()
                if self.physics.circuit_of(e.equip_id) == circuit and self._physical_effect_at(e, at)]
        same = [e.event_id for e in live
                if e.equip_id == equip_id and mine & set(self.physics.physical_parameters(e.mode, e.equip_id))]
        if same:
            return same
        counted = [e.event_id for e in live if e.cascade_of is None]
        return counted if len(counted) >= MAX_PER_CIRCUIT else []

    def inject(self, equip_id: str, mode_id: str, at: float, speed: int = 1, severity: str = "high") -> FaultEvent:
        """at(이미 만든 구간 끝보다 앞서면 그 끝)부터 멈출 때까지 가는 사건을 연다. speed 는 진행 속도(SPEEDS),
        severity 는 고장 세기(low·mid·high = ×0.3·×0.6·×1.0, BING-145)."""
        if speed not in SPEEDS:
            raise NotApplicable(f"speed must be one of {SPEEDS}")
        if severity not in SEVERITY:
            raise NotApplicable(f"severity must be one of {tuple(SEVERITY)}")
        mode = self.modes.get(mode_id)
        if mode is None:
            raise NotApplicable(f"unknown fault mode {mode_id}")
        if not mode.applies_to(self.plant.equipment_by_id()[equip_id]):
            raise NotApplicable(f"fault mode {mode_id} does not apply to {equip_id}")
        mode = with_severity(mode, severity)
        tags = self._plan(mode, equip_id)
        if not tags:
            raise NotApplicable(f"fault mode {mode_id} has no tag to move on {equip_id}")
        with self._lock:
            at = max(at, self._high)
            if any(e.equip_id == equip_id and (e.stop is None or e.stop > at) for e in self._events.values()):
                raise Busy(equip_id)
            blocking = self.circuit_blockers(equip_id, mode, at)
            if blocking:
                raise CircuitBusy(", ".join(blocking))
            n = 1 + self.storage.query("SELECT COUNT(*) FROM anomaly_event")[0][0]
            event = FaultEvent(f"FM-{self.plant_id}-{n:04d}", equip_id, mode, at, speed=speed, severity=severity)
            self._record(event, tags)
            return event

    def _record(self, event: FaultEvent, tags: dict, cascade: dict | None = None) -> None:
        """사건을 DB(정답지)와 메모리에 적는다. 태그별 적용·물리 파라미터는 세기를 반영한 크기다."""
        mode, equip_id, at, speed = event.mode, event.equip_id, event.start, event.speed
        stages = [{"id": s.id, "name": s.name, "at_sec": s.at_sec, "nelson_quiet": s.nelson_quiet, "damage": s.damage}
                  for s in mode.stages]
        applied = [{"equip_id": k[0], "tag_id": k[1], "stage": a.stage, "start_sec": a.start, "via": tp.via, "hop": tp.hop,
                    "damage": a.damage, "recovery": tp.recovery, "boost_by": tp.boost and tp.boost.by_tags()}
                   for k, tp in tags.items() for a in tp.applied]
        boost = mode.boost and _boost_row(mode.boost)
        physical = any(tp.via == "physics" for tp in tags.values())
        recorded = {"stages": stages, "tags": applied, "unobserved": mode.unobserved,
                    "code": mode.label.code, "speed": speed, "boost": boost, "severity": event.severity}
        if cascade is not None:
            recorded["cascade"] = cascade
        if physical:
            recorded["physical_parameters"] = [
                {"stage": stage.id, **change.model_dump(), "amount": change.amount * mode.scale}
                for stage in mode.stages for change in stage.hydraulic
            ]
        self.storage.execute(
            "INSERT INTO anomaly_event (event_id, equip_id, mode, kind, cause, action, expect, plan, start_at, stop_requested_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)",
            (event.event_id, equip_id, mode.id, mode.label.kind, mode.label.cause, mode.label.action,
             None if physical or mode.expect is None else json.dumps(mode.expect, ensure_ascii=False),
             json.dumps(recorded, ensure_ascii=False), _db(at)))
        if event.stop is not None:
            self.storage.execute("UPDATE anomaly_event SET stop_requested_at = ? WHERE event_id = ?",
                                 (_db(event.stop), event.event_id))
        self._events[event.event_id] = event
        self._tags[event.event_id] = tags

    # --- 연쇄 (BING-145) -------------------------------------------------------
    def _advance_cascades(self, end: float) -> None:
        """원인 사건마다 연쇄 쌍의 노출을 end 까지 모으고, 문턱을 넘은 시각에 연쇄 사건을 연다(simulator.cascade).
        이미 만든 구간(_high) 앞은 바뀌지 않으므로 같은 사건 기록이면 언제 계산해도 같은 시각에 열린다(재시작해도 같다)."""
        if not self.links:
            return
        for cause in [e for e in self._events.values() if e.cascade_of is None]:
            if cause.stop is not None and cause.stop <= self._high:
                continue
            # 원인 하나당 연쇄 하나(사용자 확정 2026-12-01): 그 원인의 연쇄 손상이 남아 있으면 더 열지 않는다. 고치면 우선순위가
            # 가장 높은 규칙부터 다시 모은다(같은 규칙이면 재발). 같은 노출 문턱이라 예전에는 R1·R3·R4·R6 이 같은 초에 함께 열렸다.
            opened = sorted((e for e in self._events.values() if e.cascade_of == cause.event_id), key=lambda e: e.start)
            if opened and opened[-1].repair is None:
                continue
            mine = sorted(((idx, link) for idx, link in enumerate(self.links)
                           if link.cause_equip == cause.equip_id and cause.mode.id in link.cause_modes),
                          key=lambda x: (cc.PRIORITY.get(x[1].rule, len(cc.PRIORITY)), x[0]))
            since = max(cause.start, opened[-1].repair) if opened else cause.start
            for idx, link in mine:
                key = (cause.event_id, idx, len(opened))
                t, exposure = self._exposure.get(key, (since, 0.0))
                if any(e.equip_id == link.target_equip and e.cascade_of is None and self.physics is not None
                       and link.parameter in self.physics.physical_parameters(e.mode, e.equip_id)
                       and self._physical_effect_at(e, t) for e in self._events.values()):
                    self._exposure[key] = [max(t, end), exposure]     # 그 파라미터를 다른 사건이 움직이는 동안은 다음 규칙으로
                    continue
                t, exposure, fired, i = cc.advance(cause, link.drivers, t, exposure, end)
                self._exposure[key] = [t, exposure]
                if fired is not None:
                    self._open_cascade(cause, link, fired, i)
                break                                                  # 우선순위가 가장 높은 열 수 있는 규칙 하나만 모은다

    def _open_cascade(self, cause: FaultEvent, link: cc.Link, at: float, i: float) -> FaultEvent:
        base = self.modes[link.target_mode]
        amount = cc.DAMAGE_PER_I * i if link.damage else i
        rise = cc.RISE_PER_I / i if link.damage else cc.R7_RISE_SEC
        # 재시작 때 DB 에서 같은 모드를 다시 만들 수 있게 반올림한 값으로 만든다
        spec = {"of": cause.event_id, "rule": link.rule, "parameter": link.parameter, "amount": round(min(1.0, amount), 6),
                "rise_sec": round(rise, 3), "damage": link.damage, "intensity": round(i, 4), "cause_equip": cause.equip_id}
        mode = cc.cascade_mode(base, link.rule, link.parameter, spec["amount"], spec["rise_sec"], link.damage)
        n = 1 + self.storage.query("SELECT COUNT(*) FROM anomaly_event")[0][0]
        event = FaultEvent(f"FM-{self.plant_id}-{n:04d}", link.target_equip, mode, at, cause.stop, cause.speed,
                           severity=cause.severity, cascade_of=cause.event_id, rule=link.rule)
        self._record(event, self._plan(mode, link.target_equip), spec)
        log.info("cascade %s %s: %s → %s (%s, I=%.2f)", event.event_id, link.rule, cause.equip_id, link.target_equip,
                 link.parameter, i)
        return event

    def stop(self, equip_id: str | None, at: float) -> tuple[float, list[str]]:
        """그 설비(None 이면 전체)의 안 멈춘 사건을 멈춘다. 멈춤 시각은 at(이미 만든 구간 끝보다 앞서면 그 끝)이며
        (멈춤 시각, 멈춘 event_id 목록)을 돌려준다."""
        with self._lock:
            at = max(at, self._high)
            ids = [e.event_id for e in self._events.values() if (equip_id is None or e.equip_id == equip_id) and e.stop is None]
            # 원인이 멈추면 그 연쇄 사건도 멈춘다: 손상은 그 크기로 남고(수리 필요), 온도 전달(R7)은 회복한다
            ids += [e.event_id for e in self._events.values() if e.stop is None and e.cascade_of in ids and e.event_id not in ids]
            for event_id in ids:
                self.storage.execute("UPDATE anomaly_event SET stop_requested_at = ? WHERE event_id = ?", (_db(at), event_id))
                self._events[event_id] = replace(self._events[event_id], stop=at)
            return at, ids

    def repair(self, equip_id: str, at: float) -> tuple[float, list[str]]:
        """그 설비의 멈췄지만 손상이 남은(안 고친) 사건을 고친다. 수리 시각은 at(이미 만든 구간 끝이나 멈춤보다 앞서면 그쪽)이며
        (수리 시각, 고친 event_id 목록)을 돌려준다. 안 멈춘 사건은 건드리지 않는다 (먼저 멈춘다)."""
        with self._lock:
            at = max(at, self._high)
            # 연쇄 사건은 원인이 살아 있어도 바로 고칠 수 있다(멈추고 같은 시각에 고친다). 원인이 남아 있으면 노출을 다시 모아 재발한다
            live = [e.event_id for e in self._events.values() if e.equip_id == equip_id and e.stop is None and e.cascade_of]
            for event_id in live:
                self.storage.execute("UPDATE anomaly_event SET stop_requested_at = ? WHERE event_id = ?", (_db(at), event_id))
                self._events[event_id] = replace(self._events[event_id], stop=at)
            ids = [e.event_id for e in self.damaged() if e.equip_id == equip_id]
            ids += [i for i in live if i not in ids]
            for event_id in ids:
                at = max(at, self._events[event_id].stop)
            for event_id in ids:
                self.storage.execute("UPDATE anomaly_event SET repair_requested_at = ? WHERE event_id = ?", (_db(at), event_id))
                self._events[event_id] = replace(self._events[event_id], repair=at)
            return at, ids

    def damaged(self) -> list[FaultEvent]:
        """멈췄지만 손상이 남아 아직 안 고친 사건 (시작 순). 화면이 수리 버튼을 보일 때 쓴다."""
        with self._lock:
            return sorted((e for e in self._events.values() if e.stop is not None and e.repair is None and self._held(e)),
                          key=lambda e: (e.start, e.event_id))

    def active(self) -> list[FaultEvent]:
        """안 멈춘 사건 (시작 순). 화면이 설비마다 적용/해제를 고를 때 쓴다."""
        with self._lock:
            return sorted((e for e in self._events.values() if e.stop is None), key=lambda e: (e.start, e.event_id))

    # --- 정답지 ---------------------------------------------------------------
    def answer_key(self, equip_id: str | None, from_: str | None, to: str | None) -> list[dict]:
        """사건 목록(시작 순). from/to(UTC ISO 문자열)는 구간과 겹치는 사건: 시작 < to 이고 끝이 없거나 끝 ≥ from.
        끝(end_at)은 멈춤 + 회복. 손상이 남은 사건(damage_remains)은 수리 + 회복이고, 안 고쳤으면 없다(null). 단계·태그별 효과 시작은 절대 시각으로 펼치고, 멈추기 전에 시작하지 못한 것은 뺀다.
        시작 전이나 시작 시각에 멈춘 사건(표본에 나온 적 없다)은 싣지 않는다.
        계측 이상은 수집 서버에 데이터가 있는 구간(가장 이른 측정 ~ sim_now)과 겹치는 것만 싣는다."""
        where, params = ["1=1"], []
        if equip_id:
            where.append("equip_id = ?")
            params.append(equip_id)
        if to:
            where.append("start_at < ?")
            params.append(to)
        rows = self.storage.query_dicts(f"SELECT * FROM anomaly_event WHERE {' AND '.join(where)} ORDER BY start_at, event_id",
                                        params)
        out = []
        for r in rows:
            start, stop, repair = _epoch(r["start_at"]), _epoch(r["stop_requested_at"]), _epoch(r["repair_requested_at"])
            if stop is not None and stop <= start:
                continue
            p = json.loads(r["plan"])
            speed = p.get("speed", 1)           # 단계 시각은 1/speed, lag 는 그대로 (simulator.fault.effect_start)
            stage_at = {s["id"]: s["at_sec"] for s in p["stages"]}

            def started(sec: float) -> bool:
                return stop is None or start + sec / speed < stop

            stages = [{"id": s["id"], "name": s["name"], "start_at": _db(start + s["at_sec"] / speed), "nelson_quiet": s["nelson_quiet"]}
                      for s in p["stages"] if started(s["at_sec"])]
            tags = [{"equip_id": t["equip_id"], "tag_id": t["tag_id"], "stage": t["stage"], "start_at": _db(start + sec),
                     "via": t.get("via"), "hop": t.get("hop"), "damage": t.get("damage", False),
                     "recovery_sec": t.get("recovery", RECOVERY_SEC * ((t.get("hop") or 0) + 1)),   # via·hop: 2026-11-20 전 사건은 null
                     "boost_by": t.get("boost_by")}             # 교호작용으로 키운 효과면 그 by 태그 (2026-11-23)
                    for t in p["tags"]
                    for sec in [effect_start(t["start_sec"], t["start_sec"] - stage_at[t["stage"]], speed)]
                    if stop is None or start + sec < stop]
            # 멈추기 전에 시작한 효과 중 가장 느린 회복 (온도·먼 하류). 회복을 적기 전(2026-11-25 전) 사건은 60초 × (k+1)
            slow = max((t["recovery_sec"] for t in tags), default=RECOVERY_SEC)
            end_at = None if stop is None else _db(stop + slow)
            held = stop is not None and any(t["damage"] for t in tags)
            if held:        # 손상 효과는 수리 뒤 회복이 끝나야 사라진다
                end_at = None if repair is None else max(end_at, _db(repair + max(t["recovery_sec"] for t in tags if t["damage"])))
            if from_ and end_at is not None and end_at < from_:
                continue
            out.append({"event_id": r["event_id"], "equip_id": r["equip_id"], "mode": r["mode"],
                        "kind": r["kind"], "cause": r["cause"], "action": r["action"],
                        "expect": None if r["expect"] is None else json.loads(r["expect"]),
                        "code": p.get("code", 0), "speed": speed, "boost": p.get("boost"), "stages": stages, "response_tags": tags, "unobserved": p.get("unobserved", []),
                        "start_at": r["start_at"], "stop_requested_at": r["stop_requested_at"],
                        "damage_remains": held, "repair_requested_at": r["repair_requested_at"], "end_at": end_at,
                        # 고장 세기·연쇄(BING-145). 세기 기록 전 사건은 강, 연쇄가 아니면 cascade_of·rule 은 null
                        "severity": p.get("severity", "high"), "cascade_of": (p.get("cascade") or {}).get("of"),
                        "rule": (p.get("cascade") or {}).get("rule")})
            if "physical_parameters" in p:
                out[-1]["physical_parameters"] = [x for x in p["physical_parameters"] if started(stage_at[x["stage"]])]
        out += self._instrument_key(equip_id, from_, to)
        return sorted(out, key=lambda e: (e["start_at"], e["event_id"]))

    def _instrument_key(self, equip_id: str | None, from_: str | None, to: str | None) -> list[dict]:
        sim_now = self.storage.sim_now()
        if self.instrument is None or sim_now is None:
            return []
        # 수집 서버에 데이터가 있는 구간만: 가장 이른 원시 값(지워졌으면 가장 이른 1시간 집계 구간 시작)부터 sim_now 까지
        first = self.storage.query("SELECT MIN(m) FROM (SELECT MIN(ts) m FROM ts_raw UNION ALL SELECT MIN(bucket_start) FROM ts_1h)")[0][0]
        lo = max(_epoch(from_), _epoch(first or sim_now)) if from_ else _epoch(first or sim_now)
        hi = min(_epoch(to), _epoch(sim_now) + 1) if to else _epoch(sim_now) + 1
        out = []
        for ev in self.instrument.events(lo, hi):
            if equip_id and ev.equip_id != equip_id:
                continue
            mode, cause, action = im.LABEL[ev.kind]
            out.append({"event_id": ev.event_id, "equip_id": ev.equip_id, "mode": mode, "kind": im.KIND, "cause": cause,
                        "action": action, "expect": None, "code": im.CODE, "boost": None, "stages": [],
                        "response_tags": [{"equip_id": ev.equip_id, "tag_id": t, "stage": None, "start_at": _db(ev.start)}
                                          for t in ev.tag_ids],
                        "unobserved": [], "start_at": _db(ev.start), "stop_requested_at": None,
                        "damage_remains": False, "repair_requested_at": None, "end_at": _db(ev.end)})
        return out
