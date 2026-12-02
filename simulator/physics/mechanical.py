"""회전기계 진동·베어링 온도 반경험 모델 (D14b, 2026-11-28). 모든 계수는 synthetic assumption 이다.

회로 해(회전수·유량·축 동력)와 마모·오염 크기에서 진동·베어링 온도의 '정상 대비 변화'를 낸다.
- 진동  v = μ · (N/N0)² · (1 + A·(q − 1)² + B·w)
    q = (Q/Q0)/(N/N0): 회전수로 옮긴 최고효율점(정상 운전점을 BEP 로 본다) 대비 유량비, w = 마모·오염 크기(0~1, 검증 최대 1).
    A = 1.0: 유량이 BEP 에서 20 % 벗어나면 진동 +4 %. B = 마모 1 에서 기존 경험 효과와 같은 크기(펌프 5σ, 압축기 3σ).
- 베어링 온도  T = μ + K_P·(P/P0 − 1) + K_N·(N/N0 − 1) + K_w·w
    K_P = 10 K(축 동력 10 % → +1 K), K_N = 10 K, K_w = 마모 1 에서 기존 경험 효과와 같은 크기(펌프 3σ, 압축기 2σ).
    + K_F·ΔT_fluid(2026-12-02): 취급 유체 온도가 정상보다 ΔT 오르면 축·케이싱을 타고 베어링으로 열이 전해진다.
    K_F = 펌프 0.3(액체, 1 K → 0.3 K), 압축기 0.1(기체는 열용량이 작다), 팬 0. synthetic assumption.
    이 항이 없을 때 흡입 고온에서 밀도 저하로 축 동력이 줄어 베어링 온도가 오히려 내려가는 결과가 나왔다.
- 캐비테이션 진동(2026-11-30 트윈-3): v 에 (1 + C·sd/μ·c) 를 곱한다. c = 정상 대비 NPSH 여유 감소분 / (정상 여유 − 1),
    0~1 로 자른다(여유 1 = NPSHa 가 NPSHr 과 같음). C = 6σ: 여유가 1 까지 줄면 진동 +6σ(경보 한계 부근).
    양정이 떨어지기 전 초기 캐비테이션에서 진동·소음이 먼저 는다는 것을 단순화했다. 여유가 큰 펌프는 같은 막힘에도 작게 오른다.
윤활 불량·서지·액체 충격으로 생기는 진동·온도 상승은 이 모델에 없다. 그런 고장의 기존 경험 효과는 위에 그대로 얹힌다.
"""
from __future__ import annotations

from dataclasses import dataclass

from common.config_models import TagKey

OFF_BEP = 1.0
LOAD_K = 10.0
SPEED_K = 10.0
UNBALANCE_Z = {"pump": 5.0, "fan": 5.0, "compressor": 3.0}      # 진동 (σ 배수, 마모 1)
BEARING_WEAR_Z = {"pump": 3.0, "fan": 3.0, "compressor": 2.0}   # 베어링 온도 (σ 배수, 마모 1)
CAVITATION_Z = 6.0                                               # 진동 (σ 배수, NPSH 여유가 1 까지 줄었을 때)
FLUID_TEMP_K = {"pump": 0.3, "fan": 0.0, "compressor": 0.1}      # 베어링 온도 (K / 유체 온도 1 K 상승)
# 기어박스 윤활(2026-11-30 트윈-3, synthetic). 진동·베어링 크기(σ 배수, 원인 값 1)는 GB-LUBE-WEAR 경험 효과와 같다.
# 윤활유 압력·온도는 경험 효과도 같은 물리량(rel −0.20·delta +10)으로 맞췄다(PR #28 리뷰 M4).
# 윤활유 압력·온도는 σ 배수가 아니라 물리량으로 둔다(2026-11-30 재평가): 마스터 σ 가 매우 작아(압력 σ 0.18 %) 6σ 는
# 0.02 kg/cm2 로 윤활 불량이라 부르기 어렵고 계산 허용 오차(1 %)보다 작아 AI 가 '관측 불가'로 판정했다.
# 펌프 마모·필터 막힘·누설로 공급 압력이 정상의 20 % 떨어지고, 냉각 저하·마찰열로 유온이 10 K 오르는 것을 윤활 열화 1 로 본다.
LUBE_OIL_PRESSURE_REL = 0.20   # 윤활 열화 → 윤활유 공급 압력 저하(정상 대비 비율)
LUBE_OIL_TEMP_K = 10.0         # 윤활 열화 → 윤활유 온도 상승(K)
LUBE_BEARING_Z = 4.0           # 윤활 열화 → 베어링 온도 상승(유막 얇아짐)
GEAR_VIBRATION_Z = 10.0        # 치면 마모 → 맞물림 진동
GEAR_BEARING_Z = 12.0          # 치면 마모 → 베어링 온도
LUBE_GEAR_GAIN = 0.5           # 윤활이 나쁠수록 치면 마모 효과가 커진다(교호작용 I6 과 같은 최대 ×1.5)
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


def cavitation_index(margin: float | None, normal_margin: float | None) -> float:
    """정상 대비 NPSH 여유 감소분 / (정상 여유 − 1), 0~1. 여유 계산이 없으면 0."""
    if margin is None or normal_margin is None or normal_margin <= 1:
        return 0.0
    return min(1.0, max(0.0, (normal_margin - margin) / (normal_margin - 1)))


def oil_centers(keys: dict[str, TagKey], control: dict[TagKey, tuple[float, float]], lube: float) -> dict[TagKey, float]:
    """기어박스 윤활유 압력·온도(signal → 태그). lube = 윤활 열화 0~1."""
    out: dict[TagKey, float] = {}
    if "oil_pressure" in keys:
        mu, sd = control[keys["oil_pressure"]]
        out[keys["oil_pressure"]] = mu * (1 - LUBE_OIL_PRESSURE_REL * lube)
    if "oil_temp" in keys:
        mu, sd = control[keys["oil_temp"]]
        out[keys["oil_temp"]] = mu + LUBE_OIL_TEMP_K * lube
    return out


def centers(m: Machine, control: dict[TagKey, tuple[float, float]], speed: float, flow: float, power: float,
            wear: float, cavitation: float = 0.0, lube: float = 0.0, gear: float = 0.0,
            lube_gain: float = LUBE_GEAR_GAIN, fluid_dt: float = 0.0) -> dict[TagKey, float]:
    """speed·flow·power 는 정상 대비 비율(정상 = 1), wear 는 0~1(심각 구간은 1 넘음). 정지(speed 0)는 진동 0·온도 μ.
    fluid_dt 는 취급 유체(흡입) 온도의 정상 대비 변화(K)."""
    out: dict[TagKey, float] = {}
    q = flow / speed if speed > 0 else 1.0
    for key in m.vibration:
        mu, sd = control[key]
        out[key] = (mu * speed ** 2 * (1 + OFF_BEP * (q - 1) ** 2 + UNBALANCE_Z[m.kind] * sd / mu * wear)
                    * (1 + CAVITATION_Z * sd / mu * cavitation)
                    * (1 + GEAR_VIBRATION_Z * sd / mu * gear * (1 + lube_gain * lube)))
    for key in m.bearing:
        mu, sd = control[key]
        out[key] = (mu + LOAD_K * (power - 1) + SPEED_K * (speed - 1) + BEARING_WEAR_Z[m.kind] * sd * wear
                    + LUBE_BEARING_Z * sd * lube + GEAR_BEARING_Z * sd * gear * (1 + lube_gain * lube)
                    + FLUID_TEMP_K.get(m.kind, 0.0) * fluid_dt)
    return out
