"""3D 배치(프런트 plant-layouts.js)와 시뮬레이터 배관 설정을 맞춘다 (2026-11-30, synthetic assumption).

- 검사(기본): 3D 배관 연결(a→b)과 시뮬레이터 회로의 흡입·토출 연결을 비교해 한쪽에만 있는 연결과 길이 차이를 보고한다.
  3D 와 짝이 있는 배관이 3D 길이와 다르면 종료 코드 1 이다(자동 검사).
- 반영(--write): 짝이 있는 배관의 length_m 을 3D 경로 길이로 바꾸고, 같은 줄의 minor_loss_k 를
  K_new = K_old + f·(L_old − L_new)/D 로 바꿔 배관 저항(fL/D + K)을 그대로 둔다. 그래서 정상 해와 모든 계산 결과가 같다.
  K_new 가 0 보다 작아지면(3D 가 더 길어 저항을 유지할 수 없으면) 그 배관은 바꾸지 않고 보고한다.
  높이 차이(3D 노즐 높이)는 보고만 한다. 정압 차이는 경계압 보정에 흡수돼 정적 계산 결과에 영향이 없다.
- 파일은 줄 단위로 고친다(주석·앵커 보존). 공유 앵커(&id)로 여러 설비가 같이 쓰는 배관은 바꾸지 않고 보고한다.

실행: `uv run --locked python -m scripts.pipes_3d --layouts <plant-layouts.js> [--write]`
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config"
PLANTS = {"cdu": "CDU", "hou": "HOU", "rfcc": "RFCC", "rhds": "RHDS", "vrds": "VRDS"}
TOL = 0.05   # 길이 일치 허용(m)


def layouts(path: Path) -> dict:
    for line in path.read_text().splitlines():
        m = re.match(r"export const PLANT_LAYOUTS = (.*?);?$", line)
        if m:
            return json.loads(m[1])
    raise SystemExit("plant-layouts.js 에서 PLANT_LAYOUTS 를 찾지 못했습니다.")


def pipes3d(layout: dict) -> dict[tuple[str, str], list[dict]]:
    out: dict[tuple[str, str], list[dict]] = {}
    for p in layout["pipes"]:
        pts = p["points"]
        length = sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))
        out.setdefault((p["a"], p["b"]), []).append({"length": length, "dz": pts[-1][1] - pts[0][1], "index": p["index"]})
    return out


def circuit_files(key: str) -> list[Path]:
    files = []
    for bundle in (f"physics_{key}_twin.yaml", f"physics_{key}_calc.yaml"):
        p = CONFIG / bundle
        if p.exists():
            files += [CONFIG / c for c in (yaml.safe_load(p.read_text()) or {}).get("circuits", [])]
    return files


PIPE_LINE = re.compile(r"^(?P<indent>\s*)(?P<key>suction_pipe|discharge_pipe|line)\s*:\s*(?P<rest>.*)$")


def sim_pipes(path: Path) -> list[dict]:
    """파일 안의 설비별 흡입·토출 배관. 블록형(다음 줄들)·흐름형({...}) 모두 줄 번호와 함께 돌려준다."""
    data = yaml.safe_load(path.read_text())
    lines = path.read_text().splitlines()
    out = []
    # 단일 회로: 최상위 suction_pipe·discharge_pipe
    if "suction_pipe" in data or "discharge_pipe" in data:
        equip = data["equip_id"]
        for key, a, b in (("suction_pipe", data.get("suction_node"), equip), ("discharge_pipe", equip, data.get("discharge_node"))):
            if key in data:
                out.append({"file": path, "equip": equip, "side": key, "a": a, "b": b, "spec": data[key],
                            "line": find_block(lines, key, 0)})
    # 결합 회로: station.units[].line(설비 흡입 쪽 배관), network.downstream...discharge_pipe
    for i, u in enumerate((data.get("station") or {}).get("units") or []):
        if "line" in u:
            out.append({"file": path, "equip": u["unit_id"], "side": "line", "a": None, "b": u["unit_id"], "spec": u["line"],
                        "line": find_unit_key(lines, u["unit_id"], "line")})
    booster = next((b.get("booster") for b in (data.get("network") or {}).get("branches") or [] if b.get("booster")), None)
    if booster and "discharge_pipe" in booster and data.get("downstream_path"):
        equip = data["downstream_path"][-1]       # 후속(부스터) 펌프 = 하류 경로 끝 설비
        at = find_block(lines, "booster", 0)
        out.append({"file": path, "equip": equip, "side": "discharge_pipe", "a": equip, "b": None,
                    "spec": booster["discharge_pipe"], "line": None if at is None else find_block(lines, "discharge_pipe", at)})
    return out


def find_block(lines: list[str], key: str, start: int) -> int | None:
    for i in range(start, len(lines)):
        if re.match(rf"^\s*{key}\s*:", lines[i]):
            return i
    return None


def find_unit_key(lines: list[str], unit: str, key: str) -> int | None:
    for i, line in enumerate(lines):
        if re.search(rf"(unit_id|equip_id)\s*:\s*{re.escape(unit)}\b", line):
            # 같은 줄(흐름형) 또는 그 뒤 첫 key
            if re.search(rf"\b{key}\s*:", line):
                return i
            return find_block(lines, key, i + 1)
    return None


def match3d(p: dict, edges: dict) -> tuple[str, str, dict] | None:
    """시뮬레이터 배관 ↔ 3D 배관. 한쪽 노드가 가상·미정이면 설비 쪽 끝만으로 찾는다. 여러 개면 가장 짧은 것."""
    cands = []
    for (a, b), items in edges.items():
        if p["side"] == "discharge_pipe" and a == p["equip"] and (p["b"] in (None, b) or str(p["b"]).startswith("virtual:")):
            cands += [(a, b, x) for x in items]
        if p["side"] in ("suction_pipe", "line") and b == p["equip"] and (p["a"] in (None, a) or str(p["a"]).startswith("virtual:")):
            cands += [(a, b, x) for x in items]
    return min(cands, key=lambda c: c[2]["length"]) if cands else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--layouts", required=True, type=Path)
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args()
    lay = layouts(args.layouts)
    mismatched, rows, edits = 0, [], {}
    for key, name in PLANTS.items():
        edges = pipes3d(lay[name])
        used = set()
        for path in circuit_files(key):
            for p in sim_pipes(path):
                m = match3d(p, edges)
                spec = p["spec"]
                if m is None:
                    rows.append((name, p["equip"], p["side"], spec["length_m"], None, None, "3D 짝 없음", path.name))
                    continue
                a, b, x = m
                used.add((a, b))
                L, D, f = float(spec["length_m"]), float(spec["diameter_m"]), float(spec["darcy_factor"])
                k_old = float(spec.get("minor_loss_k", 0.0))
                x["length"] = round(x["length"], 3)            # 파일에 쓰는 자릿수로 먼저 맞춘다(저항을 정확히 유지)
                k_new = k_old + f * (L - x["length"]) / D
                note = f"{a}→{b}"
                if abs(L - x["length"]) > TOL:
                    mismatched += 1
                    if k_new < 0:
                        note += " | 3D 가 길어 저항 유지 불가(그대로 둠)"
                    elif p["line"] is None:
                        note += " | 파일 위치를 찾지 못함(그대로 둠)"
                    elif re.search(r"[*&]\w", path.read_text().splitlines()[p["line"]]) or yaml_anchor_shared(path, p):
                        note += " | 공유 앵커(그대로 둠)"
                    else:
                        edits.setdefault(path, []).append((p["line"], L, x["length"], k_old, k_new, "minor_loss_k" in spec))
                rows.append((name, p["equip"], p["side"], L, round(x["length"], 2), round(x["dz"], 2), note, path.name))
        for (a, b), items in edges.items():
            if (a, b) not in used and items and any(n in (a, b) for n in pump_ids(lay[name])):
                rows.append((name, f"{a}→{b}", "3D 전용", None, round(items[0]["length"], 2), round(items[0]["dz"], 2),
                             "시뮬레이터 회로에 없는 3D 펌프 배관", "-"))
    for r in rows:
        print(" | ".join("" if v is None else str(v) for v in r))
    print(f"\n길이가 다른 짝 {mismatched}개, 바꿀 수 있는 배관 {sum(len(v) for v in edits.values())}개")
    if args.write:
        for path, items in edits.items():
            apply(path, items)
        print("반영했습니다. 정상 해가 같은지 확인하세요(scripts/check_static_equivalence 또는 계산 서비스 기본점 비교).")
    return 1 if mismatched and not args.write else 0


def pump_ids(layout: dict) -> set[str]:
    return {k for k, v in layout["nodes"].items() if v.get("shape") in ("PM", "FN")}


def yaml_anchor_shared(path: Path, p: dict) -> bool:
    line = path.read_text().splitlines()[p["line"]]
    return "*" in line.split(":", 1)[1] if ":" in line else False


def apply(path: Path, items: list) -> None:
    lines = path.read_text().splitlines(keepends=True)
    for line_no, L, L3, k_old, k_new, had_k in sorted(items, reverse=True):   # 뒤에서부터 고쳐 줄 번호가 밀리지 않게
        # 흐름형 { length_m: .., minor_loss_k: .. } 은 같은 줄, 블록형은 이어지는 들여쓰기 줄들
        block = [line_no] if "{" in lines[line_no] else following(lines, line_no)
        done_l = done_k = False
        for i in block:
            if re.search(r"\blength_m\s*:", lines[i]):
                lines[i] = re.sub(r"(\blength_m\s*:\s*)[-+0-9.eE]+", lambda m: m[1] + f"{L3:.3f}", lines[i], count=1)
                done_l = True
            if re.search(r"\bminor_loss_k\s*:", lines[i]):
                lines[i] = re.sub(r"(\bminor_loss_k\s*:\s*)[-+0-9.eE]+", lambda m: m[1] + repr(k_new), lines[i], count=1)
                done_k = True
        if not done_k:
            i = block[0]
            if "{" in lines[i]:
                lines[i] = re.sub(r"\}", f", minor_loss_k: {k_new!r} }}", lines[i], count=1)
            else:
                last = block[-1]
                indent = re.match(r"^(\s*)", lines[last])[1]
                lines.insert(last + 1, f"{indent}minor_loss_k: {k_new!r}\n")
            done_k = True
        if not done_l:
            raise SystemExit(f"{path.name}:{line_no + 1} length_m 을 찾지 못했습니다.")
    path.write_text("".join(lines))


def following(lines: list[str], start: int) -> list[int]:
    base = len(lines[start]) - len(lines[start].lstrip())
    out = []
    for i in range(start + 1, len(lines)):
        if not lines[i].strip():
            break
        if len(lines[i]) - len(lines[i].lstrip()) <= base:
            break
        out.append(i)
    return out


if __name__ == "__main__":
    sys.exit(main())
