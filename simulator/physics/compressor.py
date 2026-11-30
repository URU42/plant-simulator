"""압축기 정상 상태 모델 (D14a, 2026-11-28): 원심(폴리트로프 헤드 곡선)과 왕복동 2단(행정 체적·체적 효율·단간 수지).

이상기체(압축 인자 Z 고정)·단일 등가 단(원심)이다. 모든 제원·물성은 synthetic assumption 이며 현장 자료가 아니다.
마스터 정상 운전점(압력·온도·유량·회전수)을 재현하도록 scripts/calibrate_compressors.py 가 역산한다.

원심 압축기
- 흡입 제한(필터·스트레이너): Δp_in = C_in · ṁ² / ρ_s (ρ_s = 흡입 경계 밀도). 흡입압 P1 = P_s − Δp_in.
- 헤드 곡선(흡입 실유량 Q1 = ṁ/ρ1): Hp = (N/N0)²·H0 − a·Q1², a = (H0 − Hr)/Qr².
- 폴리트로프 효율: η = ηr · (1 − b·(Q1/(N/N0·Qr) − 1)²), 하한 0.2.
- σ = (n−1)/n = (k−1)/(k·η). 압력비 r = (1 + Hp·σ·M/(Z·R·T1))^(1/σ), 토출 온도 T2 = T1·r^σ.
- 토출 배관: Δp_d = C_d · ṁ² / ρ2, 토출 경계압에서 운전점을 정한다(이분법, 잔차가 ṁ 에 단조 감소).
- 축 동력 W = ṁ·Hp/η. 서지 여유 = Q1/(N/N0·Q_surge) − 1 (정보 출력, 서지 맥동은 계산하지 않는다).
- 오염(impeller_wear): H0·Hr 를 (1 − w·h_max), ηr 를 (1 − w·e_max) 로 줄인다.

왕복동 압축기 (2단, 중간 냉각기 출구 온도 고정)
- 단 체적 효율 ηv = 1 − c·(r^(1/k) − 1). 단 질량 유량 = ρ_in · S · (N/N0) · ηv.
- 1단 밸브 누설(valve_leak): 1단 토출 가스의 비율 β 가 흡입으로 되돌아가 섞인다.
  흡입 혼합 온도 T1m = T1(1 − β)/(1 − β·r1^σ1), 순 유량 = (1 − β)·1단 유량.
- 단간 압력 Pi 는 1단 순 유량 = 2단 유량에서 정한다(이분법). 토출압 P2 = 토출 경계 + C_d·ṁ²/ρ2(고정점 반복).
- 단 토출 온도 = 입구 온도 · r^σ. 계측 흡입 온도는 T1m, 계측 토출 온도는 2단 토출 온도로 본다(가정).
- 축 동력 = Σ ṁ_단 · cp · ΔT_단 (cp = k/(k−1)·R/M).
액체 유입 충격·밸브 동특성·실린더 PV 선도·서지 맥동은 계산하지 않는다.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from math import isfinite, log
from typing import Annotated, Literal

from pydantic import Field, model_validator

from common.config_models import StrictModel
from simulator.physics.pump import Nonnegative, Positive

R_J_KMOL_K = 8314.462618
NORMAL_T_K = 273.15
NORMAL_P_PA = 101325.0
Fraction = Annotated[float, Field(gt=0, lt=1)]


class Gas(StrictModel):
    molar_mass_kg_kmol: Positive
    heat_capacity_ratio: float = Field(gt=1, lt=1.7)
    compressibility: Positive = 1.0

    def density(self, p_abs: float, t_k: float) -> float:
        return p_abs * self.molar_mass_kg_kmol / (self.compressibility * R_J_KMOL_K * t_k)

    @property
    def normal_density(self) -> float:
        """Nm3/h 환산용 표준 상태(0 °C, 1 atm) 밀도. 이상기체로 본다."""
        return NORMAL_P_PA * self.molar_mass_kg_kmol / (R_J_KMOL_K * NORMAL_T_K)

    @property
    def cp_j_kg_k(self) -> float:
        k = self.heat_capacity_ratio
        return k / (k - 1) * R_J_KMOL_K / self.molar_mass_kg_kmol


class CentrifugalCurve(StrictModel):
    reference_speed_rpm: Positive
    shutoff_head_j_kg: Positive
    rated_head_j_kg: Positive
    rated_flow_m3_s: Positive           # 흡입 실유량
    rated_efficiency: float = Field(gt=0, le=1)
    efficiency_curvature: Nonnegative = 0.5
    surge_flow_m3_s: Positive           # 기준 회전수에서 서지 한계 흡입 실유량

    @model_validator(mode="after")
    def _curve(self) -> "CentrifugalCurve":
        if self.rated_head_j_kg >= self.shutoff_head_j_kg:
            raise ValueError("정격 헤드는 체절 헤드보다 작아야 합니다.")
        return self


class Stage(StrictModel):
    swept_m3_s: Positive                # 기준 회전수에서 행정 체적 유량
    clearance: float = Field(gt=0, lt=0.5)
    sigma: float = Field(gt=0, lt=1)    # 온도 상승 지수 (n−1)/n


@dataclass(frozen=True)
class CompressorResult:
    mass_flow_kg_s: float
    source_abs_pa: float
    suction_abs_pa: float
    discharge_abs_pa: float
    boundary_abs_pa: float
    suction_temp_k: float
    discharge_temp_k: float
    interstage_abs_pa: float | None
    head_j_kg: float
    efficiency: float
    shaft_w: float
    surge_margin: float | None
    pressure_residual_pa: float
    wear: float = 0.0               # 오염 크기(진동·베어링 모델 입력, D14b)
    speed_ratio: float = 1.0
    lube: float = 0.0               # 축 사슬 기어박스 윤활 열화(0~1, 트윈-3). 기체 계산에는 쓰지 않는다
    gear: float = 0.0               # 축 사슬 기어박스 치면 마모(0~1, 트윈-3)


class CompressorCase(StrictModel):
    plant_id: str
    unit_id: str
    equip_id: str
    kind: Literal["centrifugal", "reciprocating"]
    provenance: Literal["synthetic assumption"]
    driver: str | None = None           # 축 구동기(driven_by). 회전수는 구동기 원인 값을 따른다
    atmospheric_pa: Positive
    gas: Gas
    source_abs_pa: Positive             # 흡입 제한 앞 경계압
    suction_temp_k: Positive
    outlet_abs_pa: Positive             # 토출 배관 끝 경계압
    discharge_coeff: Nonnegative        # Δp_d = C_d·ṁ²/ρ2
    speed_rpm: Positive
    curve: CentrifugalCurve | None = None
    stages: list[Stage] = []
    intercooler_temp_k: Positive | None = None
    max_inlet_coeff: Positive           # 흡입 제한 1(검증 최대)의 C_in
    max_fouling_head_loss: float = Field(default=0.0, ge=0, lt=1)
    max_fouling_efficiency_loss: float = Field(default=0.0, ge=0, lt=1)
    max_leak_fraction: float = Field(default=0.0, ge=0, lt=0.5)
    max_temperature_rise_k: Positive

    @model_validator(mode="after")
    def _kind(self) -> "CompressorCase":
        if self.kind == "centrifugal" and (self.curve is None or self.stages):
            raise ValueError("원심 압축기는 curve 만 둔다.")
        if self.kind == "reciprocating" and (self.curve is not None or len(self.stages) != 2 or self.intercooler_temp_k is None):
            raise ValueError("왕복동 압축기는 2단(stages)과 중간 냉각기 출구 온도가 필요하다.")
        return self

    # --- 공통 -------------------------------------------------------------------------------
    def solve(self, clog: float = 0.0, wear: float = 0.0, temp_rise: float = 0.0, leak: float = 0.0,
              speed_ratio: float = 1.0, source_abs_pa: float | None = None) -> CompressorResult:
        for v in (clog, wear, temp_rise, leak, speed_ratio):
            if not isfinite(v) or v < 0:
                raise ValueError("압축기 입력은 유한한 음이 아닌 값이어야 합니다.")
        if speed_ratio <= 0:
            raise ValueError("회전수 비는 양수여야 합니다.")
        ps = self.source_abs_pa if source_abs_pa is None else source_abs_pa
        t1 = self.suction_temp_k + temp_rise * self.max_temperature_rise_k
        c_in = clog * self.max_inlet_coeff
        if self.kind == "centrifugal":
            r = self._centrifugal(ps, t1, c_in, wear, speed_ratio)
        else:
            r = self._reciprocating(ps, t1, c_in, leak * self.max_leak_fraction, speed_ratio)
        return replace(r, wear=wear if self.kind == "centrifugal" else 0.0, speed_ratio=speed_ratio)

    def _suction(self, m: float, ps: float, t1: float, c_in: float) -> float:
        return ps - c_in * m * m / self.gas.density(ps, t1)

    # --- 원심 -------------------------------------------------------------------------------
    def _centrifugal_at(self, m: float, ps: float, t1: float, c_in: float, wear: float, n: float):
        g, c = self.gas, self.curve
        p1 = self._suction(m, ps, t1, c_in)
        if p1 <= 0:
            return None
        q1 = m / g.density(p1, t1)
        h0 = c.shutoff_head_j_kg * (1 - wear * self.max_fouling_head_loss)
        hr = c.rated_head_j_kg * (1 - wear * self.max_fouling_head_loss)
        a = (h0 - hr) / c.rated_flow_m3_s ** 2
        head = max(0.0, n * n * h0 - a * q1 * q1)
        eta = c.rated_efficiency * (1 - wear * self.max_fouling_efficiency_loss)
        eta = max(0.2, eta * (1 - c.efficiency_curvature * (q1 / (n * c.rated_flow_m3_s) - 1) ** 2))
        k = g.heat_capacity_ratio
        sigma = (k - 1) / (k * eta)
        zrt = g.compressibility * R_J_KMOL_K * t1 / g.molar_mass_kg_kmol
        ratio = (1 + head * sigma / zrt) ** (1 / sigma)
        p2, t2 = p1 * ratio, t1 * ratio ** sigma
        loss = self.discharge_coeff * m * m / g.density(p2, t2)
        return p1, q1, head, eta, p2, t2, p2 - loss - self.outlet_abs_pa

    def _centrifugal(self, ps: float, t1: float, c_in: float, wear: float, n: float) -> CompressorResult:
        c = self.curve
        h0 = c.shutoff_head_j_kg * (1 - wear * self.max_fouling_head_loss)
        a = (h0 - c.rated_head_j_kg * (1 - wear * self.max_fouling_head_loss)) / c.rated_flow_m3_s ** 2
        hi = self.gas.density(ps, t1) * n * (h0 / a) ** 0.5          # 이 유량이면 흡입 실유량이 체절 헤드 0 을 넘는다
        r = lambda m: (lambda s: -1e30 if s is None else s[-1])(self._centrifugal_at(m, ps, t1, c_in, wear, n))  # noqa: E731
        # 저유량에서는 효율이 떨어져 같은 헤드의 압력비가 작아지므로 잔차가 0 근처에서 최대가 아닐 수 있다.
        # 잔차가 가장 큰 유량에서 시작해 오른쪽(유량이 늘면 압력비가 주는 안정 가지)에서 푼다.
        lo = max((hi * i / 64 for i in range(64)), key=r)
        if r(lo) <= 0:
            raise ValueError("최대 압력비로 토출 경계압을 넘지 못해 순방향 유량이 없습니다.")
        for _ in range(200):
            mid = (lo + hi) / 2
            if mid in (lo, hi):
                break
            lo, hi = (mid, hi) if r(mid) > 0 else (lo, mid)
        m = (lo + hi) / 2
        p1, q1, head, eta, p2, t2, res = self._centrifugal_at(m, ps, t1, c_in, wear, n)
        return CompressorResult(m, ps, p1, p2, self.outlet_abs_pa, t1, t2, None, head, eta, m * head / eta,
                                q1 / (n * c.surge_flow_m3_s) - 1, res)

    # --- 왕복동 -------------------------------------------------------------------------------
    def _stage_flow(self, s: Stage, p_in: float, t_in: float, ratio: float, n: float) -> float:
        eff = 1 - s.clearance * (ratio ** (1 / self.gas.heat_capacity_ratio) - 1)
        return self.gas.density(p_in, t_in) * s.swept_m3_s * n * max(0.0, eff)

    def _recip_at(self, p1: float, t1: float, p2: float, beta: float, n: float):
        s1, s2 = self.stages
        tic = self.intercooler_temp_k

        def first(pi):
            r1 = pi / p1
            t1m = t1 * (1 - beta) / (1 - beta * r1 ** s1.sigma)
            return (1 - beta) * self._stage_flow(s1, p1, t1m, r1, n), t1m, r1

        lo, hi = p1 * (1 + 1e-9), p2 * (1 - 1e-9)
        f = lambda pi: first(pi)[0] - self._stage_flow(s2, pi, tic, p2 / pi, n)  # noqa: E731
        if f(lo) <= 0 or f(hi) >= 0:
            raise ValueError("왕복동 단간 압력 해가 흡입압과 토출압 사이에 없습니다.")
        for _ in range(200):
            mid = (lo + hi) / 2
            if mid in (lo, hi):
                break
            lo, hi = (mid, hi) if f(mid) > 0 else (lo, mid)
        pi = (lo + hi) / 2
        m, t1m, r1 = first(pi)
        return m, pi, t1m, t1m * r1 ** s1.sigma, tic * (p2 / pi) ** s2.sigma

    def _reciprocating(self, ps: float, t1: float, c_in: float, beta: float, n: float) -> CompressorResult:
        g = self.gas
        p2 = self.outlet_abs_pa
        m = self._stage_flow(self.stages[0], ps, t1, 2.0, n)        # 고정점 시작값
        for _ in range(60):
            p1 = self._suction(m, ps, t1, c_in)
            if p1 <= 0:
                raise ValueError("흡입 절대압이 양수여야 합니다.")
            m_new, pi, t1m, t1d, t2 = self._recip_at(p1, t1, p2, beta, n)
            p2_new = self.outlet_abs_pa + self.discharge_coeff * m_new ** 2 / g.density(p2, t2)
            done = abs(m_new - m) <= 1e-12 * max(m, 1e-9) and abs(p2_new - p2) <= 1e-9 * p2
            m, p2 = m_new, p2_new
            if done:
                break
        p1 = self._suction(m, ps, t1, c_in)
        m, pi, t1m, t1d, t2 = self._recip_at(p1, t1, p2, beta, n)
        gross = m / (1 - beta)
        shaft = g.cp_j_kg_k * (gross * (t1d - t1m) + m * (t2 - self.intercooler_temp_k))
        res = p2 - self.discharge_coeff * m * m / g.density(p2, t2) - self.outlet_abs_pa
        return CompressorResult(m, ps, p1, p2, self.outlet_abs_pa, t1m, t2, pi, 0.0, 1.0, shaft, None, res)


def sigma_from(t_in: float, t_out: float, ratio: float) -> float:
    """두 온도와 압력비에서 온도 상승 지수 (n−1)/n."""
    return log(t_out / t_in) / log(ratio)
