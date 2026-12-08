# PDP 모수 묶음(bundle) 형식

`lg-online-retailer-analysis`가 월마다 내보내고 `lg-pipeline` 대시보드 "PDP 모수 흐름" 화면이 받아 그리기만 하는 묶음이다. 묶음에는 단계·규칙·행만 넣는다. 화면 숫자는 화면이 `rows.csv`에서 센다. 묶음 안 숫자는 대조용(`checks.json`)이고, 예외는 행이 LG BigQuery에만 있는 OSM 조회 단계 숫자(`osm.json`)다. 그림은 넣지 않는다(화면이 `flow.json`으로 자동 배치). 규칙·단계 정의는 Git 파일로 관리하고 DB에는 행만 넣는다(2026-12-02 사용자 결정).

형식 버전 1(2026-12-02, 0단계: 형식 확정). 처음 만든 11월 예시 묶음은 판정 코드가 `excluded_at` 등을 남기기 전이라 내부판에서 추정해 만들었다(그 변환 도구는 지웠다). 2026-12-02부터 판정 코드가 이 열들을 직접 남기고, 묶음은 `python run.py bundle`(`bundle_export.py`)로 만든다.

2026-12-02 판정 코드를 `flow.json` 순서대로 실행하게 바꾸며 S2 단계를 코드 검사 순서에 맞게 나눴다(판정 결과는 한 행도 바뀌지 않음). `d_brand` 뒤에 `d_dishwasher`(식기세척기 조사 국가, 예전 `d_category`의 첫 검사)와 `d_retailer_code`(Electroplanet 상품명 약어·RTV 주소 분류, ②제품군 또는 ③리리부로 뺌. 예전에는 `d_category`·`d_keyword`에 나눠 적혀 있었지만 코드는 제품군 검사 중간에 돈다)를 넣었고, 뒤 단계의 `seq`는 2씩 밀렸다. `d_brand`·`d_retailer_code`·`d_category`·`d_keyword`·`d_page`는 `checks`로 하위 검사 순서를 적는다.

2026-12-07 판단 단계를 종류별로 묶었다(D192). S2 본선은 `d_brand`(브랜드) → `d_category`(제품군) → `d_keyword`(리리부) 세 단계, S5의 페이지 분류는 `d_category_path` 한 단계다. `d_dishwasher`는 `d_category`의 첫 검사(`dishwasher_country`)가 됐고, `d_retailer_code`(리테일러별 상품명 규칙, URL 분류 규칙)는 조사 제품군 밖이면 `d_category`(`name_front_abbr_outside`, `url_category_outside`), 부품이면 `d_keyword`(`name_front_abbr_part`, `url_category_part`)의 검사로 나뉘었다. `d_accessory`는 `d_category_path`의 검사(`path_accessory`)가 됐고 그 단계는 제품군 밖(`path_category`)을 먼저 본다. 뒤 단계의 `seq`는 2 또는 3씩 당겨졌다(`end` 32 → 29). 11월 재판정(v2 59,725행과 벨기에 1,825행의 최종 판정, v3 65,420행의 1차 필터)은 33열 모두 같고 `excluded_at`의 단계 id만 위처럼 옮겨졌다. 달라지는 경우는 하나다: 리테일러별 규칙으로는 부품이고 상품명에 조사 대상 밖 제품군 단어도 있는 행은 제품군 검사가 먼저 끝나므로 ③리리부가 아니라 ②제품군으로 빠진다(10월 입력 2행, 둘 다 제외 그대로). 이 날짜 전에 만든 묶음의 `rows.csv`에는 옛 단계 id가 남아 있고, 그 묶음에 함께 든 옛 `flow.json` 복사본과 짝이 맞는다.

2026-12-07 같은 날 품절 계열을 모수에서 뺐다(D193, 동료의 PDP 판정에서 본다). S5의 `d_soldout`(품절·판매중단 여부) 단계를 없애고 `d_duplicate`부터 `seq`를 1씩 당겼다(`end` 29 → 28). `d_page`는 페이지 없음만 빼고(`x_page` 제외단계 `④페이지없음`), `d_seller_known`의 리테일러 규칙 중 단계 없이 `memo`만 있는 규칙은 빼지 않고 메모를 남긴다(`x_unknown_seller` 제외단계 `④페이지없음`, `③리리부`). S3는 품절 표시를 상태로 바꾸지 않아 새 회차 `rows.csv`에 `④품절`, `④판매중단`, `④영구품절`이 나오지 않는다. 스키마의 이 값들은 예전 묶음 때문에 남겨 둔다.

## 파일

| 파일 | 내용 | 스키마 |
| --- | --- | --- |
| `manifest.json` | 달, 공유본 버전·파일, 원본 내부판(이름·sha256·행 수), `analysis_commit`, 판정 코드 파일별 sha256(`code_fingerprint`), 회차 config 파일별 sha256(`config_fingerprint`), 추가 열의 출처(`row_columns_source`), 묶음 파일별 sha256·행 수, 생성 시각 | `schema/manifest.schema.json` |
| `flow.json` | 단계 정의. 이 폴더의 `flow.json`이 정본이고 묶음에는 그 복사본이 들어간다 | `schema/flow.schema.json` |
| `rules.json` | 그달 규칙 값(브랜드·제품군·키워드·페이지·판매자·중복·검색·OSM 조회 설정·수동 보정 M1~, `bundle/rules_export.py`가 회차 config에서 만든다). 단계의 `rules`가 JSON 포인터로 가리킨다 | `schema/rules.schema.json` |
| `rows.csv` | 모수 내부판 전체 행(28열) + 추가 6열(아래). EY 공유본 형식은 그대로 둔다 | `schema/rows.schema.json`(한 행) |
| `terms.csv` | 그달 검색어(제외한 검색어는 `excluded=true`) | `schema/terms.schema.json`(한 행) |
| `osm.json` | 기준일 선정 기준(`selection`: 조회 기간, 백분위, 최소 비율, 최소 수집일, 출처 표, 동일 URL에서 남기는 순서), 리테일러별 요청·선정 기준일(`retailers`), OSM 조회 단계 행 수(`counts`)와 그 OSM 브랜드 구분별 값(`counts_by_brand`: `lg`·`competitor`·`unknown`, 더하면 `counts`, S1a 기준일 보고에 브랜드 구분 표가 있을 때만) | `schema/osm.schema.json` |
| `checks.json` | 대조값: 전체·포함·제외·확인 필요, 단계별 제외 수, `kept_by`·`corrected_by` 수, 제외단계 값별 수, `rows.csv` sha256(모두 전체/osm/search), 브랜드 구분별 값(`by_brand`: `lg`·`competitor`·`unknown`마다 행·포함·제외·확인 필요·단계별 제외·예외로 남김) | `schema/checks.schema.json` |

## 위치와 적재

묶음은 GCS로 전달한다(2026-12-02 사용자 지시, D188). `run.py bundle`이 로컬 작업 폴더 `runs/{YYYY-MM}/bundle/`(Git 제외)에 만들고 검사를 통과하면 아래에 원래 이름 그대로 올린다. 같은 달을 다시 올리면 덮어쓴다(버전 폴더 없음).

```
gs://lg-content-capture-20260909-assets/pipeline/pdp-candidate-bundles/{YYYY-MM}/{manifest.json, flow.json, rules.json, osm.json, checks.json, rows.csv, terms.csv}
```

- `manifest.json`을 맨 마지막에 올린다. 읽는 쪽은 manifest `files`의 sha256으로 나머지를 확인하므로, 중간에 끊기면 예전 manifest가 남아 불일치로 드러난다.
- 올린 객체마다 다시 읽어 로컬 sha256과 대조하고, 다르면 실패한다(데이터 파일이 다르면 manifest를 올리지 않는다).
- 위치는 `bundle_upload.py`의 `DEFAULT_LOCATION` 하나이고, 시험할 때만 환경 변수 `PDP_BUNDLE_GCS_LOCATION`으로 바꾼다.
- 인증(`google-cloud-storage`): `GOOGLE_APPLICATION_CREDENTIALS`(키 파일 경로)·ADC, 없으면 `GOOGLE_CREDENTIALS_JSON`(서비스 계정 키 JSON 문자열, `lg-pipeline`과 같은 이름).

`lg-pipeline`에서는 행 적재(`import-pdp-candidates`) 뒤 GCS 묶음을 검사하고 `--apply`로 반영한다(월간 운영 절차 3-1b). 로컬 폴더 경로는 넘기지 않는다.

```sh
python -m pipeline.operations import-pdp-candidate-bundle --month YYYY-MM [--apply]
```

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
| `branch_labels` | 선택. 판단 갈래를 그릴 말 `{"yes": …, "no": …}`. 없으면 예/아니오로 그린다(`d_osm`: 보유/미보유). 판단 단계에만 둔다 |
| `rules` | `rules.json#/…`, `osm.json#/…` JSON 포인터, `terms.csv` |
| `count_source` | `rows`(행에서 셈), `osm`(`osm.json` counts의 `osm_count`), `kept`, `check_needed`, `corrected`, `none` |
| `code` | 판정 코드 위치(참고) |
| `method` | 선택. 판단 단계의 판정 방법(무엇을 보고 어떤 규칙으로 판정하는지), 한 줄씩. 화면 패널 맨 위에 "판정 방법"으로 나온다 |
| `handoff` | 선택. 그 단계에서 다음 단계로 넘기는 자료(파일과 열), 한 줄씩. 화면 패널 맨 위에 "넘기는 자료"로 나온다 |
| `refs` | 선택. 판정 근거 결정 번호(`docs/DECISIONS.md`의 `D…`). 화면에 그리지 않는다 |

화면 문구(`name`, `summary`, `note`, `exclusion.name`, `checks[].name`, `method`, `handoff`)는 화면 패널에 그대로 나오므로 한 줄 명사구로 쓰고 결정 번호·두레이 번호·내력은 넣지 않는다(결정 번호는 `refs`). `lg-pipeline` `dashboard/src/i18n/locales/ko.json`의 `pdpFlow.node.*`·`pdpFlow.desc.*`에서 온 문구는 그대로 둔다.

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
| OSM 조회 단계 | `osm.json` counts: 조회 = `query_rows`, URL 정리 제외 = `same_url_excluded`(같은 URL, 쿼리) + `home_excluded`(사이트 첫 화면, 파이썬) |
| 브랜드 구분 | 행의 `브랜드`를 앞뒤 공백을 빼고 대문자로 바꿔, 비었으면 `unknown`(브랜드 미확인), `LG`·`LGE`로 시작하고 바로 뒤에 영문·숫자가 없으면 `lg`, 그 밖은 `competitor`(`bundle.brand_group`, `lg-pipeline` 대시보드 LG·경쟁사 구분과 같은 식). 위 숫자를 그 구분의 행만으로 센다. OSM 조회 단계는 audit 행의 OSM 브랜드(`BRAND`, `osm_brand_prefix` 리테일러는 맨 앞 영문 단어)로 나눈 `counts_by_brand`를 쓰므로, OSM 후보 다음 단계부터 쓰는 판정 `브랜드`와 몇 행 다를 수 있다(OSM은 LG인데 판정 브랜드가 다른 행). 검사는 구분별 OSM 후보 수가 `rows.csv` OSM 행의 `OSM브랜드` 구분과 같은지 본다 |

## 단계 그림

`python bundle/bundle.py mermaid`의 출력이다(문서용. 대시보드는 이 글을 쓰지 않고 `flow.json`으로 직접 배치한다). `flow.json`을 바꾸면 다시 뽑아 넣는다(`tests/test_bundle.py`가 같은지 본다).

```mermaid
flowchart TD
  subgraph s0["기본 설정"]
    start(["시작"])
    config["기본 설정 로드"]
  end
  subgraph s1["후보 수집"]
    d_osm{"OSM 보유 여부"}
    osm_base_date["기준일 선정"]
    osm_query["OSM 조회"]
    d_osm_url{"URL 정리"}
    osm_candidates[/"OSM 후보"/]
    search_collect["검색 결과 수집"]
    merge["후보 병합"]
  end
  subgraph s2["1차 필터(페이지 미접속)"]
    d_brand{"대상 브랜드 여부"}
    d_category{"조사 제품군 여부"}
    d_bundle_category{"묶음 상품 여부"}
    d_keyword{"리리부 여부"}
    d_bundle_part{"본 제품+부품 묶음 여부"}
  end
  subgraph s34["페이지 수집·판매자 판정"]
    page_fetch["페이지 수집"]
    seller_judge["판매자 판정"]
  end
  subgraph s5["최종 판정"]
    d_page{"페이지 존재 여부"}
    d_category_path{"페이지 분류 여부"}
    d_seller_known{"판매자 확인 여부"}
    d_seller_rule{"예외 규칙 해당 여부"}
    p_check_needed["확인 필요 표시"]
    d_seller_excluded{"제외 판매자 여부"}
    d_ey_exception{"EY 예외 판매자 여부"}
    d_duplicate{"동일 상품 여부"}
  end
  subgraph fix["수동 보정"]
    manual_fix[/"수동 보정"\]
  end
  subgraph done["최종 모수"]
    final["최종 모수 확정"]
    end_(["종료"])
  end
  x_osm_url[("URL 정리 제외")]
  x_brand[("①브랜드 제외")]
  x_category[("②제품군 제외")]
  x_keyword[("③리리부 제외")]
  x_page[("④페이지없음")]
  x_category_path[("②제품군, ③리리부(페이지 분류) 제외")]
  x_unknown_seller[("④페이지없음·리리부")]
  x_seller[("③리리부(판매자) 제외")]
  x_duplicate[("④중복 제외")]
  start --> config
  config --> d_osm
  d_osm -- 보유 --> osm_base_date
  d_osm -- 미보유 --> search_collect
  osm_base_date --> osm_query
  osm_query --> d_osm_url
  d_osm_url -- 예 --> x_osm_url
  d_osm_url -- 아니오 --> osm_candidates
  osm_candidates --> merge
  search_collect --> merge
  merge --> d_brand
  d_brand -- 아니오 --> x_brand
  d_brand -- 예 --> d_category
  d_category -- 아니오 --> x_category
  d_category -- 예 --> d_keyword
  d_category -. 곁가지 .-> d_bundle_category
  d_bundle_category --> d_keyword
  d_keyword -- 예 --> x_keyword
  d_keyword -- 아니오 --> page_fetch
  d_keyword -. 곁가지 .-> d_bundle_part
  d_bundle_part --> page_fetch
  page_fetch --> seller_judge
  seller_judge --> d_page
  d_page -- 아니오 --> x_page
  d_page -- 예 --> d_category_path
  d_category_path -- 예 --> x_category_path
  d_category_path -- 아니오 --> d_seller_known
  d_seller_known -- 예 --> d_seller_excluded
  d_seller_known -- 아니오 --> d_seller_rule
  d_seller_rule -- 예 --> x_unknown_seller
  d_seller_rule -- 아니오 --> p_check_needed
  p_check_needed --> d_seller_excluded
  d_seller_excluded -- 예 --> d_ey_exception
  d_seller_excluded -- 아니오 --> d_duplicate
  d_ey_exception -- 예 --> d_duplicate
  d_ey_exception -- 아니오 --> x_seller
  d_duplicate -- 예 --> x_duplicate
  d_duplicate -- 아니오 --> manual_fix
  manual_fix --> final
  final --> end_
```

## 도구

| 명령(`pipeline/` 폴더에서) | 하는 일 |
| --- | --- |
| `uv run --python 3.12 --with-requirements requirements.txt python run.py bundle --month 2026-11 --share-version v2 [--out <폴더>] [--internal <내부판 CSV>] [--share-file <공유본 이름>]` | 묶음 내보내기(`bundle_export.py`): 판정 코드가 단계 열을 남긴 내부판(기본: 회차 `final/`의 내부판 하나) + 회차 `config/`(`manual_fixes.json` 포함) + `candidates/osm_date_report.md`·`osm_query.sql` → 7개 파일. 기본 위치는 회차 폴더의 `runs/{YYYY-MM}/bundle/`(`--out`으로 바꿀 수 있다). `manifest.row_columns_source`는 모두 `judge`. 끝에 아래 `check`와 같은 검사를 하고 문제가 있으면 올리지 않고 1로 끝난다. 통과하면 GCS 묶음 위치에 올린다(`--no-upload`면 만들기만) |
| `... python run.py bundle-upload --month 2026-11 --dir <묶음 폴더>` | 이미 만든 묶음 폴더 올리기(`bundle_upload.py`): 7개 파일, 위 검사 통과, manifest `month` = `--month`를 확인한 뒤 올린다 |
| `python bundle/bundle.py mermaid [flow.json]` | 단계 정의 → Mermaid flowchart 글(위 그림) |
| `uv run --with jsonschema==4.23.0 python bundle/bundle.py check <묶음 폴더>` | 스키마, 단계 앞뒤 관계, `rules` 참조, 행 값과 단계 정의, manifest sha256·행 수, `checks.json`·OSM 숫자 대조 |
| `python -m unittest tests.test_bundle tests.test_flow_steps tests.test_bundle_export tests.test_bundle_upload` | 단계 정의·식·그림, 판정 순서·단계 열·수동 보정, 내보내기, 올리기(가짜 GCS 클라이언트) 테스트 |

## 판정 코드가 남기는 곳(2026-12-02부터)

| 열 | 예전(11월 예시 묶음, 추정) | 지금 |
| --- | --- | --- |
| `excluded_at` | 제외단계 + 제외사유 앞부분으로 추정 | 행을 뺀 검사 함수가 그때 실행 중인 단계 id를 적는다(`flow_steps.Case.excluded`, s5 중복은 `remove_duplicates`, 수동 보정은 `manual_fix.py`) |
| `kept_by` | 메모 문구로 찾음. S2 묶음 예외는 S2 뒤 판단에서 빠진 행의 메모가 남지 않아 일부만 | 예외로 남긴 지점이 단계 id를 적는다(`d_bundle_category`, `d_bundle_part`, `d_ey_exception`) |
| `corrected_by` | 2026-11 손 보정 행번호 목록(D179~D183)으로 채움 | `manual_fix.py`가 회차 `config/manual_fixes.json`(id, 대상 행번호와 대조 열, 바꿀 값, 근거)을 S5 판정 뒤에 적용하며 적는다. 파일이 없거나 비면 아무것도 하지 않는다 |
| `reason_group` | 사유 문자열에서 번호를 지워 만듦 | 사유 틀(위 표)을 적는다 |
