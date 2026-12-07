#!/usr/bin/env python3
"""Alpha 安檢門（Alpha Security Gate）：送模擬之前，先抓出一定會失敗的表達式。

只用 Python 標準函式庫，離線執行：讀你自己匯出的欄位／運算子清單（catalog_export.py），
不呼叫 simulation API、不送任何東西給平台。

會擋（BLOCKED，送出去一定錯）：
  - 欄位在這個 region/universe/delay 不存在（打錯字、別區的欄位、已下架）
  - 運算子不在你帳號的 operators 清單
  - 運算子參數個數不對、括號不成對
  - VECTOR 欄位沒有先用 vec_*（例如 vec_avg）包起來
  - template 的 <佔位符> 沒有給值
只提醒（WARNING，不擋）：
  - gene 只是在換分組／中性化方式（產出彼此相關常常很高）
  - neutralization 屬 Power Pool 家族（產出不能走 Regular 繳交）
  - 你在 config 裡標記暫停模擬的 region

用法：
    # 一行一個表達式
    python gate.py my_alphas.txt --region USA --universe TOP3000 --delay 1 --catalog catalog/
    # GA template（template＋gene_pool）或 seeds 檔（JSON）
    python gate.py my_template.json --region EUR --universe TOP2500 --delay 1 --catalog catalog/
結束代碼：0＝沒有會擋的問題，1＝有，2＝無法判斷（例如沒有對應的 catalog）。
"""
import argparse
import json
import re
import sys
from pathlib import Path

GROUPING = {'market', 'sector', 'industry', 'subindustry', 'country', 'exchange', 'currency'}
CONSTANTS = {'true', 'false', 'nan', 'inf', 'null', 'none'}
# Power Pool 家族的 neutralization 會帶 PURE_POWER_POOL_THEME，不能走 Regular 繳交。
PP_NEUTRALIZATIONS = {'FAST', 'SLOW', 'SLOW_FAST', 'SLOW_AND_FAST', 'CROWDING', 'RAM',
                      'REVERSION_AND_MOMENTUM', 'STATISTICAL'}
IDENT = re.compile(r'\b[A-Za-z_][A-Za-z0-9_]*\b')
PLACEHOLDER = re.compile(r'<([A-Za-z0-9_]+)>')
PYTHON = re.compile(r'@alpha\(|^\s*(def|import|from)\s', re.M)
MAX_EXPANSIONS = 5000
MAX_COMPOUND = 2000


def _load(path):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def _rows(data):
    if isinstance(data, list):
        return data
    if isinstance(data, dict) and isinstance(data.get('results'), list):
        return data['results']
    return list(data.values()) if isinstance(data, dict) else []


_CATALOG_CACHE = {}


def load_catalog(data_dir, region, universe, delay):
    """同一份清單只讀一次（一行一個表達式時，原本每行都重讀幾萬個欄位）。"""
    key = (str(data_dir), region, universe, delay)
    if key not in _CATALOG_CACHE:
        _CATALOG_CACHE[key] = _load_catalog(data_dir, region, universe, delay)
    return _CATALOG_CACHE[key]


def _load_catalog(data_dir, region, universe, delay):
    """Field ids, operator names and recently removed fields for one scope.
    Falls back to every synced universe of the region when the exact one is not tracked."""
    data_dir = Path(data_dir)
    exact = f'datafields_{region}_{universe}_{delay}d_latest'
    stems = [exact] if (data_dir / f'{exact}.ids').exists() or (data_dir / f'{exact}.json').exists() else \
        sorted({p.stem for p in data_dir.glob(f'datafields_{region}_*_{delay}d_latest.*') if p.suffix in ('.ids', '.json')})
    fields = set()
    for stem in stems:
        ids = data_dir / f'{stem}.ids'
        if ids.exists():
            fields |= set(ids.read_text(encoding='utf-8').split())
        else:
            fields |= {r.get('id') for r in _rows(_load(data_dir / f'{stem}.json')) if isinstance(r, dict)}
    op_rows = [r for r in _rows(_load(data_dir / 'operators.json')) if isinstance(r, dict)]
    ops = {r.get('name') for r in op_rows}
    # 參數數量來源：operators.json 每個 operator 的 definition 字串（例如 "ts_zscore(x, d)"）；
    # 沒有 definition 或解析不出來的 operator 不檢查參數數（不猜）。
    arity = {}
    for r in op_rows:
        parsed = parse_arity(r.get('definition'), r.get('name'))
        if parsed:
            arity[r['name']] = parsed
    removed = {}
    changes = data_dir / '.catalog-changes.jsonl'
    if changes.exists():
        for line in changes.read_text(encoding='utf-8').splitlines():
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if entry.get('scope', '').startswith(f'datafields_{region}_'):
                for name in entry.get('removed', []):
                    removed[name] = entry.get('at', '')[:10]
                for name in entry.get('added', []):
                    removed.pop(name, None)
    # VECTOR fields (per the synced JSON) must be reduced with a vec_* operator before anything else.
    # v1.1：同時記下每個欄位的型別（MATRIX／VECTOR／GROUP）和所屬 dataset，給結構檢查與 dataset 筆記用。
    vectors, ftype, fdataset = set(), {}, {}
    for stem in stems:
        for r in _rows(_load(data_dir / f'{stem}.json')) if (data_dir / f'{stem}.json').exists() else []:
            if not (isinstance(r, dict) and r.get('id')):
                continue
            t = str(r.get('type') or '').upper()
            ftype[r['id']] = t
            ds = r.get('dataset')
            fdataset[r['id']] = ds.get('id') if isinstance(ds, dict) else ds
            if t == 'VECTOR':
                vectors.add(r['id'])
    params = {r['name']: parse_params(r.get('definition'), r.get('name')) for r in op_rows if r.get('name')}
    return {'fields': fields, 'ops': ops, 'removed': removed, 'sources': stems,
            'exact_universe': stems == [exact], 'vectors': vectors, 'arity': arity,
            'ftype': ftype, 'fdataset': fdataset, 'params': params}


def parse_params(definition, name=None):
    """definition `group_rank(x, group)`／`ts_backfill(x,lookback = d, k=1)` → 每個位置參數的「角色」：
    'd'＝回看天數、'group'＝分組，其他回 None。解析不出來回 []（不檢查，不猜）。"""
    if not isinstance(definition, str):
        return []
    m = re.match(r'\s*([A-Za-z_][A-Za-z0-9_]*)\s*\(([^)]*)\)', definition)
    if not m or (name and m.group(1) != name):
        return []
    roles = []
    for part in m.group(2).split(','):
        part = part.strip()
        if not part or part.startswith('..'):
            break
        key, _, val = part.partition('=')
        token = (val or key).strip().lower()
        roles.append('d' if token == 'd' else 'group' if token == 'group' else None)
    return roles


def call_args(expr):
    """[(operator, [位置參數字串...])]，含巢狀呼叫；keyword 參數（x=…）略過。"""
    text = re.sub(r'"[^"]*"|\'[^\']*\'', ' ', expr)
    out = []
    for m in re.finditer(r'\b([A-Za-z_][A-Za-z0-9_]*)\s*\(', text):
        depth, cur, args = 1, '', []
        for ch in text[m.end():]:
            if ch == '(':
                depth += 1
            elif ch == ')':
                depth -= 1
                if depth == 0:
                    break
            if depth == 1 and ch == ',':
                args.append(cur.strip())
                cur = ''
            else:
                cur += ch
        if depth == 0:
            if cur.strip():
                args.append(cur.strip())
            out.append((m.group(1), args))
    return out


def positional(args):
    """去掉 keyword 參數（x=…），只留位置參數。"""
    return [a for a in args if not re.match(r'^[A-Za-z_]\w*\s*=(?!=)', a)]


# ── v1.1：同步作者正式系統 11/25～12/01 新增的規則 ─────────────────────────────
# GLB 運算太重會回「took too much resource」整批白跑（2026-11-17 實測；12/01 一批 127 支出錯）。
# GBR 不套用：12/01 GBR 成功跑完的 181 支全部用了 >120 的窗口，套用會錯擋好 alpha。可用 --config 改。
HEAVY_DEFAULT = {'regions': ['GLB'], 'max_window': 120, 'max_legs': 4, 'banned_ops': ['ts_regression']}
WINDOW_OPS = re.compile(r'^(ts_[A-Za-z0-9_]*|av_diff)$')
PP_EXEMPT_OPS = {'ts_backfill', 'group_backfill'}
PP_MAX_OPS, PP_MAX_FIELDS = 8, 3


def heavy_region_problems(exprs, region, heavy=None):
    """設定的重運算區（預設 GLB）：禁用運算子、ts 窗口上限、腿數（不同資料欄位）上限 → BLOCKED。"""
    h = heavy or HEAVY_DEFAULT
    region = str(region or '').upper()
    if region not in [r.upper() for r in h.get('regions', [])]:
        return []
    banned, windows, legs = set(), {}, 0
    for expr in exprs:
        if PLACEHOLDER.search(expr):
            continue
        for op, args in call_args(expr):
            if op in h.get('banned_ops', []):
                banned.add(op)
            if WINDOW_OPS.match(op):
                for arg in args[1:]:
                    m = re.fullmatch(r'(?:[A-Za-z_][A-Za-z0-9_]*\s*=\s*)?(\d+)', arg)
                    if m and int(m.group(1)) > h['max_window']:
                        windows[op] = max(windows.get(op, 0), int(m.group(1)))
        legs = max(legs, len(analyse(expr)[1]))
    out = []
    for op in sorted(banned):
        out.append({'kind': 'heavy_region_op', 'name': op,
                    'detail': f'{region} 用 {op} 運算太重，平台常回「took too much resource」整批白跑；{region} 不要用 {op}'})
    for op, w in sorted(windows.items()):
        out.append({'kind': 'heavy_region_window', 'name': op,
                    'detail': f"{region} 的 {op} 窗口用到 {w} 天，上限 {h['max_window']}；窗口太長會運算太重而出錯"})
    if legs > h['max_legs']:
        out.append({'kind': 'heavy_region_legs', 'name': f'{legs} 條腿',
                    'detail': f"{region} 一支 alpha 用了 {legs} 個不同資料欄位，上限 {h['max_legs']}；腿太多會運算太重而出錯"})
    return out


def pp_shape(expr):
    """(operator 數, 資料欄位) 照 Power Pool 的算法：每個呼叫和 +-*/ 都算、重複也算；ts_backfill／group_backfill 不算。"""
    text = re.sub(r'/\*.*?\*/', ' ', expr, flags=re.S)
    text = re.sub(r'(#|//)[^\n]*', ' ', text)
    text = re.sub(r'"[^"]*"|\'[^\']*\'', ' ', text)
    calls = sum(1 for name, _ in call_arities(text) if name not in PP_EXEMPT_OPS)
    text = re.sub(r'(?<=\d)[eE]-', 'e', text)
    arithmetic = len(re.findall(r'[+*/]', text)) + len(re.findall(r'(?<=[\w)])\s*-', text))
    return calls + arithmetic, analyse(text)[1]


def pp_shape_warnings(exprs, setting):
    """ASI 或 Power Pool 家族 neutralization：超過 PP 上限（≤8 operator／≤3 欄位）、ASI 用 STATISTICAL 的提醒。只提醒。"""
    region = str(setting.get('region') or '').upper()
    neut = str(setting.get('neutralization') or '').upper()
    if region != 'ASI' and neut not in PP_NEUTRALIZATIONS:
        return []
    out = []
    shapes = [pp_shape(e) for e in exprs if not PLACEHOLDER.search(e)]
    if shapes:
        ops = max(s[0] for s in shapes)
        fields = max(len(s[1]) for s in shapes)
        if ops > PP_MAX_OPS or fields > PP_MAX_FIELDS:
            out.append(f'要走 Power Pool 的話超過上限：最多 {ops} 個 operator（上限 {PP_MAX_OPS}，ts_backfill／group_backfill 不算、'
                       f'重複也算、+-*/ 也算）、{fields} 個欄位（上限 {PP_MAX_FIELDS}）')
    if region == 'ASI' and neut == 'STATISTICAL':
        out.append('ASI 用 STATISTICAL 常讓 Robust Universe（子集要保留 ≥90% Sharpe 與 Returns）FAIL，官方手冊建議先用 SLOW 或 COUNTRY')
    return out


def note_field_problems(fields_used, catalog, notes):
    """dataset 筆記裡標了 block 的欄位 → BLOCKED（例如資料只有一年、Sharpe 會假高）；
    標了 warn 的 dataset，用到它任何欄位就提醒。筆記由 agent 依實際模擬結果寫，附依據。"""
    problems, warnings = [], []
    for field in sorted(fields_used):
        ds = catalog['fdataset'].get(field) or ''
        for it in (notes or {}).get(ds, []):
            if it.get('level') == 'block' and field in (it.get('fields') or []):
                problems.append({'kind': 'dataset_note_block', 'name': field,
                                 'detail': f"{it.get('note')}（{ds} 筆記；依據：{it.get('evidence', '')}）"})
    return problems, warnings


def structure_problems(expr, catalog, assigned=()):
    """v1.1 結構檢查（借用 12/01 Office Hour 給 Alpha Tailor 的建議：用運算子知識讓 expression 有正式結構）。
    只擋「一定錯」的：回看天數 d 放了欄位或小數／負數、group 參數放了一般數值欄位。
    變數（x = …）和其他呼叫的回傳值無法判斷型別，不擋。"""
    problems = []
    ftype = catalog.get('ftype', {})

    def is_group(a):
        """True＝一定是分組；False＝一定是數值；None＝看不出來（不擋）。"""
        a = a.strip()
        if a.lower() in GROUPING or ftype.get(a) == 'GROUP' or re.match(r'^(bucket|densify|group_[a-z_]*coalesce)\s*\(', a):
            return True
        if ftype.get(a) in ('MATRIX', 'VECTOR'):
            return False
        if a in var_kind:
            return var_kind[a]
        if re.match(r'^[A-Za-z_]\w*\s*\(', a) or re.search(r'[-+*/]', a):
            return False            # 其他運算的結果是數值
        return None

    # 變數型別：x = bucket(...)／subindustry → 分組；x = 其他運算 → 數值
    var_kind = {}
    for name, rhs in re.findall(r'\b([A-Za-z_]\w*)\s*=(?!=)\s*([^;]+)', expr):
        var_kind[name] = is_group(rhs)
    for op, args in call_args(expr):
        if op == 'densify' and args and is_group(args[0]) is False:
            problems.append({'kind': 'group_not_group_field', 'name': op,
                             'detail': f'densify 只收分組（subindustry、GROUP 型欄位或 bucket(...)），這裡放的 {args[0].strip()[:40]} 是數值；'
                                       '平台會回 Incompatible unit（expected Group）'})
        roles = catalog.get('params', {}).get(op) or []
        for role, arg in zip(roles, positional(args)):
            a = arg.strip()
            if role == 'd':
                if a in catalog['fields']:
                    problems.append({'kind': 'window_not_number', 'name': op,
                                     'detail': f'{op} 的回看天數放了欄位 {a}；這個位置要整數（例如 20）'})
                elif re.fullmatch(r'-?\d+\.\d+', a) or re.fullmatch(r'-\d+', a) or a == '0':
                    problems.append({'kind': 'window_not_number', 'name': op,
                                     'detail': f'{op} 的回看天數是 {a}；要正整數'})
            elif role == 'group':
                t = ftype.get(a)
                if t in ('MATRIX', 'VECTOR') and a not in assigned:
                    problems.append({'kind': 'group_not_group_field', 'name': op,
                                     'detail': f'{op} 的分組參數放了 {t} 欄位 {a}；要放分組（subindustry、sector…、'
                                               f'GROUP 型欄位，或用 bucket(rank({a}), …) 先切組）'})
                elif a in var_kind and var_kind[a] is False:
                    problems.append({'kind': 'group_not_group_field', 'name': op,
                                     'detail': f'{op} 的分組參數放了變數 {a}，但它是數值運算的結果；要放分組或 bucket(...)'})
    return problems


def suggest_fields(name, catalog, n=3):
    """欄位不存在時，從清單找最像的：同一個前綴（多半是同 dataset）優先。給 agent 自動修正用。"""
    import difflib
    fields = catalog['fields']
    prefix = name.split('_')[0] + '_'
    same = [f for f in fields if f.startswith(prefix)]
    picks = difflib.get_close_matches(name, same, n=n, cutoff=0.6) if same else []
    if len(picks) < n:
        picks += [f for f in difflib.get_close_matches(name, fields, n=n, cutoff=0.75) if f not in picks]
    return picks[:n]


def load_notes(path):
    """dataset 筆記（借用 12/01 Office Hour 給 Alpha Tailor 的建議：資料清洗以 dataset 為單位記錄）。
    {"dataset_id": [{"note": "...", "evidence": "...", "added": "YYYY-MM-DD"}]}；沒有檔案就是空的。"""
    data = _load(path) if path else None
    return data if isinstance(data, dict) else {}


def parse_arity(definition, name=None):
    """(min_args, max_args or None=不限) from a definition like `rank(x, rate=2)`; None when it cannot tell.
    有 `=` 的參數是選填；`..`／`...` 代表可變長度。keyword 參數也算一個參數。"""
    if not isinstance(definition, str):
        return None
    m = re.match(r'\s*([A-Za-z_][A-Za-z0-9_]*)\s*\(', definition)
    if not m or (name and m.group(1) != name):
        return None
    depth, start, end = 1, m.end(), None
    for i in range(start, len(definition)):
        depth += {'(': 1, ')': -1}.get(definition[i], 0)
        if depth == 0:
            end = i
            break
    if end is None:
        return None
    required = optional = 0
    variadic = False
    for part in definition[start:end].split(','):
        part = part.strip()
        if not part:
            continue
        if part.startswith('..'):
            variadic = True
        elif '=' in part:
            optional += 1
        else:
            required += 1
    return required, None if variadic else required + optional


def call_arities(expr):
    """[(operator, argument count)] for every call in one expression (nested calls included)."""
    text = re.sub(r'/\*.*?\*/', ' ', expr, flags=re.S)
    text = re.sub(r'(#|//)[^\n]*', ' ', text)
    text = re.sub(r'"[^"]*"|\'[^\']*\'', ' ', text)
    out = []
    for m in re.finditer(r'\b([A-Za-z_][A-Za-z0-9_]*)\s*\(', text):
        depth, args, seen = 1, 0, False
        for ch in text[m.end():]:
            if ch == '(':
                depth += 1
            elif ch == ')':
                depth -= 1
                if depth == 0:
                    break
            if depth == 1 and ch == ',':
                args += 1
            elif not ch.isspace() and not (depth == 1 and ch == ')'):
                seen = True
        if depth == 0:
            out.append((m.group(1), args + 1 if seen else 0))
    return out


def arity_problems(expr, catalog):
    """Blocking problems for calls whose argument count the operator definition does not allow."""
    problems, done = [], set()
    depth = 0
    for ch in re.sub(r'"[^"]*"', ' ', expr):
        depth += {'(': 1, ')': -1}.get(ch, 0)
        if depth < 0:
            break
    if depth != 0:
        return [{'kind': 'unbalanced_parens', 'name': 'parentheses', 'detail': '括號不成對，送出去會是語法錯誤'}]
    for op, n in call_arities(expr):
        bounds = catalog.get('arity', {}).get(op)
        if not bounds or (op, n) in done:
            continue
        done.add((op, n))
        low, high = bounds
        if n < low or (high is not None and n > high):
            want = f'{low}' if high == low else (f'至少 {low}' if high is None else f'{low}–{high}')
            problems.append({'kind': 'wrong_arity', 'name': op,
                             'detail': f'{op} 收 {want} 個參數，表達式給了 {n} 個'})
    return problems


def _pool(template):
    pool = {}
    raw = template.get('gene_pool')
    for key, values in (raw.items() if isinstance(raw, dict) else []):
        values = [str(v) for v in (values if isinstance(values, list) else [values])]
        if values:
            pool[key if key.startswith('<') else f'<{key}>'] = values
    return pool


def _seeds(template):
    return [s.get('expression') for s in template.get('seeds') or []
            if isinstance(s, dict) and isinstance(s.get('expression'), str)]


def expressions(template, notes=None):
    """Filled-in expressions that put every gene-pool value in its real position at least once.
    Gene values are often fragments (`group_<norm>` + `zscore`, `<outer_op>` + `rank`), so they can only
    be checked after substitution. Other placeholders take their first value. Seed files keep their
    expressions in seeds[].expression instead."""
    text = template.get('template')
    if not isinstance(text, str):
        return _seeds(template)
    pool = _pool(template)

    def fill(expr, chosen):
        for _ in range(3):  # gene values may themselves contain placeholders
            for key, values in pool.items():
                expr = expr.replace(key, chosen.get(key, values[0]))
        return expr

    out = [fill(text, {})]
    for key, values in pool.items():
        for value in values[1:]:
            out.append(fill(text, {key: value}))
            if len(out) >= MAX_EXPANSIONS:
                if notes is not None:
                    notes.append(f'gene 組合超過 {MAX_EXPANSIONS} 個，只檢查了前面部分')
                return out + _seeds(template)
    return out + _seeds(template)


def compound_names(template):
    """Identifiers built from two or more placeholders (`anl14_<stat>_<field>_<period>`): every combination."""
    text, pool = template.get('template'), _pool(template)
    if not isinstance(text, str):
        return set()
    names = set()
    for token in re.findall(r'[A-Za-z0-9_]*(?:<[A-Za-z0-9_]+>[A-Za-z0-9_]*){2,}', text):
        parts = [token]
        for key in PLACEHOLDER.findall(token):
            values = pool.get(f'<{key}>')
            if not values:
                break
            parts = [p.replace(f'<{key}>', v, 1) for p in parts for v in values][:MAX_COMPOUND]
        names |= {p for p in parts if '<' not in p}
    return names


def analyse(expr):
    """Return (operators called, candidate field names) for one filled-in FastExpr expression."""
    text = re.sub(r'/\*.*?\*/', ' ', expr, flags=re.S)      # comments
    text = re.sub(r'(#|//)[^\n]*', ' ', text)
    text = re.sub(r'"[^"]*"|\'[^\']*\'', ' ', text)         # string literals
    calls = set(re.findall(r'\b([A-Za-z_][A-Za-z0-9_]*)\s*\(', text))
    # Assigned variables and keyword arguments (`x = ...`, `rate=3`, `filter=true`) are not fields.
    assigned = set(re.findall(r'\b([A-Za-z_][A-Za-z0-9_]*)\s*=(?!=)', text))
    names = set(IDENT.findall(text)) - calls - assigned
    fields = {n for n in names if n.lower() not in CONSTANTS and n.lower() not in GROUPING}
    return calls, fields


def neutralization_genes(template):
    """Gene-pool keys whose values are groupings or neutralization modes (the GA would vary only the neutralization)."""
    modes = GROUPING | {n.lower() for n in PP_NEUTRALIZATIONS} | {'none', 'statistical'}
    return sorted(key for key, values in _pool(template).items()
                  if len(values) >= 2 and all(v.strip().lower() in modes for v in values))


def vector_misuse(expr, vector_fields):
    """VECTOR fields that appear at least once without being the first argument of a vec_* call."""
    bad = set()
    for field in vector_fields:
        used = len(re.findall(rf'\b{re.escape(field)}\b', expr))
        wrapped = len(re.findall(rf'\bvec_[A-Za-z0-9_]*\(\s*{re.escape(field)}\b', expr))
        if used > wrapped:
            bad.add(field)
    return bad


def _result(ok, problems, warnings, fields=0, ops=0, catalog=()):
    return {'ok': ok, 'problems': problems, 'warnings': warnings,
            'checked': {'fields': fields, 'operators': ops, 'catalog': list(catalog)}}




def check(template, setting, data_dir, halted=None, notes=None, heavy=None):
    """template：{'template': ..., 'gene_pool': {...}} 或 {'seeds': [{'expression': ...}]}。
    setting：{'region','universe','delay','neutralization'}。回 {'ok': True/False/None, 'problems', 'warnings', 'checked'}。"""
    region, universe = setting.get('region'), setting.get('universe')
    delay = setting.get('delay', 1)
    problems, warnings = [], []
    text = template.get('template')
    if isinstance(text, str) and PYTHON.search(text):
        return _result(None, [], ['Python template（@alpha），目前只檢查 FastExpr'])
    catalog = load_catalog(data_dir, region, universe, delay)
    if not catalog['sources'] or not catalog['ops']:
        heavy_p = heavy_region_problems(expressions(template), region, heavy)   # 重運算規則不需要清單，照樣擋
        return _result(False if heavy_p else None, heavy_p,
                       [f'catalog 資料夾沒有 {region}/{universe}/D{delay} 的欄位清單或 operators.json，'
                        '先跑 catalog_export.py'], catalog=catalog['sources'])
    ops_used, fields_used, unfilled, bare_vectors = set(), set(), set(), set()
    arity_seen = {}
    for expr in expressions(template, warnings):
        unfilled |= set(PLACEHOLDER.findall(expr))
        if not PLACEHOLDER.search(expr):
            for p in arity_problems(expr, catalog):
                arity_seen.setdefault((p['name'], p['detail']), p)
            assigned = set(re.findall(r'\b([A-Za-z_][A-Za-z0-9_]*)\s*=(?!=)', expr))
            for p in structure_problems(expr, catalog, assigned):
                arity_seen.setdefault((p['name'], p['detail']), p)
        calls, fields = analyse(PLACEHOLDER.sub(' ', expr))
        ops_used |= calls
        fields_used |= fields
        bare_vectors |= vector_misuse(expr, fields & catalog['vectors'])
    fields_used |= compound_names(template)
    if not ops_used and not fields_used and not unfilled:
        return _result(None, [], warnings + ['找不到可檢查的表達式'], catalog=catalog['sources'])
    for name in sorted(unfilled):
        problems.append({'kind': 'unfilled_placeholder', 'name': f'<{name}>',
                         'detail': 'gene pool 沒有提供值，送出去會是字面上的 <…>'})
    for op in sorted(ops_used - catalog['ops']):
        problems.append({'kind': 'unknown_operator', 'name': op, 'detail': '你帳號的 operators 清單沒有這個 operator'})
    for field in sorted(fields_used - catalog['fields']):
        if field in catalog['removed']:
            problems.append({'kind': 'removed_field', 'name': field, 'detail': f"{catalog['removed'][field]} 匯出時記錄為下架"})
        elif catalog['exact_universe']:
            sug = suggest_fields(field, catalog)
            problems.append({'kind': 'missing_field', 'name': field, 'suggest': sug,
                             'detail': f'{region}/{universe}/D{delay} 沒有這個欄位'
                                       + (f"；最像的是：{'、'.join(sug)}" if sug else '')})
        else:
            warnings.append(f'{field}：同 region 已匯出的 universe 都沒有（{universe} 沒匯出，無法確定）')
    problems.extend(arity_seen.values())
    note_p, note_w = note_field_problems(fields_used, catalog, notes)
    problems.extend(note_p)
    warnings.extend(note_w)
    problems.extend(heavy_region_problems(expressions(template), region, heavy))
    warnings.extend(pp_shape_warnings(expressions(template), setting))
    if not catalog['exact_universe']:
        warnings.append(f"{region}/{universe} 沒有匯出，改用 {', '.join(catalog['sources'])} 檢查")
    for field in sorted(bare_vectors):
        problems.append({'kind': 'vector_without_vec_op', 'name': field,
                         'detail': 'VECTOR 欄位沒有先用 vec_* operator（例如 vec_avg）包起來，模擬會直接報錯'})
    for key in neutralization_genes(template):
        warnings.append(f'gene {key} 只是在換分組／neutralization：同一訊號只差中性化方式，產出彼此相關常常很高。'
                        '建議分組固定，gene 放在訊號、窗口、運算子上')
    if halted and str(region or '').upper() in halted:
        warnings.append(f'{region}：{halted[str(region).upper()]}')
    neut = str(setting.get('neutralization') or '').upper()
    if neut in PP_NEUTRALIZATIONS:
        warnings.append(f'neutralization={neut} 屬 Power Pool 家族：產出會帶 PURE_POWER_POOL_THEME，不能走 Regular 繳交')
    result = _result(not problems, problems, warnings, len(fields_used), len(ops_used), catalog['sources'])
    # dataset 筆記：這次用到的欄位屬於哪些 dataset，筆記裡記過的處理方式一起列出來（只提醒、不擋）
    used_ds = sorted({catalog['fdataset'][f] for f in fields_used if catalog['fdataset'].get(f)})
    result['datasets'] = used_ds
    result['dataset_notes'] = {ds: notes[ds] for ds in used_ds if notes and notes.get(ds)}
    return result


def check_lines(lines, setting, data_dir, halted=None, notes=None, heavy=None):
    """一行一個表達式：逐行檢查，回 [(行號, 表達式, 結果)]。"""
    out = []
    for no, line in enumerate(lines, 1):
        expr = line.strip()
        if not expr or expr.startswith('#'):
            continue
        out.append((no, expr, check({"seeds": [{"expression": expr}]}, setting, data_dir, halted, notes, heavy)))
    return out


def _print(r):
    for p in r['problems']:
        print(f"  ✗ {p['kind']} {p['name']}：{p['detail']}")
    for w in r['warnings']:
        print(f'  ! {w}')
    for ds, items in (r.get('dataset_notes') or {}).items():
        for it in items:
            print(f"  📒 {ds}：{it.get('note')}" + (f"（依據：{it['evidence']}）" if it.get('evidence') else ''))


def main(argv=None):
    ap = argparse.ArgumentParser(description='Alpha 安檢門：送模擬前檢查表達式')
    ap.add_argument('input', help='.txt（一行一個表達式）或 .json（template＋gene_pool，或 seeds）')
    ap.add_argument('--region', required=True)
    ap.add_argument('--universe', required=True)
    ap.add_argument('--delay', type=int, default=1)
    ap.add_argument('--neutralization', default='')
    ap.add_argument('--catalog', default='catalog', help='catalog_export.py 匯出的資料夾')
    ap.add_argument('--config', help='選填：{"halted_regions": {"MEA": "暫停模擬"}, "heavy_compute": {"regions": ["GLB"], "max_window": 120, "max_legs": 4}}')
    ap.add_argument('--notes', default=None, help='dataset 筆記檔（預設 <catalog>/dataset_notes.json，沒有就略過）')
    ap.add_argument('--json', action='store_true')
    a = ap.parse_args(argv)
    setting = {'region': a.region.upper(), 'universe': a.universe.upper(), 'delay': a.delay,
               'neutralization': a.neutralization}
    conf = _load(a.config) if a.config else None
    halted = {k.upper(): v for k, v in ((conf or {}).get('halted_regions') or {}).items()}
    heavy = dict(HEAVY_DEFAULT, **((conf or {}).get('heavy_compute') or {}))
    notes = load_notes(a.notes or Path(a.catalog) / 'dataset_notes.json')
    path = Path(a.input)
    state = {True: 'PASS', False: 'BLOCKED', None: 'UNKNOWN'}
    if path.suffix.lower() == '.json':
        r = check(_load(path) or {}, setting, Path(a.catalog), halted, notes, heavy)
        if a.json:
            print(json.dumps(r, ensure_ascii=False, indent=1))
        else:
            c = r['checked']
            print(f"{state[r['ok']]}：檢查了 {c['fields']} 個欄位、{c['operators']} 個運算子"
                  f"（catalog：{', '.join(c['catalog']) or '無'}）")
            _print(r)
        sys.exit({True: 0, False: 1, None: 2}[r['ok']])
    rows = check_lines(path.read_text(encoding="utf-8").splitlines(), setting, Path(a.catalog), halted, notes, heavy)
    if a.json:
        print(json.dumps([{'line': n, 'expression': e, **r} for n, e, r in rows], ensure_ascii=False, indent=1))
    else:
        bad = [x for x in rows if x[2]['ok'] is False]
        unk = [x for x in rows if x[2]['ok'] is None]
        print(f'共 {len(rows)} 個表達式：PASS {len(rows) - len(bad) - len(unk)}、BLOCKED {len(bad)}、無法判斷 {len(unk)}')
        for n, e, r in rows:
            if r['ok'] is not True or r['warnings'] or r.get('dataset_notes'):
                print(f"第 {n} 行 {state[r['ok']]}：{e[:90]}{'…' if len(e) > 90 else ''}")
                _print(r)
    if any(r['ok'] is False for _, _, r in rows):
        sys.exit(1)
    sys.exit(2 if rows and all(r['ok'] is None for _, _, r in rows) else 0)


if __name__ == '__main__':
    main()
