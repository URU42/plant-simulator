# 플랜트 디지털 트윈 지원 매트릭스

> 2026-11-25 PU-D5a: 원료 펌프가 두 대(CDU·RFCC 병렬, HOU·RHDS·VRDS 직렬)로 늘었다. 이 문서의 단일 펌프 회로 수치·검증은 그 전 기록이다. 현재 회로는 `config/physics_*_integrated.yaml` 의 `station` 과 README 의 '두 번째 원료 펌프' 절을 본다.

> 2026-12-01: D14a(압축기·블로어·구동기 회로)·트윈-3(기어박스 윤활)·트윈-4(공장 수지) 반영. 각 공장의 `회로:` 줄과 표는 `collector/twin_catalog.py` 를 트윈 실행 설정(`runtime_<공장>_twin.yaml`)으로 돌린 결과로 다시 만들었다. 바뀐 행의 검증 칸은 "D14a·트윈-3 생성기 시험(PR #28)"이며 브라우저 E2E·DB 감사는 다시 하지 않았다. 바뀌지 않은 행은 예전 검증 기록을 그대로 둔다.

> 2026-12-01 BING-145: 고장 세기(하·중·강)·같은 회로 두 고장·연쇄 규칙 R1~R8 을 더했다. 아래 표의 주입 가능 여부(대기 상태 기준)는 바뀌지 않았고, 맨 끝에 연쇄 규칙 쌍 표를 붙였다.

작성 기준일 2026-11-24(오후 D0 재게이트·D1·D2 반영, 밤 D4 재검증 반영). 트윈 카탈로그(`collector/twin_catalog.py`)와 같은 날 실행 기록으로 생성. AI 편집 정리본이며 팀 승인 문서가 아니다. 물리 계수는 synthetic assumption 이다.

- **트윈 주입**: 트윈 패널·`/simulation/control` 에서 허용하는 조합(서버 강제, 그 외 422).
- **모델**: physical = 물리 회로 해가 압력·유량·전류·차압 태그를 정함, empirical = 기존 경험 신호(이 트윈에서 주입하지 않음).
- **검증**: CDU 는 D0 브라우저 E2E·비공개 DB 감사. HOU·RFCC·RHDS·VRDS 는 D1·D2-A(생성기·고장 엔진 결합 시험)·D2-B(OpenModelica, NPSH 포함)를 통과했고, 강화된 D0 기준으로 다시 실행한 D3·D4 재검증에서 다섯 플랜트 브라우저 E2E·비공개 DB 감사를 통과했다([plant-twin-d4.md](plant-twin-d4.md) "재검증" 절). CDU 지원 시나리오도 같은 D4 재검증에서 다시 통과했다. 오전 D4 기록(이전 D0 기준)은 판정에 쓰지 않는다.

## CDU (CDU)

회로: `coupled:P-8101A` P-8101A → DS → HX → HT → AT → P-8401A; `single:P-8303A` AT → P-8303A → virtual:residue-boundary; `single:F-8201` virtual:ambient-air → F-8201 → HT

| 대상 ID | 역할·회로 | 시나리오 | 트윈 주입 | 모델 | 후속(연결) 대상 | 검증 결과 | 제외 사유 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| P-8101A | source `coupled:P-8101A` | PM-SUCTION-LOSS | 예 | physical | F-8201, P-8101B, P-8303A, P-8401A | D0 E2E·감사 통과; 경보 PI-8101A; 연결 영향 0 |  |
| P-8101A | source `coupled:P-8101A` | OP-THROUGHPUT-CHANGE | 예 | physical | P-8401A | D0 E2E·감사 통과; 한계 미교차; 연결 영향 0 |  |
| P-8101A | source `coupled:P-8101A` | PM-IMPELLER-WEAR | 예 | physical | F-8201, P-8101B, P-8303A, P-8401A | D0 E2E·감사 통과; 한계 미교차; 연결 영향 1; 손상 유지→수리 |  |
| P-8101A | source `coupled:P-8101A` | PM-DISCHARGE-VALVE-RESTRICTION | 예 | physical | F-8201, P-8101B, P-8303A, P-8401A | D0 E2E·감사 통과; 한계 미교차; 연결 영향 2 |  |
| P-8101B | source `coupled:P-8101A` | PM-SUCTION-LOSS | 예 | physical | F-8201, P-8101A, P-8303A, P-8401A | D14a·트윈-3 생성기 시험(PR #28) |  |
| P-8101B | source `coupled:P-8101A` | PM-IMPELLER-WEAR | 예 | physical | F-8201, P-8101A, P-8303A, P-8401A | D14a·트윈-3 생성기 시험(PR #28) |  |
| P-8102A | 회로 밖 | PM-SUCTION-LOSS | 아니오 | empirical | — | 주입 차단(UI·서버) | 탈염 세정수 펌프: 흡입압 태그가 없고 탈염기(DS) 혼합·수위 경계를 계산하지 않아 독립 경계조건을 검증할 수 없습니다. |
| F-8201 | single `single:F-8201` | FN-IMPELLER-FOULING | 예 | physical | — | D0 E2E·감사 통과; 한계 미교차; 연결 영향 0; 손상 유지→수리 |  |
| F-8201 | single `single:F-8201` | FN-INLET-RESTRICTION | 예 | physical | — | D0 E2E·감사 통과; 경보 FI-8201A; 연결 영향 0 |  |
| P-8301A | 회로 밖 | PM-SUCTION-LOSS | 아니오 | empirical | — | 주입 차단(UI·서버) | 중간 순환환류 펌프: AT→HX→AT 순환 루프와 탑 내부 수력을 계산하지 않으며 전류 태그가 없습니다. |
| P-8302A | 회로 밖 | PM-SUCTION-LOSS | 아니오 | empirical | — | 주입 차단(UI·서버) | 탑정 환류 펌프: DR→AT 환류 루프의 드럼 수위·탑 압력 경계를 계산하지 않으며 전류 태그가 없습니다. |
| P-8303A | single `single:P-8303A` | PM-SUCTION-LOSS | 예 | physical | — | D0 E2E·감사 통과; 한계 미교차; 연결 영향 0 |  |
| P-8303A | single `single:P-8303A` | PM-SUCTION-HOT | 예 | physical | — | D0 E2E·감사 통과; 경보 PI-8303B, FI-8303A; 연결 영향 0 |  |
| P-8303A | single `single:P-8303A` | PM-IMPELLER-WEAR | 예 | physical | — | D0 E2E·감사 통과; 한계 미교차; 연결 영향 0; 손상 유지→수리 |  |
| P-8401A | downstream `coupled:P-8101A` | PM-SUCTION-LOSS | 예 | physical | F-8201, P-8101A, P-8101B, P-8303A | D0 E2E·감사 통과; 경보 FI-8401A; 연결 영향 3 |  |
| P-8401A | downstream `coupled:P-8101A` | PM-IMPELLER-WEAR | 예 | physical | F-8201 | D0 E2E·감사 통과; 한계 미교차; 연결 영향 0; 손상 유지→수리 |  |

## HOU (HOU)

회로: `coupled:P-2101` P-2101 → P-2101-S2 → MIX → HX → FURN → REACT → HX → SEP → STRIP → FRAC → P-2701; `compressor:C-2201` C-2201; `compressor:C-2301` C-2301

| 대상 ID | 역할·회로 | 시나리오 | 트윈 주입 | 모델 | 후속(연결) 대상 | 검증 결과 | 제외 사유 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| P-2101 | source `coupled:P-2101` | PM-SUCTION-LOSS | 예 | physical | P-2101-S2, P-2701 | D2-A 생성기 시험·D2-B Modelica·D4 브라우저 E2E·DB 감사 통과 |  |
| P-2101 | source `coupled:P-2101` | OP-THROUGHPUT-CHANGE | 예 | physical | P-2101-S2, P-2701 | D2-A 생성기 시험·D2-B Modelica·D4 브라우저 E2E·DB 감사 통과 |  |
| P-2101 | source `coupled:P-2101` | PM-IMPELLER-WEAR | 예 | physical | P-2101-S2, P-2701 | D2-A 생성기 시험·D2-B Modelica·D4 브라우저 E2E·DB 감사 통과 |  |
| P-2101-S2 | source `coupled:P-2101` | PM-SUCTION-LOSS | 예 | physical | P-2101, P-2701 | D14a·트윈-3 생성기 시험(PR #28) |  |
| P-2101-S2 | source `coupled:P-2101` | PM-IMPELLER-WEAR | 예 | physical | P-2101, P-2701 | D14a·트윈-3 생성기 시험(PR #28) |  |
| M-2201 | driver `compressor:C-2201` | OP-LOAD-CHANGE | 예 | physical | — | D14a·트윈-3 생성기 시험(PR #28) |  |
| C-2201 | compressor `compressor:C-2201` | RC-VALVE-LEAK | 예 | physical | M-2201 | D14a·트윈-3 생성기 시험(PR #28) |  |
| C-2201 | compressor `compressor:C-2201` | RC-LIQUID-INGRESS | 아니오 | empirical | — | 주입 차단(UI·서버) | 물리 파라미터가 없는 경험 신호 모드라 이 트윈에서 주입하지 않습니다. |
| M-2301 | driver `compressor:C-2301` | OP-LOAD-CHANGE | 예 | physical | — | D14a·트윈-3 생성기 시험(PR #28) |  |
| GB-2301 | driver `compressor:C-2301` | GB-LUBE-WEAR | 예 | physical | — | D14a·트윈-3 생성기 시험(PR #28) |  |
| C-2301 | compressor `compressor:C-2301` | CC-SURGE | 예 | empirical | — | D14a·트윈-3 생성기 시험(PR #28) |  |
| C-2301 | compressor `compressor:C-2301` | CC-FOULING | 예 | physical | GB-2301, M-2301 | D14a·트윈-3 생성기 시험(PR #28) |  |
| C-2301 | compressor `compressor:C-2301` | CC-SUCTION-RESTRICTION | 예 | physical | GB-2301, M-2301 | D14a·트윈-3 생성기 시험(PR #28) |  |
| FN-2401 | 회로 밖 | FN-IMPELLER-FOULING | 아니오 | empirical | — | 주입 차단(UI·서버) | 팬 물리 후보(유량·차압·전류·회전수 태그 있음): CDU F-8201 과 같은 팬 회로 형식으로 만들 수 있으나 이 플랜트의 연소 공기 경로 경계와 Python·Modelica 검증을 수행하지 않았습니다. 미검증이므로 주입하지 않습니다. |
| P-2501 | 회로 밖 | PM-SUCTION-LOSS | 아니오 | empirical | — | 주입 차단(UI·서버) | 압축기 윤활유 펌프: 흡입압 태그가 없고 윤활유 저장조·베어링 분배 회로 경계를 계산하지 않습니다. |
| P-2601 | 회로 밖 | PM-SUCTION-LOSS | 아니오 | empirical | — | 주입 차단(UI·서버) | 분별탑 환류 펌프: FRAC→P-2601→FRAC 환류 루프와 탑 내부 수력을 계산하지 않습니다. |
| P-2701 | downstream `coupled:P-2101` | PM-SUCTION-LOSS | 예 | physical | — | D2-A 생성기 시험·D2-B Modelica·D4 브라우저 E2E·DB 감사 통과 |  |
| P-2701 | downstream `coupled:P-2101` | PM-IMPELLER-WEAR | 예 | physical | — | D2-A 생성기 시험·D2-B Modelica·D4 브라우저 E2E·DB 감사 통과 |  |

## RFCC (RFCC)

회로: `coupled:P-1101A` P-1101A → RX → FR → P-1303A; `compressor:C-1401` C-1401; `compressor:B-1201` B-1201

| 대상 ID | 역할·회로 | 시나리오 | 트윈 주입 | 모델 | 후속(연결) 대상 | 검증 결과 | 제외 사유 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| P-1101A | source `coupled:P-1101A` | PM-SUCTION-LOSS | 예 | physical | P-1101B, P-1303A | D2-A 생성기 시험·D2-B Modelica·D4 브라우저 E2E·DB 감사 통과 |  |
| P-1101A | source `coupled:P-1101A` | OP-THROUGHPUT-CHANGE | 예 | physical | P-1101B, P-1303A | D2-A 생성기 시험·D2-B Modelica·D4 브라우저 E2E·DB 감사 통과 |  |
| P-1101A | source `coupled:P-1101A` | PM-IMPELLER-WEAR | 예 | physical | P-1101B, P-1303A | D2-A 생성기 시험·D2-B Modelica·D4 브라우저 E2E·DB 감사 통과 |  |
| P-1101B | source `coupled:P-1101A` | PM-SUCTION-LOSS | 예 | physical | P-1101A, P-1303A | D14a·트윈-3 생성기 시험(PR #28) |  |
| P-1101B | source `coupled:P-1101A` | PM-IMPELLER-WEAR | 예 | physical | P-1101A, P-1303A | D14a·트윈-3 생성기 시험(PR #28) |  |
| B-1201 | compressor `compressor:B-1201` | CC-SURGE | 예 | empirical | — | D14a·트윈-3 생성기 시험(PR #28) |  |
| B-1201 | compressor `compressor:B-1201` | CC-FOULING | 예 | physical | E-1202 | D14a·트윈-3 생성기 시험(PR #28) |  |
| B-1201 | compressor `compressor:B-1201` | CC-SUCTION-RESTRICTION | 예 | physical | E-1202 | D14a·트윈-3 생성기 시험(PR #28) |  |
| E-1202 | driver `compressor:B-1201` | EX-CATALYST-EROSION | 예 | physical | B-1201 | D14a·트윈-3 생성기 시험(PR #28) |  |
| P-1301A | 회로 밖 | PM-SUCTION-LOSS | 아니오 | empirical | — | 주입 차단(UI·서버) | 슬러리 펌프어라운드: FR 순환 루프이고 유량(379 m3/h)이 원료보다 커 단일 헤더 수지로 표현할 수 없습니다. |
| P-1302A | 회로 밖 | PM-SUCTION-LOSS | 아니오 | empirical | — | 주입 차단(UI·서버) | LCO 펌프어라운드: FR 순환 루프이고 유량(240 m3/h)이 원료보다 커 단일 헤더 수지로 표현할 수 없습니다. |
| P-1303A | downstream `coupled:P-1101A` | PM-SUCTION-LOSS | 예 | physical | — | D2-A 생성기 시험·D2-B Modelica·D4 브라우저 E2E·DB 감사 통과 |  |
| P-1303A | downstream `coupled:P-1101A` | PM-IMPELLER-WEAR | 예 | physical | — | D2-A 생성기 시험·D2-B Modelica·D4 브라우저 E2E·DB 감사 통과 |  |
| C-1401 | compressor `compressor:C-1401` | CC-SURGE | 예 | empirical | — | D14a·트윈-3 생성기 시험(PR #28) |  |
| C-1401 | compressor `compressor:C-1401` | CC-SURGE-HIGH-RATIO | 예 | empirical | — | D14a·트윈-3 생성기 시험(PR #28) |  |
| C-1401 | compressor `compressor:C-1401` | OP-LOW-FLOW | 예 | empirical | — | D14a·트윈-3 생성기 시험(PR #28) |  |
| C-1401 | compressor `compressor:C-1401` | CC-FOULING | 예 | physical | T-1401 | D14a·트윈-3 생성기 시험(PR #28) |  |
| C-1401 | compressor `compressor:C-1401` | CC-SUCTION-RESTRICTION | 예 | physical | T-1401 | D14a·트윈-3 생성기 시험(PR #28) |  |
| T-1401 | driver `compressor:C-1401` | ST-WATER-INDUCTION | 아니오 | empirical | — | 주입 차단(UI·서버) | 물리 파라미터가 없는 경험 신호 모드라 이 트윈에서 주입하지 않습니다. |
| T-1401 | driver `compressor:C-1401` | OP-LOAD-CHANGE | 예 | physical | C-1401 | D14a·트윈-3 생성기 시험(PR #28) |  |
| P-1402A | 회로 밖 | PM-SUCTION-LOSS | 아니오 | empirical | — | 주입 차단(UI·서버) | 흡수유 펌프: GR→P-1402A→GR 루프와 가스 회수부 수력을 계산하지 않습니다. |
| P-1403A | 회로 밖 | PM-SUCTION-LOSS | 아니오 | empirical | — | 주입 차단(UI·서버) | 가스 회수 환류 펌프: GR→P-1403A→GR 루프와 가스 회수부 수력을 계산하지 않습니다. |
| P-1501A | 회로 밖 | PM-SUCTION-LOSS | 아니오 | empirical | — | 주입 차단(UI·서버) | LPG 이송 펌프: 원료 회로와 습가스 압축기(기상)로만 이어져 연결 회로로 풀 수 없고, 독립 회로 경계·검증을 수행하지 않았습니다. |
| P-1502A | 회로 밖 | PM-SUCTION-LOSS | 아니오 | empirical | — | 주입 차단(UI·서버) | 가솔린 이송 펌프: 원료 회로와 습가스 압축기(기상)로만 이어져 연결 회로로 풀 수 없고, 독립 회로 경계·검증을 수행하지 않았습니다. |

## RHDS (RHDS)

회로: `coupled:P-3101` P-3101 → P-3101-S2 → MX → HX → HT → RX → HX → SP → FR → P-3102; `compressor:C-3102` C-3102; `compressor:C-3101` C-3101

| 대상 ID | 역할·회로 | 시나리오 | 트윈 주입 | 모델 | 후속(연결) 대상 | 검증 결과 | 제외 사유 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| P-3101 | source `coupled:P-3101` | PM-SUCTION-LOSS | 예 | physical | P-3101-S2, P-3102 | D2-A 생성기 시험·D2-B Modelica·D4 브라우저 E2E·DB 감사 통과 |  |
| P-3101 | source `coupled:P-3101` | OP-THROUGHPUT-CHANGE | 예 | physical | P-3101-S2, P-3102 | D2-A 생성기 시험·D2-B Modelica·D4 브라우저 E2E·DB 감사 통과 |  |
| P-3101 | source `coupled:P-3101` | PM-IMPELLER-WEAR | 예 | physical | P-3101-S2, P-3102 | D2-A 생성기 시험·D2-B Modelica·D4 브라우저 E2E·DB 감사 통과 |  |
| P-3101-S2 | source `coupled:P-3101` | PM-SUCTION-LOSS | 예 | physical | P-3101, P-3102 | D14a·트윈-3 생성기 시험(PR #28) |  |
| P-3101-S2 | source `coupled:P-3101` | PM-IMPELLER-WEAR | 예 | physical | P-3101, P-3102 | D14a·트윈-3 생성기 시험(PR #28) |  |
| M-3102 | driver `compressor:C-3102` | OP-LOAD-CHANGE | 예 | physical | — | D14a·트윈-3 생성기 시험(PR #28) |  |
| C-3102 | compressor `compressor:C-3102` | RC-VALVE-LEAK | 예 | physical | M-3102 | D14a·트윈-3 생성기 시험(PR #28) |  |
| C-3102 | compressor `compressor:C-3102` | RC-LIQUID-INGRESS | 아니오 | empirical | — | 주입 차단(UI·서버) | 물리 파라미터가 없는 경험 신호 모드라 이 트윈에서 주입하지 않습니다. |
| M-3101 | driver `compressor:C-3101` | OP-LOAD-CHANGE | 예 | physical | — | D14a·트윈-3 생성기 시험(PR #28) |  |
| GB-3101 | driver `compressor:C-3101` | GB-LUBE-WEAR | 예 | physical | — | D14a·트윈-3 생성기 시험(PR #28) |  |
| C-3101 | compressor `compressor:C-3101` | CC-SURGE | 예 | empirical | — | D14a·트윈-3 생성기 시험(PR #28) |  |
| C-3101 | compressor `compressor:C-3101` | CC-FOULING | 예 | physical | GB-3101, M-3101 | D14a·트윈-3 생성기 시험(PR #28) |  |
| C-3101 | compressor `compressor:C-3101` | CC-SUCTION-RESTRICTION | 예 | physical | GB-3101, M-3101 | D14a·트윈-3 생성기 시험(PR #28) |  |
| F-3101 | 회로 밖 | FN-IMPELLER-FOULING | 아니오 | empirical | — | 주입 차단(UI·서버) | 팬 물리 후보(유량·차압·전류·회전수 태그 있음): CDU F-8201 과 같은 팬 회로 형식으로 만들 수 있으나 이 플랜트의 연소 공기 경로 경계와 Python·Modelica 검증을 수행하지 않았습니다. 미검증이므로 주입하지 않습니다. |
| F-3101 | 회로 밖 | FN-FOULING-SPEED-UP | 아니오 | empirical | — | 주입 차단(UI·서버) | 팬 물리 후보(유량·차압·전류·회전수 태그 있음): CDU F-8201 과 같은 팬 회로 형식으로 만들 수 있으나 이 플랜트의 연소 공기 경로 경계와 Python·Modelica 검증을 수행하지 않았습니다. 미검증이므로 주입하지 않습니다. |
| P-3102 | downstream `coupled:P-3101` | PM-SUCTION-LOSS | 예 | physical | P-3101, P-3101-S2 | D2-A 생성기 시험·D2-B Modelica·D4 브라우저 E2E·DB 감사 통과 |  |
| P-3102 | downstream `coupled:P-3101` | PM-SUCTION-HOT | 아니오 | empirical | — | 주입 차단(UI·서버) | 흡입 유체 온도 상승의 증기압·NPSH 영향을 이 결합 회로가 계산하지 않아(캐비테이션 모델 없음) 일부만 물리로 표현됩니다. 트윈에서 주입하지 않습니다. |
| P-3102 | downstream `coupled:P-3101` | PM-IMPELLER-WEAR | 예 | physical | — | D2-A 생성기 시험·D2-B Modelica·D4 브라우저 E2E·DB 감사 통과 |  |
| P-3103 | 회로 밖 | PM-SUCTION-LOSS | 아니오 | empirical | — | 주입 차단(UI·서버) | 분별탑 환류 펌프: FR→P-3103→FR 루프와 탑 내부 수력을 계산하지 않으며 전류 태그가 없습니다. |

## VRDS (VRDS)

회로: `coupled:P-4101` P-4101 → P-4101-S2 → MX → HX → HT → RX → HX → SP → FR → P-4102; `compressor:C-4102` C-4102; `compressor:C-4101` C-4101

| 대상 ID | 역할·회로 | 시나리오 | 트윈 주입 | 모델 | 후속(연결) 대상 | 검증 결과 | 제외 사유 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| P-4101 | source `coupled:P-4101` | PM-SUCTION-LOSS | 예 | physical | P-4101-S2, P-4102 | D2-A 생성기 시험·D2-B Modelica·D4 브라우저 E2E·DB 감사 통과 |  |
| P-4101 | source `coupled:P-4101` | OP-THROUGHPUT-CHANGE | 예 | physical | P-4101-S2, P-4102 | D2-A 생성기 시험·D2-B Modelica·D4 브라우저 E2E·DB 감사 통과 |  |
| P-4101 | source `coupled:P-4101` | PM-IMPELLER-WEAR | 예 | physical | P-4101-S2, P-4102 | D2-A 생성기 시험·D2-B Modelica·D4 브라우저 E2E·DB 감사 통과 |  |
| P-4101-S2 | source `coupled:P-4101` | PM-SUCTION-LOSS | 예 | physical | P-4101, P-4102 | D14a·트윈-3 생성기 시험(PR #28) |  |
| P-4101-S2 | source `coupled:P-4101` | PM-IMPELLER-WEAR | 예 | physical | P-4101, P-4102 | D14a·트윈-3 생성기 시험(PR #28) |  |
| M-4102 | driver `compressor:C-4102` | OP-LOAD-CHANGE | 예 | physical | — | D14a·트윈-3 생성기 시험(PR #28) |  |
| C-4102 | compressor `compressor:C-4102` | RC-VALVE-LEAK | 예 | physical | M-4102 | D14a·트윈-3 생성기 시험(PR #28) |  |
| C-4102 | compressor `compressor:C-4102` | RC-LIQUID-INGRESS | 아니오 | empirical | — | 주입 차단(UI·서버) | 물리 파라미터가 없는 경험 신호 모드라 이 트윈에서 주입하지 않습니다. |
| M-4101 | driver `compressor:C-4101` | OP-LOAD-CHANGE | 예 | physical | — | D14a·트윈-3 생성기 시험(PR #28) |  |
| GB-4101 | driver `compressor:C-4101` | GB-LUBE-WEAR | 예 | physical | — | D14a·트윈-3 생성기 시험(PR #28) |  |
| C-4101 | compressor `compressor:C-4101` | CC-SURGE | 예 | empirical | — | D14a·트윈-3 생성기 시험(PR #28) |  |
| C-4101 | compressor `compressor:C-4101` | CC-FOULING | 예 | physical | GB-4101, M-4101 | D14a·트윈-3 생성기 시험(PR #28) |  |
| C-4101 | compressor `compressor:C-4101` | CC-SUCTION-RESTRICTION | 예 | physical | GB-4101, M-4101 | D14a·트윈-3 생성기 시험(PR #28) |  |
| F-4101 | 회로 밖 | FN-IMPELLER-FOULING | 아니오 | empirical | — | 주입 차단(UI·서버) | 팬 물리 후보(유량·차압·전류·회전수 태그 있음): CDU F-8201 과 같은 팬 회로 형식으로 만들 수 있으나 이 플랜트의 연소 공기 경로 경계와 Python·Modelica 검증을 수행하지 않았습니다. 미검증이므로 주입하지 않습니다. |
| F-4101 | 회로 밖 | FN-FOULING-SPEED-UP | 아니오 | empirical | — | 주입 차단(UI·서버) | 팬 물리 후보(유량·차압·전류·회전수 태그 있음): CDU F-8201 과 같은 팬 회로 형식으로 만들 수 있으나 이 플랜트의 연소 공기 경로 경계와 Python·Modelica 검증을 수행하지 않았습니다. 미검증이므로 주입하지 않습니다. |
| P-4102 | downstream `coupled:P-4101` | PM-SUCTION-LOSS | 예 | physical | P-4101, P-4101-S2 | D2-A 생성기 시험·D2-B Modelica·D4 브라우저 E2E·DB 감사 통과 |  |
| P-4102 | downstream `coupled:P-4101` | PM-SUCTION-HOT | 아니오 | empirical | — | 주입 차단(UI·서버) | 흡입 유체 온도 상승의 증기압·NPSH 영향을 이 결합 회로가 계산하지 않아(캐비테이션 모델 없음) 일부만 물리로 표현됩니다. 트윈에서 주입하지 않습니다. |
| P-4102 | downstream `coupled:P-4101` | PM-IMPELLER-WEAR | 예 | physical | — | D2-A 생성기 시험·D2-B Modelica·D4 브라우저 E2E·DB 감사 통과 |  |
| P-4103 | 회로 밖 | PM-SUCTION-LOSS | 아니오 | empirical | — | 주입 차단(UI·서버) | 분별탑 환류 펌프: FR→P-4103→FR 루프와 탑 내부 수력을 계산하지 않으며 전류 태그가 없습니다. |

## 연쇄 규칙 쌍 (BING-145, 2026-12-01)

`simulator/cascade.derive_links` 를 트윈 실행 설정으로 돌린 결과다. 원인 설비의 원인 모드가 중 이상 세기로 오래 이어지면 대상 설비에 연쇄 사건(대상 모드의 물리 파라미터 하나, 손상)을 연다. 시간은 시연용으로 압축했다(README "트윈 보강 설정·출력").

| 공장 | 규칙 | 원인 설비 | 원인 모드 | 대상 설비 | 대상 모드(파라미터) |
| --- | --- | --- | --- | --- | --- |
| CDU | R1 | P-8101A | PM-SUCTION-LOSS | P-8101A | PM-IMPELLER-WEAR (`impeller_wear`) |
| CDU | R1 | P-8101B | PM-SUCTION-LOSS | P-8101B | PM-IMPELLER-WEAR (`impeller_wear`) |
| CDU | R1 | P-8303A | PM-SUCTION-HOT, PM-SUCTION-LOSS | P-8303A | PM-IMPELLER-WEAR (`impeller_wear`) |
| CDU | R1 | P-8401A | PM-SUCTION-LOSS | P-8401A | PM-IMPELLER-WEAR (`impeller_wear`) |
| CDU | R2 | P-8101A | PM-IMPELLER-WEAR | P-8401A | PM-SUCTION-LOSS (`strainer_blockage`) |
| CDU | R2 | P-8101B | PM-IMPELLER-WEAR | P-8401A | PM-SUCTION-LOSS (`strainer_blockage`) |
| CDU | R3 | P-8101A | PM-DISCHARGE-VALVE-RESTRICTION, PM-IMPELLER-WEAR, PM-SUCTION-LOSS | P-8101B | PM-IMPELLER-WEAR (`impeller_wear`) |
| CDU | R3 | P-8101B | PM-IMPELLER-WEAR, PM-SUCTION-LOSS | P-8101A | PM-IMPELLER-WEAR (`impeller_wear`) |
| CDU | R4 | P-8101A | PM-IMPELLER-WEAR, PM-SUCTION-LOSS | P-8401A | PM-IMPELLER-WEAR (`impeller_wear`) |
| CDU | R4 | P-8101B | PM-IMPELLER-WEAR, PM-SUCTION-LOSS | P-8401A | PM-IMPELLER-WEAR (`impeller_wear`) |
| CDU | R5 | P-8101A | PM-DISCHARGE-VALVE-RESTRICTION | P-8101A | PM-IMPELLER-WEAR (`impeller_wear`) |
| CDU | R6 | P-8101A | PM-DISCHARGE-VALVE-RESTRICTION, PM-IMPELLER-WEAR, PM-SUCTION-LOSS | P-8303A | PM-IMPELLER-WEAR (`impeller_wear`) |
| CDU | R6 | P-8101B | PM-IMPELLER-WEAR, PM-SUCTION-LOSS | P-8303A | PM-IMPELLER-WEAR (`impeller_wear`) |
| CDU | R6 | P-8401A | PM-IMPELLER-WEAR, PM-SUCTION-LOSS | P-8303A | PM-IMPELLER-WEAR (`impeller_wear`) |
| HOU | R1 | P-2101 | PM-SUCTION-LOSS | P-2101 | PM-IMPELLER-WEAR (`impeller_wear`) |
| HOU | R1 | P-2101-S2 | PM-SUCTION-LOSS | P-2101-S2 | PM-IMPELLER-WEAR (`impeller_wear`) |
| HOU | R1 | P-2701 | PM-SUCTION-LOSS | P-2701 | PM-IMPELLER-WEAR (`impeller_wear`) |
| HOU | R2 | P-2101 | PM-IMPELLER-WEAR | P-2101-S2 | PM-SUCTION-LOSS (`strainer_blockage`) |
| HOU | R2 | P-2101-S2 | PM-IMPELLER-WEAR | P-2701 | PM-SUCTION-LOSS (`strainer_blockage`) |
| HOU | R4 | P-2101 | PM-IMPELLER-WEAR, PM-SUCTION-LOSS | P-2101-S2 | PM-IMPELLER-WEAR (`impeller_wear`) |
| HOU | R4 | P-2101-S2 | PM-IMPELLER-WEAR, PM-SUCTION-LOSS | P-2701 | PM-IMPELLER-WEAR (`impeller_wear`) |
| HOU | R8 | C-2301 | CC-SUCTION-RESTRICTION | C-2301 | CC-FOULING (`impeller_wear`) |
| RFCC | R1 | P-1101A | PM-SUCTION-LOSS | P-1101A | PM-IMPELLER-WEAR (`impeller_wear`) |
| RFCC | R1 | P-1101B | PM-SUCTION-LOSS | P-1101B | PM-IMPELLER-WEAR (`impeller_wear`) |
| RFCC | R1 | P-1303A | PM-SUCTION-LOSS | P-1303A | PM-IMPELLER-WEAR (`impeller_wear`) |
| RFCC | R2 | P-1101A | PM-IMPELLER-WEAR | P-1303A | PM-SUCTION-LOSS (`strainer_blockage`) |
| RFCC | R2 | P-1101B | PM-IMPELLER-WEAR | P-1303A | PM-SUCTION-LOSS (`strainer_blockage`) |
| RFCC | R3 | P-1101A | PM-IMPELLER-WEAR, PM-SUCTION-LOSS | P-1101B | PM-IMPELLER-WEAR (`impeller_wear`) |
| RFCC | R3 | P-1101B | PM-IMPELLER-WEAR, PM-SUCTION-LOSS | P-1101A | PM-IMPELLER-WEAR (`impeller_wear`) |
| RFCC | R4 | P-1101A | PM-IMPELLER-WEAR, PM-SUCTION-LOSS | P-1303A | PM-IMPELLER-WEAR (`impeller_wear`) |
| RFCC | R4 | P-1101B | PM-IMPELLER-WEAR, PM-SUCTION-LOSS | P-1303A | PM-IMPELLER-WEAR (`impeller_wear`) |
| RFCC | R8 | B-1201 | CC-SUCTION-RESTRICTION | B-1201 | CC-FOULING (`impeller_wear`) |
| RFCC | R8 | C-1401 | CC-SUCTION-RESTRICTION | C-1401 | CC-FOULING (`impeller_wear`) |
| RHDS | R1 | P-3101 | PM-SUCTION-LOSS | P-3101 | PM-IMPELLER-WEAR (`impeller_wear`) |
| RHDS | R1 | P-3101-S2 | PM-SUCTION-LOSS | P-3101-S2 | PM-IMPELLER-WEAR (`impeller_wear`) |
| RHDS | R1 | P-3102 | PM-SUCTION-LOSS | P-3102 | PM-IMPELLER-WEAR (`impeller_wear`) |
| RHDS | R2 | P-3101 | PM-IMPELLER-WEAR | P-3101-S2 | PM-SUCTION-LOSS (`strainer_blockage`) |
| RHDS | R2 | P-3101-S2 | PM-IMPELLER-WEAR | P-3102 | PM-SUCTION-LOSS (`strainer_blockage`) |
| RHDS | R4 | P-3101 | PM-IMPELLER-WEAR, PM-SUCTION-LOSS | P-3101-S2 | PM-IMPELLER-WEAR (`impeller_wear`) |
| RHDS | R4 | P-3101-S2 | PM-IMPELLER-WEAR, PM-SUCTION-LOSS | P-3102 | PM-IMPELLER-WEAR (`impeller_wear`) |
| RHDS | R8 | C-3101 | CC-SUCTION-RESTRICTION | C-3101 | CC-FOULING (`impeller_wear`) |
| VRDS | R1 | P-4101 | PM-SUCTION-LOSS | P-4101 | PM-IMPELLER-WEAR (`impeller_wear`) |
| VRDS | R1 | P-4101-S2 | PM-SUCTION-LOSS | P-4101-S2 | PM-IMPELLER-WEAR (`impeller_wear`) |
| VRDS | R1 | P-4102 | PM-SUCTION-LOSS | P-4102 | PM-IMPELLER-WEAR (`impeller_wear`) |
| VRDS | R2 | P-4101 | PM-IMPELLER-WEAR | P-4101-S2 | PM-SUCTION-LOSS (`strainer_blockage`) |
| VRDS | R2 | P-4101-S2 | PM-IMPELLER-WEAR | P-4102 | PM-SUCTION-LOSS (`strainer_blockage`) |
| VRDS | R4 | P-4101 | PM-IMPELLER-WEAR, PM-SUCTION-LOSS | P-4101-S2 | PM-IMPELLER-WEAR (`impeller_wear`) |
| VRDS | R4 | P-4101-S2 | PM-IMPELLER-WEAR, PM-SUCTION-LOSS | P-4102 | PM-IMPELLER-WEAR (`impeller_wear`) |
| VRDS | R8 | C-4101 | CC-SUCTION-RESTRICTION | C-4101 | CC-FOULING (`impeller_wear`) |

규칙 뜻: R1 흡입 손실 → 같은 펌프 마모 · R2 앞 펌프 마모 파편 → 뒤 펌프 스트레이너 막힘 · R3 병렬 펌프 한쪽 고장 → 다른 쪽 과부하 마모 · R4 앞 펌프 막힘·마모 → 뒤 펌프 NPSH 부족 → 뒤 펌프 마모 · R5 토출 제한 저유량 → 같은 펌프 마모 · R6 상류 회로 유량 저하 → 하류 단일 펌프 저유량 마모(회로 간) · R7 흡입 유체 온도 → 뒤 펌프 흡입 온도 전달(손상 아님) · R8 원심 압축기 흡입 제한 → 서지 → 임펠러 손상.
R7(흡입 온도 전달)은 원인 모드 `PM-SUCTION-HOT` 을 트윈에서 걸 수 있는 펌프(CDU P-8303A)의 공정 하류에 물리 회로 펌프가 없어 현재 쌍이 없다.
