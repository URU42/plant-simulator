"""압축기 물리 회로(D14a) 설정을 마스터 정상 운전점에서 역산한다. 결과: config/physics_<공장>_<설비>.yaml.

모든 물성·곡선·저항은 synthetic assumption 이다. 정상 해가 마스터 μ(흡입·토출 압력, 흡입·토출 온도, 유량, 단간 압력)를 재현한다.
- 원심: 정상점을 정격점으로 두고 체절 헤드 = 1.15 × 정격, 서지 유량 = 0.7 × 정격(가정). 온도 태그가 있으면 효율을 온도·압력비에서
  역산한다(등가 폴리트로프 효율, 합성 마스터라 물리적으로 낮을 수 있다). 없으면 0.80 으로 둔다.
- 시스템 곡선: 순환 압축기는 압력 상승의 90 % 를 루프 저항으로, 그 밖은 토출 압력의 30 % 를 배관 손실로 둔다(가정).
- 왕복동: 중간 냉각기 출구 = 흡입 온도, 틈새비 0.10, 두 단 온도 지수는 같다(2단 토출 온도에서 역산).
- 검증 최대(원인 값 1): 흡입 제한·오염은 유량 20 % 감소, 밸브 누설은 유량 15 % 감소, 흡입 온도 상승 15 K.
사용: uv run python scripts/calibrate_compressors.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from common.config_models import load_plant  # noqa: E402
from simulator.physics.compressor import CompressorCase, Gas, sigma_from  # noqa: E402

ATM = 101325.0
PA = {"bar(g)": 1e5, "kg/cm2(g)": 98066.5}
# 설비 → (공장, 기체 몰질량, 비열비, 순환 루프 여부). 합성 가정.
TARGETS = {
    "C-1401": ("rfcc", 30.0, 1.15, False),     # 습가스
    "B-1201": ("rfcc", 28.96, 1.40, False),    # 공기
    "C-2301": ("hou", 6.0, 1.38, True),        # 수소 순환 가스
    "C-3101": ("rhds", 6.0, 1.38, True),
    "C-4101": ("vrds", 6.0, 1.38, True),
    "C-2201": ("hou", 2.5, 1.40, False),       # 보충 수소 (왕복동)
    "C-3102": ("rhds", 2.5, 1.40, False),
    "C-4102": ("vrds", 2.5, 1.40, False),
}
DEFAULT_ETA, DEFAULT_T1 = 0.80, 303.15
SHUTOFF, SURGE, EFF_CURV = 1.15, 0.70, 0.5
FLOW_DROP, LEAK_DROP, TEMP_RISE = 0.80, 0.85, 15.0


def flow(cfg: dict, **kw) -> float:
    """원인 값을 넣은 질량 유량. 해가 없으면(체절 압력비 부족 등) 0 으로 본다(보정 탐색용)."""
    try:
        return CompressorCase.model_validate(cfg).solve(**kw).mass_flow_kg_s
    except ValueError:
        return 0.0


def bisect(fn, lo, hi, target, n=80):
    """fn 이 단조라고 보고 fn(x) = target 인 x."""
    flo = fn(lo) - target
    for _ in range(n):
        mid = (lo + hi) / 2
        f = fn(mid) - target
        if (f > 0) == (flo > 0):
            lo, flo = mid, f
        else:
            hi = mid
    return (lo + hi) / 2


def build(eid: str) -> tuple[str, dict]:
    key, mw, k, loop = TARGETS[eid]
    plant = load_plant(ROOT / f"config/plant_{key}.yaml")
    control = plant.control_by_key()
    e = plant.equipment_by_id()[eid]
    sig = {t.signal: t for t in e.tags}
    mu = lambda s: control[(eid, sig[s].tag_id)][0]  # noqa: E731
    pa = PA[sig["suction_pressure"].unit]
    p1, p2 = ATM + mu("suction_pressure") * pa, ATM + mu("discharge_pressure") * pa
    t1 = 273.15 + mu("suction_temp") if "suction_temp" in sig else DEFAULT_T1
    t2 = 273.15 + mu("discharge_temp") if "discharge_temp" in sig else None
    gas = Gas(molar_mass_kg_kmol=mw, heat_capacity_ratio=k)
    m0 = mu("flow") * gas.normal_density / 3600
    rho2_t = lambda t: gas.density(p2, t)  # noqa: E731
    base = {"plant_id": plant.plant.plant_id, "unit_id": e.unit_id, "equip_id": eid, "provenance": "synthetic assumption",
            "driver": e.driven_by, "atmospheric_pa": ATM, "gas": gas.model_dump(), "source_abs_pa": p1, "suction_temp_k": t1,
            "speed_rpm": mu("speed"), "max_temperature_rise_k": TEMP_RISE}
    notes = {"basis": "마스터 정상 운전점 역산, synthetic assumption"}
    if "interstage_pressure" in sig:
        pi = ATM + mu("interstage_pressure") * pa
        sigma = sigma_from(t1, t2, p2 / pi)
        dp = 0.02 * p2
        stages = []
        for p_in, t_in, ratio in ((p1, t1, pi / p1), (pi, t1, p2 / pi)):
            eff = 1 - 0.10 * (ratio ** (1 / k) - 1)
            stages.append({"swept_m3_s": m0 / (gas.density(p_in, t_in) * eff), "clearance": 0.10, "sigma": sigma})
        cfg = base | {"kind": "reciprocating", "stages": stages, "intercooler_temp_k": t1, "outlet_abs_pa": p2 - dp,
                      "discharge_coeff": dp * rho2_t(t2) / m0 ** 2, "max_inlet_coeff": 1.0, "max_leak_fraction": 0.1}
        notes |= {"sigma": sigma, "interstage_abs_pa": pi}
    else:
        if t2 is not None:
            sigma = sigma_from(t1, t2, p2 / p1)
            eta = (k - 1) / (k * sigma)
            if eta > 0.9:       # 가정한 비열비로는 효율이 1 에 가깝거나 넘는다: 효율을 기본값으로 두고 비열비를 역산한다
                eta = DEFAULT_ETA
                k = 1 / (1 - sigma * eta)
                gas = Gas(molar_mass_kg_kmol=mw, heat_capacity_ratio=k)
                base["gas"] = gas.model_dump()
                notes["heat_capacity_ratio_back_calculated"] = k
        else:
            eta = DEFAULT_ETA
            sigma = (k - 1) / (k * eta)
            t2 = t1 * (p2 / p1) ** sigma
        zrt = 8314.462618 * t1 / mw
        head = zrt / sigma * ((p2 / p1) ** sigma - 1)
        q1 = m0 / gas.density(p1, t1)
        dp = 0.9 * (p2 - p1) if loop else 0.30 * p2
        cfg = base | {"kind": "centrifugal", "outlet_abs_pa": p2 - dp, "discharge_coeff": dp * rho2_t(t2) / m0 ** 2,
                      "curve": {"reference_speed_rpm": mu("speed"), "shutoff_head_j_kg": SHUTOFF * head, "rated_head_j_kg": head,
                                "rated_flow_m3_s": q1, "rated_efficiency": eta, "efficiency_curvature": EFF_CURV,
                                "surge_flow_m3_s": SURGE * q1},
                      "max_inlet_coeff": 1.0, "max_fouling_head_loss": 0.1, "max_fouling_efficiency_loss": 0.06}
        notes |= {"polytropic_efficiency": eta, "head_j_kg": head, "system": "loop" if loop else "fixed_outlet"}
    case = CompressorCase.model_validate(cfg)
    m_normal = case.solve().mass_flow_kg_s
    # 검증 최대 크기: 원인 값 1 에서 목표 유량
    c_in = bisect(lambda c: flow(cfg | {"max_inlet_coeff": c}, clog=1),
                  1e-6, 1e9 if case.kind == "centrifugal" else 1e12, FLOW_DROP * m_normal)
    cfg["max_inlet_coeff"] = c_in
    if case.kind == "centrifugal":
        h = bisect(lambda h: flow(cfg | {"max_fouling_head_loss": h, "max_fouling_efficiency_loss": 0.6 * h}, wear=1),
                   1e-4, 0.6, FLOW_DROP * m_normal)
        cfg |= {"max_fouling_head_loss": h, "max_fouling_efficiency_loss": 0.6 * h}
    else:
        cfg["max_leak_fraction"] = bisect(lambda b: flow(cfg | {"max_leak_fraction": b}, leak=1),
                                          1e-4, 0.45, LEAK_DROP * m_normal)
    return f"physics_{key}_{eid.lower().replace('-', '')}.yaml", {"config": cfg, "notes": notes}


def main() -> None:
    for eid in TARGETS:
        name, out = build(eid)
        cfg, notes = out["config"], out["notes"]
        header = (f"# synthetic assumption: {eid} 압축기 물리 회로(D14a). scripts/calibrate_compressors.py 로 생성.\n"
                  "# 물성·곡선·저항·검증 최대 크기는 합성 설계 선택이며 현장 자료가 아니다. 정상 해는 마스터 운전점 μ 를 재현한다.\n"
                  + "".join(f"#   {k}: {v:.6g}\n" if isinstance(v, float) else f"#   {k}: {v}\n" for k, v in notes.items()))
        (ROOT / "config" / name).write_text(header + yaml.safe_dump({"compressor": cfg}, sort_keys=False, allow_unicode=True))
        print(name)


if __name__ == "__main__":
    main()
