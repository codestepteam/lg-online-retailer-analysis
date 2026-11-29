# 페이지 id는 같고 주소 글자만 다른 쌍: Costco, Falabella 62쌍 밖의 리테일러 대조

2026-11-23 작업. EY 답변("페이지 내용이 완전히 같으면 중복 제거")을 받아, 10월 PDP 모수(v8.1)의 OSM 23개 리테일러에서 주소 속 페이지 id(리테일러 내 제품 페이지 식별자)가 같고 주소 글자가 다른 쌍을 찾고, 2026-11-21의 62쌍 파일(`../d079-62-same-pdp-20261121/`)과 같은 방식으로 대조했다. 판정 CSV는 고치지 않았다. 커밋, 푸시, 두레이 등록도 하지 않았다.

## 어떤 리테일러를 골랐나

리테일러마다 페이지 id를 뽑는 규칙(정규식)을 만들어 v8.1의 OSM 23곳 모든 행(제외된 행 포함)에 적용하고, 페이지 id가 같은데 열 주소가 다른 묶음을 셌다. 열 주소는 '접속 후 URL', 그 칸이 비면 '확인 요청 URL'.

| 리테일러 | 쌍 | 10월 상태 |
|---|---:|---|
| Costco 캐나다 | 43 (+ 둘 다 페이지 없음 1) | 62쌍 파일에서 확인 |
| Falabella 칠레 | 19 + **3** | 19쌍은 62쌍 파일에서 확인. 3쌍(행 8824/8847, 8832/8848, 8838/8845)은 10월에 둘 다 포함으로 남았고 62쌍 파일에 없다 |
| Lazada 싱가포르, 태국 | 99 | 꼬리(`___{compress…}`) 쌍. EY 답변 받음, 11월 규칙 D151 |
| **Elgiganten 스웨덴** | **6** | 12행 모두 주소에 outlet, ③리리부로 이미 제외 |
| **El Corte Inglés 스페인** | **1** | 2행 모두 reacondicionado(리퍼), ③리리부로 이미 제외 |
| **Darty 프랑스** | **1** | 2행 모두 외부 판매자(Icoza), ③리리부로 이미 제외. `?ofmp=` 꼬리표 유무만 다름 |
| 나머지 16곳 (Liverpool, Magalu, Coolblue, MediaMarkt 독일과 스페인, Amazon 독일과 이탈리아, Otto, Boulanger, Mediaworld, Unieuro, AO, Currys, Extra, MomoShop, Dienmayxanh) | 0 | Dienmayxanh는 주소에 페이지 id가 없다 |

쌍이 10개보다 적어 표본을 뽑지 않고 전부 확인했다(굵은 글씨 4곳, 11쌍 22행).

## 결과

| 리테일러 | 같음 | 다름 | 확인 못 함 | 두 주소의 도착 주소 |
|---|---:|---:|---:|---|
| Elgiganten 스웨덴 | 6 | 0 | 0 | 6쌍 모두 같음: 앞 행 주소를 열면 뒤 행 주소로 넘어감 |
| El Corte Inglés 스페인 | 1 | 0 | 0 | 같음: 앞 행 주소를 열면 뒤 행 주소로 넘어감 |
| Darty 프랑스 | 1 | 0 | 0 | 다름: 두 주소 모두 연 주소에 머묾 |
| Falabella 칠레 (추가 3쌍) | 3 | 0 | 0 | 3쌍 모두 다름: 두 주소 모두 연 주소에 머묾 |

- Darty 주의: 행 924 주소의 `ofmp=1437516603`(10월 판매자 Icoza의 제안)은 지금 화면의 판매자 제안 칸에 없다(지금은 Super10Count, NEXECOM). 그래서 두 주소 모두 같은 기본 화면이 나왔다. 10월에 그 주소가 보여 준 화면이 같았는지는 확인할 수 없다.
- El Corte Inglés: 두 주소 모두 응답 상태 410(없어진 페이지)인데 상품 화면(AGOTADO (품절))을 그대로 그려, 상품 화면으로 보고 값을 읽었다(`judge.py`의 `problems`).
- Elgiganten 쌍 2, 쌍 5: 'Teknisk specifikation (기술 사양)' 영역을 열어도 사이트가 사양 줄을 보여 주지 않아 사양표가 '양쪽 모두 없음'이다(시험 수집 `t2-` 두 건으로 다시 확인).

## 결과물

- `Elgiganten_주소글자만다른_6쌍_12행_PDP대조_20261123.xlsx`
- `ElCorteIngles_주소글자만다른_1쌍_2행_PDP대조_20261123.xlsx`
- `Darty_주소글자만다른_1쌍_2행_PDP대조_20261123.xlsx`
- `Falabella_주소글자만다른_추가3쌍_6행_PDP대조_20261123.xlsx`
- 시트는 62쌍 파일과 같이 요약, (행 수)행, 스크린샷, 검사 방법. 행 시트에 열을 더했다: 제외단계, 열어 본 URL, URL 출처 (v8.1 열), 이번에 열었을 때 도착한 주소, 두 주소의 도착 주소. '주소 끝 PDP 식별자'는 '주소 속 페이지 id'로 바꿨다(D150 용어). 쌍 안에서 행번호가 앞선 행을 '대표 행', 뒤 행을 '중복 후보 행'으로 불렀다.
- `values.csv`: 22행의 엑셀 표시 값과 항목별 원문 전체. `result.json`: 판정 요약.
- `raw2/`: 주소마다 수집한 원본(`<작업 이름>.json`, 수집 시각 포함). `raw2/frames/`: Falabella 제조사 설명 문서 2개.
- `screenshots2/`: `f-<행번호>.jpg` 전체 페이지, `.top.jpg` 화면 한 장, `.full.json` 높이와 조각 기록.

작업 이름 앞 글자: `f` 본 수집(엑셀에 쓴 것), `t` 첫 시험 수집(사이트 구조 확인용, Darty 2건은 한국 접속이라 403), `t2` Elgiganten 사양 영역을 연 재확인, `t3` 프랑스 접속 첫 시험.

## 수집 조건

모두 이 맥의 Chrome을 임시 프로필의 별도 창으로 띄워 `collect_chrome.mjs`(FULL=1)로 수집했다. 유료 호출은 없다.

| 리테일러 | 화면 | 접속 | 비고 |
|---|---|---|---|
| Elgiganten | 1200x800 | 한국 | 쿠키 안내 없음, 사양 영역 열기 |
| El Corte Inglés | 1200x800 | 한국 | 쿠키 안내에서 'Rechazar todas (모두 거부)' |
| Darty | 1200x800 | 프랑스 VPN(사용자가 연결) | 한국 접속은 403. 본 수집 때 쿠키 안내 안 뜸 |
| Falabella | 1440x900 | 칠레 VPN(사용자가 연결), 주소 사이 30초 | 행 8838에서 사람 확인 화면, 약 3분 뒤 풀린 다음 이어 감. 제조사 설명 문서 2개는 `collect_frames.mjs`로 따로 열었다 |

## 실행한 명령 (이 폴더에서)

```sh
PY=~/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3
$PY make_jobs.py                                           # 대상 11쌍 → jobs.json
FULL=1 GAP=3 node collect_chrome.mjs <임시 프로필> queue_se_es.txt      # Elgiganten 12, El Corte Inglés 2
FULL=1 GAP=3 node collect_chrome.mjs <임시 프로필> queue_fr.txt         # Darty 2 (프랑스 VPN)
FULL=1 VW=1440 VH=900 GAP=30 node collect_chrome.mjs <임시 프로필> queue_cl.txt   # Falabella 6 (칠레 VPN)
node collect_frames.mjs <임시 프로필> frame_srcs.json       # Falabella 제조사 설명 문서
$PY stitch_full.py                                         # 전체 페이지 그림 잇기
$PY extract_values.py f-…                                  # 원본 → extracted (항목 값)
$PY make_excels.py                                         # 판정, values.csv, 엑셀 4개
swiftc -O ocr.swift -o <ocr>; $PY verify_pid.py <ocr>      # 검증
```

`make_all.py`, `verify.py`, `texts.py`는 62쌍 폴더에서 복사해 온 원본으로, 이 폴더에서는 쓰지 않는다(대신 `make_excels.py`, `verify_pid.py`, `texts_pid.py`). `collector.js`, `extract_values.py`, `judge.py`, `build_excel.py`는 62쌍 폴더 것을 고쳐 썼다: Elgiganten, El Corte Inglés, Darty 값 뽑기 추가, 쿠키 거부, 410 상품 화면 허용, 주소 전체 비교, 리테일러별 엑셀.

## 검증 결과 (`verify_pid.py`, 리테일러마다 11개, 모두 통과)

| 검증 | 내용 |
|---|---|
| 2 | 엑셀 행 시트 모든 칸 = values.csv(불일치 0), v8.1 열 = v8.1 원본, raw 원본에서 다시 뽑은 값 = values.csv 원문, 연 주소와 도착 주소 = 원본 기록 |
| 3 | 시트 4개, 행 수, 행번호 순서 = jobs.json, 쌍마다 페이지 id 같고 주소 다름, 그림 링크가 같은 행번호 자리로 감 |
| 4 | 스크린샷 22장 모두 있음, 그림 크기 = 수집 때 잰 폭과 높이, 그림 맨 위 1600픽셀에서 상품명 낱말 80% 이상이 글자 인식으로 읽힘 |
| 6 | 요약 시트 판정 숫자 = 행 시트 |
