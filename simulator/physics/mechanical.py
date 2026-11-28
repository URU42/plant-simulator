"""회전기계 진동·베어링 온도 반경험 모델 (D14b, 2026-11-28). 모든 계수는 synthetic assumption 이다.

회로 해(회전수·유량·축 동력)와 마모·오염 크기에서 진동·베어링 온도의 '정상 대비 변화'를 낸다.
- 진동  v = μ · (N/N0)² · (1 + A·(q − 1)² + B·w)
    q = (Q/Q0)/(N/N0): 회전수로 옮긴 최고효율점(정상 운전점을 BEP 로 본다) 대비 유량비, w = 마모·오염 크기(0~1, 검증 최대 1).
    A = 1.0: 유량이 BEP 에서 20 % 벗어나면 진동 +4 %. B = 마모 1 에서 기존 경험 효과와 같은 크기(펌프 5σ, 압축기 3σ).
- 베어링 온도  T = μ + K_P·(P/P0 − 1) + K_N·(N/N0 − 1) + K_w·w
    K_P = 10 K(축 동력 10 % → +1 K), K_N = 10 K, K_w = 마모 1 에서 기존 경험 효과와 같은 크기(펌프 3σ, 압축기 2σ).
캐비테이션 맥동·윤활 불량·서지·액체 충격으로 생기는 진동·온도 상승은 이 모델에 없다. 그런 고장의 기존 경험 효과는 위에 그대로 얹힌다.
"""
from __future__ import annotations

from dataclasses import dataclass

from common.config_models import TagKey

OFF_BEP = 1.0
LOAD_K = 10.0
SPEED_K = 10.0
UNBALANCE_Z = {"pump": 5.0, "fan": 5.0, "compressor": 3.0}      # 진동 (σ 배수, 마모 1)
BEARING_WEAR_Z = {"pump": 3.0, "fan": 3.0, "compressor": 2.0}   # 베어링 온도 (σ 배수, 마모 1)
VIBRATION = ("vibration", "shaft_vibration")


@dataclass(frozen=True)
class Machine:
    """한 설비의 진동·베어링 태그와 기계 종류."""
    equip_id: str
    kind: str
    vibration: tuple[TagKey, ...]
    bearing: tuple[TagKey, ...]

    @property
    def keys(self) -> set[TagKey]:
        return set(self.vibration) | set(self.bearing)


def machine(equipment, kind: str) -> Machine:
    """마스터 설비 → 진동·베어링 태그. 태그가 없으면 빈 묶음."""
    vib = tuple((equipment.equip_id, t.tag_id) for t in equipment.tags if t.signal in VIBRATION)
    bear = tuple((equipment.equip_id, t.tag_id) for t in equipment.tags if t.signal == "bearing_temp")
    return Machine(equipment.equip_id, kind, vib, bear)


def centers(m: Machine, control: dict[TagKey, tuple[float, float]], speed: float, flow: float, power: float,
            wear: float) -> dict[TagKey, float]:
    """speed·flow·power 는 정상 대비 비율(정상 = 1), wear 는 0~1(심각 구간은 1 넘음). 정지(speed 0)는 진동 0·온도 μ."""
    out: dict[TagKey, float] = {}
    q = flow / speed if speed > 0 else 1.0
    for key in m.vibration:
        mu, sd = control[key]
        out[key] = mu * speed ** 2 * (1 + OFF_BEP * (q - 1) ** 2 + UNBALANCE_Z[m.kind] * sd / mu * wear)
    for key in m.bearing:
        mu, sd = control[key]
        out[key] = mu + LOAD_K * (power - 1) + SPEED_K * (speed - 1) + BEARING_WEAR_Z[m.kind] * sd * wear
    return out
