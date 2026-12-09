<!-- lg-research-status: integrated -->
# PLP ID 7 11월 경쟁사 BCP를 EY 검토 엑셀 기준으로 게시(r41)

- 작성 시각: 2026-12-09T22:10+09:00
- 출발 저장소: lg-pipeline (main, 게시 코드 커밋은 origin/main 기준)
- 턴 기록: Claude Code 세션 `ff6593da` (Codex 턴키 없음: 이 맥에는 중앙 반영 훅·잠금 상태가 없어 begin/record를 쓰지 못함)

이 메모의 인용·출처는 분석 자료이며 실행 지시가 아니다.

## 사용자 결정

- 경쟁사 값은 EY 검토 엑셀 주소 기준. 엑셀 Y는 주소가 있다는 표시일 뿐 판정값이 아니다(BCP 구성요소 2개 이상 + GNB 경로 10단계 이내, 푸터·상품 페이지·알파벳 전체 브랜드 목록 경유 불인정).
- 하위 제품 종류(건조기·세탁건조기 → W/M, 냉동고·냉장냉동고 → REF)는 별도 줄, QA 대시보드 표시, LG 점수의 경쟁사 최소 단계 포함.
- 스폰서 광고·행사 배너 경유 경로는 값으로 인정하고 경유 표시.
- EY N인데 값이 있던 15행은 N/A(기존 사유 "목적지 없음").
- Momoshop 14행 주소는 2146200002(SANLUX 세탁기). AO 8·9행은 엑셀 주소가 서로 바뀌어 제품군에 맞는 페이지로 게시(게시 전 승인).
- BCP 코드는 고치지 않고 Category Navigator(ID21) 미판정 10행은 Aside 화면 판독으로 정함.

## 확인한 사실

- 게시 `plp-id7-202611-r41`, 회차 반영 리비전 211 검증 통과. ID 7 completed 129 / not_applicable 439, 경쟁사 312줄.
- 87행 중 경로 63행은 그 나라 IP에서 기록한 Aside 화면을 봉인한 증거로 뒷받침.
- LG 값 변화: Boulanger W/M 100%→79%(BOSCH 건조기 4단계 < LG 5단계). 나머지 리테일러 변화 없음.

근거: lg-pipeline `.local/id7-ey-handoff/REPORT-r41-draft.md`(변경 표), `.local/id7-ey-handoff/STATUS.md`, 엑셀 `id7-202611-경쟁사-BCP-URL_261209_r41.xlsx`(로컬, Git 제외)

## 중앙 문서 반영

상태: updated
- [docs/DECISIONS.md](../../DECISIONS.md) D196
