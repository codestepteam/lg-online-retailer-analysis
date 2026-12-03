"""묶음 rules.json·osm.json·terms.csv 내용 만들기: 회차 config/*.json과 OSM 기준일 보고·쿼리를 단계별로 다시 묶는다. 외부 호출 없음.

lg-pipeline pipeline/operations/candidate_rules.py(대시보드 규칙 스냅샷)의 정규화를 이 저장소로 옮겼다(2026-12-02). 주석 키(_설명 등)는
note 문자열로, 비밀값처럼 보이는 키와 이 컴퓨터 경로 문자열은 뺀다. 묶음 형식은 README.md·schema/rules.schema.json·osm.schema.json.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

MONTH = re.compile(r'^\d{4}-\d{2}$')
COMMIT = re.compile(r'^[0-9a-f]{7,40}$')
SECRET_KEY = re.compile(r'(api[_-]?key|token|secret|passw|credential|authorization)', re.I)
LOCAL_PATH = re.compile(r'(^~|/Users/|/home/|[A-Za-z]:\\)')
REPORT_TOTALS = re.compile(r'대상\s*(\d+)곳,\s*후보\s*([\d,]+)행\s*\(audit\s*([\d,]+)행,\s*사이트 첫 화면이라 뺀 행\s*([\d,]+)\)')
CONFIG_FILES = ('brands', 'categories', 'keywords', 'osm_query', 'output', 'retailer_rules', 's0_input', 'search_terms',
                'search_urls', 'targets')
TERM_COLUMNS = ['excel_row', 'country', 'retailer', 'category', 'english', 'keyword', 'excluded', 'ey_proposal', 'source_note']


class RulesExportError(ValueError):
    pass


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load(config_dir: Path, name: str) -> dict:
    path = config_dir / f'{name}.json'
    if not path.is_file():
        raise RulesExportError(f'missing config file: {path.name}')
    return json.loads(path.read_text(encoding='utf-8'))


def _split_note(mapping: dict) -> tuple[str | None, dict]:
    """Separate ``_…`` comment strings (joined as the note) from the real entries of a map-like dict."""
    notes = [str(v) for k, v in mapping.items() if k.startswith('_') and k != '_source' and isinstance(v, str)]
    rest = {k: v for k, v in mapping.items() if not k.startswith('_')}
    return (' / '.join(notes) or None), rest


def _norm(value):
    """Recursively turn ``_…`` comment keys into one ``note`` string; every other value stays as written."""
    if isinstance(value, dict):
        note, rest = _split_note(value)
        out = {k: _norm(v) for k, v in rest.items()}
        if note and 'note' not in out:
            out['note'] = note
        return out
    if isinstance(value, list):
        return [_norm(v) for v in value]
    return value


def _scrub(value):
    """Drop credential-like keys and machine-local path strings anywhere in the snapshot."""
    if isinstance(value, dict):
        return {k: _scrub(v) for k, v in value.items() if not SECRET_KEY.search(k)
                and not (isinstance(v, str) and LOCAL_PATH.search(v))}
    if isinstance(value, list):
        return [_scrub(v) for v in value if not (isinstance(v, str) and LOCAL_PATH.search(v))]
    return value


def _compact(value):
    """Remove None and empty-string values so optional fields are simply absent."""
    if isinstance(value, dict):
        return {k: _compact(v) for k, v in value.items() if v is not None and v != ''}
    if isinstance(value, list):
        return [_compact(v) for v in value]
    return value


def _source(config_dir: Path, month: str, analysis_commit: str, data: dict) -> dict:
    excel = None
    for name in ('targets', 'brands', 'keywords', 'search_terms'):
        meta = data[name].get('_source')
        if meta and meta.get('excel'):
            excel = {'file': Path(meta['excel']).name, 'sha256': meta.get('sha256')}
            break
    if excel is None:
        raise RulesExportError('no _source.excel in targets/brands/keywords/search_terms')
    files = [{'name': f'{n}.json', 'sha256': _sha256(config_dir / f'{n}.json')} for n in CONFIG_FILES]
    return {'month': month, 'excel': excel, 'analysis_commit': analysis_commit, 'config_files': files}


def _targets(data: dict) -> list[dict]:
    search_urls = data['search_urls'].get('retailers', {})
    out = []
    for t in data['targets']['targets']:
        method = t.get('search_method')
        if method is None and t.get('flow') != 'OSM':
            method = (search_urls.get(f"{t['country']}|{t['retailer']}", {}).get('pagination') or {}).get('kind')
        out.append({'country': t['country'], 'retailer': t['retailer'], 'flow': t['flow'], 'search_method': method,
                    'sheet_retailer': t.get('sheet_retailer'), 'region': t.get('region'), 'subsidiary': t.get('subsidiary')})
    return out


def _brands(data: dict) -> dict:
    s0, rules = data['s0_input'], data['retailer_rules']['common']
    note, overrides = _split_note(s0.get('brand_overrides', {}))
    arabic_note, arabic = _split_note(rules.get('arabic_brand_patterns', {}))
    prefix = _norm(rules.get('osm_brand_prefix', {}))
    lead_note, lead = _split_note(rules.get('name_lead_brand', {}))
    return {
        'by_country': data['brands']['brands'],
        'overrides': {'note': note, 'by_country': overrides},
        'category_fallback': data['brands'].get('category_fallback') or s0.get('category_fallback') or {},
        'matching': {
            'arabic_patterns': {'note': arabic_note, 'patterns': arabic},
            'osm_brand_prefix': {'note': prefix.get('note'), 'retailers': prefix.get('retailers', []), 'pattern': prefix.get('pattern')},
            'name_lead_brand': {'note': lead_note, 'by_retailer': lead},
        },
    }


def _categories(data: dict) -> dict:
    c, rules, final = data['categories'], data['retailer_rules'], data['retailer_rules']['final']
    common = rules['common']
    codes_note, codes = _split_note(c.get('retailer_name_codes', {}))
    osm_neg = _norm(c.get('osm_negative', {}))
    by_lang = _norm(c.get('part_suspect_by_language', {}))
    lang_note = by_lang.pop('note', None)
    return {
        'note': _split_note(c)[0],
        'search_category_map': c.get('search_category_map', {}),
        'head_words': c.get('head_words'),
        'positive': c.get('positive', {}),
        'negative': [{'name': n.get('name'), 'pattern': n.get('pattern')} for n in c.get('negative', [])],
        'dishwasher': {'div': common.get('dishwasher_div'), 'countries': common.get('dishwasher_countries', []),
                       'reason': common.get('dishwasher_reason')},
        'freezer': {'note': c.get('freezer_note'), 'head': c.get('freezer_head'),
                    'combo_search': c.get('freezer_combo_search'), 'combo_osm': c.get('freezer_combo_osm')},
        'no_category_note': c.get('no_category_note'),
        'part_suspect': {'memo': c.get('part_suspect_memo'), 'pattern': c.get('part_suspect'), 'note': lang_note,
                         'by_language': [{'language': k, 'countries': v.get('countries', []), 'words': v.get('words')}
                                         for k, v in by_lang.items()]},
        'retailer_name_codes': {'note': codes_note,
                                'by_retailer': {r: [_norm(x) for x in items] for r, items in codes.items()}},
        'url_categories': [_norm(x) for x in rules.get('url_categories', [])],
        'osm_negative': {'note': osm_neg.get('note'), 'names': osm_neg.get('names', [])},
        'by_product_name': _norm(final.get('category_by_name', {})),
    }


def _keywords(data: dict) -> dict:
    return {'by_country': {c: [{'type': k.get('type'), 'keyword': k.get('keyword')} for k in items]
                           for c, items in data['keywords']['keywords'].items()},
            'url_exclusions': [_norm(x) for x in data['retailer_rules'].get('url_exclusions', [])],
            'url_notes': [_norm(x) for x in data['retailer_rules'].get('url_notes', [])]}


def _pages(data: dict) -> dict:
    rules = data['retailer_rules']
    ps = _norm(rules['common'].get('page_status', {}))
    final = rules['final']
    markers_note, markers = _split_note(rules['common'].get('page_status', {}).get('retailer_markers', {}))
    return {
        'note': ps.get('note'),
        'status': {k: ps.get(k) for k in ('not_found_codes', 'not_found_title', 'permanent_code', 'permanent_pattern',
                                          'permanent_status', 'block_pattern', 'block_max_size', 'browser_required',
                                          'shell_patterns', 'block_max_size_by_retailer')},
        'retailer_markers': {'note': markers_note, 'by_retailer': _norm(markers)},
        'outcomes': {
            'page_outcomes': _norm(final.get('page_outcomes', [])),
            'seller_before_status': final.get('seller_before_status', []),
            'not_found_url': final.get('not_found_url'),
            'not_found_status': final.get('not_found_status'),
            'block_status': final.get('block_status'),
            'block_as_missing_retailers': final.get('block_as_missing_retailers', []),
            'block_as_missing_methods': final.get('block_as_missing_methods', []),
            'no_page_memo': final.get('no_page_memo'),
        },
    }


def _sellers(data: dict) -> dict:
    rules = data['retailer_rules']
    s, final = rules['sellers'], rules['final']
    texts = {(t['country'], t['retailer']): t['text'] for t in rules.get('page_rule_text', [])}
    names = s.get('names', {})
    by_retailer = []
    for key, function in s['functions'].items():
        country, retailer = key.split('|', 1)
        by_retailer.append({'country': country, 'retailer': retailer, 'display_name': names.get(retailer),
                            'function': function, 'page_rule_text': texts.get((country, retailer))})
    skip = {'functions', 'names', 'title_refurb', 'no_function_evidence'}
    settings = []
    for key, value in s.items():
        if key.startswith('_') or key in skip:
            continue
        settings.append(_compact({'name': key, 'note': s.get(f'_{key}') if isinstance(s.get(f'_{key}'), str) else None,
                                  'value': _norm(value)}))
    return {
        'note': s.get('_설명'),
        'by_retailer': by_retailer,
        'no_function_evidence': s.get('no_function_evidence'),
        'title_refurb': s.get('title_refurb', []),
        'function_settings': settings,
        'excluded_seller_types': final.get('excluded_seller_types', {}),
        'include_exceptions': _norm(final.get('include_exceptions', [])),
        'unknown_seller_outcomes': _norm(final.get('unknown_seller_outcomes', [])),
        'unknown_seller_memo': final.get('unknown_seller_memo'),
        'accessory_category': {'by_retailer': final.get('accessory_category', {}), 'reason': final.get('accessory_reason')},
        'category_exclusions': _norm(final.get('category_exclusions', [])),
    }


def _dedupe(data: dict) -> dict:
    d = data['retailer_rules']['final'].get('dedupe', {})
    tail_note, tail = _split_note(d.get('tail_pattern', {}))
    return {'amazon_pattern': d.get('amazon_pattern'), 'drop_params': d.get('drop_params', {}),
            'tail_pattern': {'note': tail_note, 'by_retailer': tail}, 'page_id': d.get('page_id', {}),
            'reasons': d.get('reasons', {})}


def _search(data: dict) -> dict:
    su, terms = data['search_urls'], data['search_terms']
    retailers = []
    for key, v in su.get('retailers', {}).items():
        retailers.append({'key': key, 'country': v.get('country'), 'retailer': v.get('retailer'),
                          'method': (v.get('pagination') or {}).get('kind'), 'query_encoding': v.get('query_encoding')})
    methods: dict[str, int] = {}
    for r in retailers:
        methods[r['method'] or 'unknown'] = methods.get(r['method'] or 'unknown', 0) + 1
    return {'card_limit': su.get('card_limit'), 'retailers': retailers, 'method_counts': methods,
            'term_count': len(terms.get('terms', [])), 'excluded_term_count': len(terms.get('excluded', [])),
            'terms': [_term(t) for t in terms.get('terms', [])],
            'excluded_terms': [_term(t) for t in terms.get('excluded', [])]}


TERM_FIELDS = ('excel_row', 'country', 'retailer', 'category', 'english', 'keyword', 'ey_proposal', 'source_note')


def _term(t: dict) -> dict:
    return {k: t.get(k) for k in TERM_FIELDS}


def parse_osm_report(path: Path) -> dict:
    text = Path(path).read_text(encoding='utf-8')
    head = REPORT_TOTALS.search(text)
    if not head:
        raise RulesExportError('osm_date_report.md: totals line not found')
    count, candidates, audit, home = (int(x.replace(',', '')) for x in head.groups())
    rows = []
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip('|').split('|')]
        if len(cells) != 8 or not line.lstrip().startswith('|') or not re.fullmatch(r'-?\d+', cells[4]):
            continue
        rows.append({'country': cells[0], 'retailer': cells[1], 'requested_date': cells[2], 'selected_date': cells[3],
                     'lag_days': int(cells[4]), 'reason': cells[5], 'audit_rows': int(cells[6]),
                     'candidate_rows': int(cells[7])})
    if len(rows) != count:
        raise RulesExportError(f'osm_date_report.md: header says {count} retailers, table has {len(rows)}')
    if sum(r['audit_rows'] for r in rows) != audit or sum(r['candidate_rows'] for r in rows) != candidates:
        raise RulesExportError('osm_date_report.md: table rows do not add up to the header totals')
    out = {'audit_rows': audit, 'candidate_rows': candidates, 'home_rows': home, 'dropped_rows': audit - candidates - home,
           'retailers': rows}
    brands = parse_osm_brand_section(text)
    if brands:
        for key, total in (('audit_rows', audit), ('dropped_rows', out['dropped_rows']), ('home_rows', home), ('candidate_rows', candidates)):
            if sum(numbers[key] for numbers in brands.values()) != total:
                raise RulesExportError(f'osm_date_report.md: brand rows do not add up to the totals ({key})')
        out['brands'] = brands
    return out


BRAND_SECTION = '## 브랜드 구분별 행 수'
BRAND_LABELS = {'LG': 'lg', '경쟁사': 'competitor', '브랜드 미확인': 'unknown'}


def parse_osm_brand_section(text: str) -> dict | None:
    """S1a가 audit에서 센 브랜드 구분별 행 수(2026-12-03부터). 없으면 None(이전 보고)."""
    if BRAND_SECTION not in text:
        return None
    out = {}
    for line in text.split(BRAND_SECTION, 1)[1].splitlines():
        cells = [c.strip() for c in line.strip().strip('|').split('|')]
        if len(cells) == 5 and cells[0] in BRAND_LABELS:
            out[BRAND_LABELS[cells[0]]] = dict(zip(('audit_rows', 'dropped_rows', 'home_rows', 'candidate_rows'), (int(c.replace(',', '')) for c in cells[1:])))
    if sorted(out) != sorted(BRAND_LABELS.values()):
        raise RulesExportError(f'osm_date_report.md: {BRAND_SECTION} needs rows for LG, 경쟁사, 브랜드 미확인')
    return out


def _split_top(text: str) -> list[str]:
    parts, depth, quote, cur = [], 0, False, ''
    for ch in text:
        if ch == "'":
            quote = not quote
        elif not quote and ch == '(':
            depth += 1
        elif not quote and ch == ')':
            depth -= 1
        if ch == ',' and depth == 0 and not quote:
            parts.append(cur.strip())
            cur = ''
        else:
            cur += ch
    if cur.strip():
        parts.append(cur.strip())
    return parts


def _sql_one(sql: str, pattern: str, what: str, flags=0) -> re.Match:
    m = re.search(pattern, sql, flags)
    if not m:
        raise RulesExportError(f'osm_query.sql: {what} not found')
    return m


def parse_osm_sql(path: Path) -> dict:
    sql = Path(path).read_text(encoding='utf-8')
    window = _sql_one(sql, r"DATE_SUB\(DATE '(\d{4}-\d{2}-\d{2})',\s*INTERVAL (\d+) DAY\)", 'DATE_SUB window')
    pct = _sql_one(sql, r'FLOOR\(\(OBSERVED_DAYS-1\)\*([0-9.]+)\)\+1', 'baseline percentile')
    cond = _sql_one(sql, r'OBSERVED_DAYS>=(\d+)\s+AND\s+\w+\.URL_COUNT>=\w+\.BASELINE_URLS\*([0-9.]+)', 'eligible-date condition')
    sources = [{'type': m.group(1), 'priority': int(m.group(2)), 'table': m.group(3)}
               for m in re.finditer(r"(?s)'(\w+)' SOURCE_TYPE,(\d+) SOURCE_PRIORITY\s+FROM `([^`]+)`", sql)]
    # SALE_RK is written as 'SALE_RK' SOURCE_TYPE,1 ...; BANR_VSBLT as a bare tuple value 'BANR_VSBLT',2 before FROM
    if not any(x['type'] == 'BANR_VSBLT' for x in sources):
        for m in re.finditer(r"'(BANR_VSBLT)',(\d+)\s+FROM `([^`]+)`", sql):
            sources.append({'type': m.group(1), 'priority': int(m.group(2)), 'table': m.group(3)})
    sources = [{'type': x['type'], 'priority': x['priority'], 'table': x['table']} for x in sources]
    if len(sources) < 2:
        raise RulesExportError('osm_query.sql: source tables not found')
    sources.sort(key=lambda x: x['priority'])
    detail = _sql_one(sql, r'FROM `([^`]+TRPURC_OSM_PRODUCT_DAILY_L)`', 'detail table')
    ranked = _sql_one(sql, r'url_ranked AS \(\s*SELECT \*,ROW_NUMBER\(\) OVER\(PARTITION BY ([\w,]+)\s+ORDER BY (.+?)\) URL_RANK', 'url_ranked window', re.S)
    excluded = _sql_one(sql, r"CONCAT\(d\.CNTRY,'\|',d\.RTLR_NAME,'\|',d\.DIV\) NOT IN \(([^)]*)\)", 'date-excluded divisions')
    return {'window_days': int(window.group(2)) + 1, 'baseline_percentile': float(pct.group(1)),
            'min_ratio': float(cond.group(2)), 'min_observed_days': int(cond.group(1)),
            'requested_date': window.group(1), 'sources': sources, 'detail_table': detail.group(1),
            'url_partition': ranked.group(1).split(','), 'url_order': _split_top(ranked.group(2)),
            'date_excluded_divs': re.findall(r"'([^']*)'", excluded.group(1))}


def _osm(data: dict, report: Path | None, sql: Path | None = None) -> dict:
    q = data['osm_query']
    cand = _norm(q.get('candidates', {}))
    fixed_note, fixed = _split_note(q.get('fixed_dates', {}))
    out = {
        'params': q.get('params', {}),
        'add_missing_divs': {'note': q.get('_제품군 추가'), 'map': q.get('add_missing_divs', {})},
        'div_to_brand_category': q.get('div_to_brand_category', {}),
        'brand_note': q.get('_브랜드'),
        'fixed_dates': {'note': fixed_note, 'by_retailer': fixed},
        'candidates': {'note': cand.get('note'), 'keep_status': cand.get('keep_status'),
                       'home_url_pattern': cand.get('home_url_pattern'), 'crawl_url_rules': cand.get('crawl_url_rules', []),
                       'crawl_note': q.get('candidates', {}).get('_꼬리 떼기')},
        'report': None,
    }
    if report is not None:
        out['report'] = parse_osm_report(report)
    if sql is not None:
        out['selection'] = parse_osm_sql(sql)
    return out


def build(config_dir, *, month: str, analysis_commit: str, osm_report, osm_sql, manual_corrections) -> tuple[dict, dict, list[dict]]:
    """(rules.json, osm.json, terms.csv 행). manual_corrections는 manual_fix.summary() 목록(id, title, detail, rows, basis)."""
    if not MONTH.match(month):
        raise RulesExportError(f'month must be YYYY-MM: {month}')
    if not COMMIT.match(analysis_commit):
        raise RulesExportError(f'analysis commit must be a hex sha: {analysis_commit}')
    config_dir = Path(config_dir)
    data = {n: _load(config_dir, n) for n in CONFIG_FILES}
    search = _search(data)
    terms = [{**term, 'excluded': 'false'} for term in search.pop('terms')] + [{**term, 'excluded': 'true'} for term in search.pop('excluded_terms')]
    rules = {
        'schema_version': 1,
        'month': month,
        'source': _source(config_dir, month, analysis_commit, data),
        'targets': _targets(data),
        'brands': _brands(data),
        'categories': _categories(data),
        'keywords': _keywords(data),
        'pages': _pages(data),
        'sellers': _sellers(data),
        'dedupe': _dedupe(data),
        'search': search,
        'osm': _osm(data, None, None),
        'manual_corrections': list(manual_corrections),
    }
    rules = _compact(_scrub(rules))
    rules['osm'].pop('report', None)
    report = parse_osm_report(Path(osm_report))
    osm = {'schema_version': 1, 'month': month, 'selection': parse_osm_sql(Path(osm_sql)), 'retailers': report['retailers'],
           'counts': {'query_rows': report['audit_rows'], 'same_url_excluded': report['dropped_rows'], 'home_excluded': report['home_rows'],
                      'candidate_rows': report['candidate_rows']}}
    if report.get('brands'):
        osm['counts_by_brand'] = {group: {'query_rows': n['audit_rows'], 'same_url_excluded': n['dropped_rows'], 'home_excluded': n['home_rows'],
                                          'candidate_rows': n['candidate_rows']} for group, n in report['brands'].items()}
    term_rows = [{name: '' if term.get(name) is None else str(term.get(name, '')) for name in TERM_COLUMNS} for term in terms]
    return rules, osm, term_rows
