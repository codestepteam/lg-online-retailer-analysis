# PDP 모수 묶음(bundle) 형식

`lg-online-retailer-analysis`가 월마다 내보내고 `lg-pipeline` 대시보드 "PDP 모수 흐름" 화면이 받아 그리기만 하는 묶음이다. 묶음에는 단계·규칙·행만 넣는다. 화면 숫자는 화면이 `rows.csv`에서 센다. 묶음 안 숫자는 대조용(`checks.json`)이고, 예외는 행이 LG BigQuery에만 있는 OSM 조회 단계 숫자(`osm.json`)다. 그림은 넣지 않는다(화면이 `flow.json`으로 자동 배치). 규칙·단계 정의는 Git 파일로 관리하고 DB에는 행만 넣는다(2026-12-02 사용자 결정).

형식 버전 1(2026-12-02, 0단계: 형식 확정). 판정 코드는 아직 `excluded_at` 등을 남기지 않아, 11월 예시 묶음은 `tools/derive_v2_bundle.py`(임시)가 내부판에서 바꿔 만든다.

2026-12-02 판정 코드를 `flow.json` 순서대로 실행하게 바꾸며 S2 단계를 코드 검사 순서에 맞게 나눴다(판정 결과는 한 행도 바뀌지 않음). `d_brand` 뒤에 `d_dishwasher`(식기세척기 조사 국가, 예전 `d_category`의 첫 검사)와 `d_retailer_code`(Electroplanet 상품명 약어·RTV 주소 분류, ②제품군 또는 ③리리부로 뺌. 예전에는 `d_category`·`d_keyword`에 나눠 적혀 있었지만 코드는 제품군 검사 중간에 돈다)를 넣었고, 뒤 단계의 `seq`는 2씩 밀렸다. `d_brand`·`d_retailer_code`·`d_category`·`d_keyword`·`d_page`는 `checks`로 하위 검사 순서를 적는다.

## 파일

| 파일 | 내용 | 스키마 |
| --- | --- | --- |
| `manifest.json` | 달, 공유본 버전·파일, 원본 내부판(이름·sha256·행 수), `analysis_commit`, 판정 코드 파일별 sha256(`code_fingerprint`), 회차 config 파일별 sha256(`config_fingerprint`), 추가 열의 출처(`row_columns_source`), 묶음 파일별 sha256·행 수, 생성 시각 | `schema/manifest.schema.json` |
| `flow.json` | 단계 정의. 이 폴더의 `flow.json`이 정본이고 묶음에는 그 복사본이 들어간다 | `schema/flow.schema.json` |
| `rules.json` | 그달 규칙 값(브랜드·제품군·키워드·페이지·판매자·중복·검색·OSM 조회 설정·손 보정 M1~). 단계의 `rules`가 JSON 포인터로 가리킨다 | `schema/rules.schema.json` |
| `rows.csv` | 모수 내부판 전체 행(28열) + 추가 6열(아래). EY 공유본 형식은 그대로 둔다 | `schema/rows.schema.json`(한 행) |
| `terms.csv` | 그달 검색어(제외한 검색어는 `excluded=true`) | `schema/terms.schema.json`(한 행) |
| `osm.json` | 기준일 선정 기준(`selection`: 조회 기간, 백분위, 최소 비율, 최소 수집일, 출처 표, 동일 URL에서 남기는 순서), 리테일러별 요청·선정 기준일(`retailers`), OSM 조회 단계 행 수(`counts`) | `schema/osm.schema.json` |
| `checks.json` | 대조값: 전체·포함·제외·확인 필요, 단계별 제외 수, `kept_by`·`corrected_by` 수, 제외단계 값별 수, `rows.csv` sha256(모두 전체/osm/search) | `schema/checks.schema.json` |

## 단계(`flow.json` steps)

| 필드 | 뜻 |
| --- | --- |
| `id`, `seq` | 단계 id, 판정 코드의 실제 실행 순서(겹치지 않음). `s2_filter.py`·`s5_judge.py`는 본선 판단 단계(`kind: decision`, `count_source: rows`, `parent` 없음)를 이 순서로 실행한다(`flow_steps.py`). 순서를 바꾸면 실행 순서가 바뀐다 |
| `checks` | 본선 판단 단계 안의 하위 검사 `{id, name}` 목록. 코드의 여러 검사가 한 단계에 걸칠 때 적힌 순서대로 실행한다. 없으면 단계 id 하나가 검사 id다. 판정 코드의 등록표(`s2_filter.CHECKS`, `s5_judge.CHECKS`)와 하나라도 다르면 판정을 시작하지 않고 멈춘다 |
| `stage` | `stages[]`의 id(S0 기본 설정 … 최종 모수) |
| `kind` | terminal · process · decision · data · manual |
| `name`, `summary`, `note` | 짧은 명사구 이름, 한 줄 요약, 도형 옆 메모 |
| `flows` | 그 단계를 지나는 흐름(`osm`, `search`) |
| `exclusion` | 그 단계가 빼는 행의 상자: `id`(x_…), `name`, `stage_labels`(내부판 제외단계 값들), OSM 단계는 `osm_count` |
| `exclude_when` | 판단 답이 `yes`/`no`일 때 빠진다 |
| `parent`, `keeps` | 곁가지 단계의 본선 부모, 예외로 남기는 판단인지 |
| `branches` | 갈래: `yes`/`no` → 단계 id, `next`(다음 본선 단계), `exclude`(부모의 제외 상자) |
| `rules` | `rules.json#/…`, `osm.json#/…` JSON 포인터, `terms.csv` |
| `count_source` | `rows`(행에서 셈), `osm`(`osm.json` counts의 `osm_count`), `kept`, `check_needed`, `corrected`, `none` |
| `code` | 판정 코드 위치(참고) |

`exclusion`은 본선 단계에만 둔다. 곁가지(`parent`)로 빠지는 행도 `excluded_at`은 본선 부모다(예: 판매자 미확인 → 예외 규칙 해당 → 제외는 `d_seller_known`).

## `rows.csv` 추가 열

| 열 | 값 |
| --- | --- |
| `flow` | `osm` / `search`(`흐름` OSM/검색) |
| `excluded_at` | 행을 뺀 단계 id. 포함 행은 빈 값. 수동 보정으로 뺀 행은 그 보정이 대신한 판단 단계(예: Passap 냉장고 → `d_brand`, 회차 `config/manual_fixes.json`의 `excluded_at`) |
| `reason_group` | 사유 틀: 행마다 달라지는 관찰값(브랜드, 판매자 이름, 걸린 키워드, 주소 조각, 대표 행 번호, 페이지 상태·제목)을 채우기 전 문구. 예: `대상 브랜드 아님({brand})`, `외부 판매자 ({name})`, `리퍼비시 단어 "{word}"(제외키워드 시트)`, `같은 상품(실제 도착 주소 같음, 대표 행 {first})`. 규칙 쪽 이름(제외 유형, 제품군 이름)과 고정 문구는 채운 그대로다. 설정 문구를 쓰는 사유는 설정 문구 그대로 |
| `kept_by` | 예외로 남긴 단계 id들(`;`로 이음). 남긴 뒤 다른 단계에서 빠진 행도 그대로 둔다 |
| `check_needed` | `true` / `false`(`판정`이 확인 필요) |
| `corrected_by` | 수동 보정 id들(`rules.json` `manual_corrections[].id` = 회차 `config/manual_fixes.json`의 `corrections[].id`, `;`로 이음) |

이 다섯 열(`flow` 제외)은 판정 코드가 직접 내부판(`judgments/step1.csv`, `final/전체판정_내부_*.csv`) 끝에 적는다(`flow_steps.STEP_COLUMNS`). EY 공유본(`s6_share.py`)에는 넣지 않는다(`tests/test_flow_steps.py` `ShareUnchanged`).

## 숫자 세는 식

| 숫자 | 식 |
| --- | --- |
| 대상(step) | `flow ∈ step.flows` 이고 (`excluded_at`이 비었거나 `seq(excluded_at) ≥ seq(step)`)인 행 수. `parent`가 있는 곁가지는 세지 않는다 |
| 제외(step) | `excluded_at == step.id`인 행 수 |
| 통과(step) | 대상 − 제외 |
| 예외로 남김(step) | `kept_by`에 step.id가 있는 행 수(`count_source: kept`) |
| 확인 필요 | `check_needed == true`이고 `excluded_at`이 빈 행 수(`count_source: check_needed`) |
| 수동 보정 | `corrected_by`가 빈 값이 아닌 행 수(`count_source: corrected`) |
| 제외 확정·최종 모수 | `excluded_at`이 빈 값이 아닌 행 / 빈 행 |
| OSM 조회 단계 | `osm.json` counts: 조회 = `query_rows`, 동일 URL 제외 = `same_url_excluded`, 첫 화면 대상 = 조회 − 동일 URL, 첫 화면 제외 = `home_excluded` |

## 도구

| 명령(`pipeline/` 폴더에서) | 하는 일 |
| --- | --- |
| `uv run --with jsonschema==4.23.0 python bundle/bundle.py check <묶음 폴더>` | 스키마, 단계 앞뒤 관계, `rules` 참조, 행 값과 단계 정의, manifest sha256·행 수, `checks.json`·OSM 숫자 대조 |
| `python bundle/tools/derive_v2_bundle.py …` | 임시(A2 이후 삭제): 내부판 → 묶음. `excluded_at`은 `lg-pipeline` `dashboard/shared/pdp-candidate-flow.ts` `classifyExclusion`과 같은 규칙 |
| `python bundle/tools/compare_screen.py <묶음 폴더>` | 임시(A2 이후 삭제): 위 식으로 센 숫자와 `lg-pipeline` 개발 대시보드 API 숫자 비교(읽기 전용) |
| `python -m unittest tests.test_bundle` | 단계 정의·식·변환 규칙 테스트 |

## 판정 코드가 남기는 곳(2026-12-02부터)

| 열 | 예전(11월 예시 묶음, `derive_v2_bundle.py`) | 지금 |
| --- | --- | --- |
| `excluded_at` | 제외단계 + 제외사유 앞부분으로 추정 | 행을 뺀 검사 함수가 그때 실행 중인 단계 id를 적는다(`flow_steps.Case.excluded`, s5 중복은 `remove_duplicates`, 수동 보정은 `manual_fix.py`) |
| `kept_by` | 메모 문구로 찾음. S2 묶음 예외는 S2 뒤 판단에서 빠진 행의 메모가 남지 않아 일부만 | 예외로 남긴 지점이 단계 id를 적는다(`d_bundle_category`, `d_bundle_part`, `d_ey_exception`) |
| `corrected_by` | 2026-11 손 보정 행번호 목록(D179~D183)으로 채움 | `manual_fix.py`가 회차 `config/manual_fixes.json`(id, 대상 행번호와 대조 열, 바꿀 값, 근거)을 S5 판정 뒤에 적용하며 적는다. 파일이 없거나 비면 아무것도 하지 않는다 |
| `reason_group` | 사유 문자열에서 번호를 지워 만듦 | 사유 틀(위 표)을 적는다 |
