#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
audit_buffers.py — 审计：含中文的字符串写入定长缓冲区时是否会被截断

WHAT : 扫描 src/ modules/ 的 C 源码，找出把含非 ASCII 字符的格式串写入定长
       缓冲区的调用，按缓冲区容量估算最坏情况会不会截断。
WHY  : 中文 UTF-8 每字 3 字节。菜单值缓冲 35 字节只够 11 个汉字，短值 15
       字节只够 4 个；bmp_printf 内部缓冲 128 字节。截断会切掉半个字符
       （显示成 ?），甚至截掉数值，属于汉化引入的显示缺陷。
HOW  : 剥离注释 → 配平括号（跳过字符串内括号）→ 分词 → 按顶层逗号切实参
       → 格式串实参按三元表达式的每个分支分别取字面量 → 逐分支估算：
         字面量字节 + 各转换符的最坏展开（%d/%x 等 11，%.Nf → N+9，
         %c → 1，%s 取对应实参的字面量候选最大长度，运行期字符串按 20 估）
       取各分支最大值与缓冲区容量比较。
       追加写入会合并计算：MENU_SET_VALUE 之后的 MENU_APPEND_VALUE、
       连续写同一目标的 STR_APPEND，视为同一段内容累加（只报首条）。
       档位：TRUNC   仅字面量部分就已超限（必然截断）
             RISK    格式符展开后可能超限（需人工判断数值实际范围）
             UNKNOWN 缓冲区容量无法静态确定
用法 : python3 tools/cjk/audit_buffers.py [--risk] [--all] [--compare [REF]]
       默认只报告 TRUNC；--risk 连 RISK；--all 连 UNKNOWN。
       --compare [REF]：与该 git 提交（上游英文原文，默认 UPSTREAM_BASE）
       逐调用配对，只报告比原文占用更多字节的调用（即汉化引入的截断风险）。
       配对按“调用名 + 首个实参”对齐，代码改动增减了调用也不会错位。
       退出码：存在 TRUNC 时为 1（可作提交前门禁）。
"""
import argparse
import difflib
import glob
import os
import re
import subprocess
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
UPSTREAM_BASE = "7f3f492"      # 导入上游的提交（纯英文原文）；换基点后同步修改

# 调用名 → (格式串是第几个实参, 固定容量或 None 表示从实参解析, 说明)
TARGETS = {
    "MENU_SET_VALUE":       (0, 35,   "info->value"),
    "MENU_APPEND_VALUE":    (0, 35,   "info->value（追加在已有内容之后）"),
    "MENU_SET_NAME":        (0, 35,   "info->name"),
    "MENU_SET_RINFO":       (0, 30,   "info->rinfo"),
    "MENU_SET_SHORT_VALUE": (0, 15,   "info->short_value"),
    "MENU_SET_SHORT_NAME":  (0, 15,   "info->short_name"),
    "MENU_SET_HELP":        (0, 100,  "info->help"),
    "MENU_SET_WARNING":     (1, 100,  "info->warning"),
    "bmp_printf":           (3, 128,  "bmp_printf 内部缓冲"),
    "big_bmp_printf":       (3, 1024, "big_bmp_printf 内部缓冲"),
    "NotifyBox":            (1, 99,   "notify_box_msg[100]"),   # vsnprintf(…, sizeof-1)
    "snprintf":             (2, None, "snprintf 目标"),
    "sprintf":              (1, None, "sprintf 目标"),
    "STR_APPEND":           (1, None, "STR_APPEND 目标"),
    "strcpy":               (1, None, "strcpy 目标"),
    "strcat":               (1, None, "strcat 目标"),
}

STR_RE = re.compile(r'"(?:[^"\\]|\\.)*"')
IDENT_RE = re.compile(r'[A-Za-z_]\w*')
NUM_RE = re.compile(r'\d[\w.]*')
SPEC_RE = re.compile(r'%(?:[-+ #0\']*\d*(?:\.\d+)?(?:hh|h|l|ll|z|j|t)?)([diouxXeEfFgGcrsa%])')
RUNTIME_STR_ESTIMATE = 20
MERGE_LINES = 30             # 相隔超过这么多行的追加写入不视为同一段内容
ASCII_ONLY = True            # False 时连纯 ASCII 调用也收集（用于对照上游英文）


def lex(src):
    """剥离注释与字符字面量，保留字符串字面量与换行（行号不变）"""
    out = []
    i, n = 0, len(src)
    while i < n:
        two = src[i:i + 2]
        if two == '//':
            j = src.find('\n', i)
            j = n if j < 0 else j
            out.append(' ' * (j - i)); i = j
        elif two == '/*':
            j = src.find('*/', i + 2)
            j = n if j < 0 else j + 2
            out.append(re.sub(r'[^\n]', ' ', src[i:j])); i = j
        elif src[i] == '"':
            m = STR_RE.match(src, i)
            j = m.end() if m else n
            out.append(src[i:j]); i = j
        elif src[i] == "'":
            j = i + 1
            while j < n and src[j] != "'":
                j += 2 if src[j] == '\\' else 1
            out.append(' ' * (j + 1 - i)); i = j + 1
        else:
            out.append(src[i]); i += 1
    return ''.join(out)


def tokenize(s):
    """→ [(kind, text, depth)]；kind ∈ {'str','sym','code','punct'}，depth 为括号嵌套层数"""
    toks = []
    i, n, depth = 0, len(s), 0
    while i < n:
        c = s[i]
        if c == '"':
            m = STR_RE.match(s, i)
            j = m.end() if m else n
            toks.append(('str', s[i:j], depth)); i = j
        elif c in '([':
            toks.append(('punct', c, depth)); depth += 1; i += 1
        elif c in ')]':
            depth = max(0, depth - 1)
            toks.append(('punct', c, depth)); i += 1
        elif c.isspace():
            i += 1
        else:
            m = IDENT_RE.match(s, i) or NUM_RE.match(s, i)
            if m:
                w = m.group(0)
                toks.append(('sym' if w.startswith('SYM_') else 'code', w, depth)); i = m.end()
            else:
                toks.append(('punct', c, depth)); i += 1
    return toks


def split_top(toks, chars):
    """按顶层（depth==0）的指定标切实参 token 列表"""
    out, cur = [], []
    for t in toks:
        if t[0] == 'punct' and t[1] in chars and t[2] == 0:
            out.append(cur); cur = []
        else:
            cur.append(t)
    out.append(cur)
    return out


def ternary_split(toks):
    """顶层三元 a ? b : c → (b, c)；GNU "a ?: c" 的 b 取 a；非三元返回 None"""
    q = next((k for k, t in enumerate(toks)
              if t[0] == 'punct' and t[1] == '?' and t[2] == 0), None)
    if q is None:
        return None
    depth = 1
    for k in range(q + 1, len(toks)):
        t = toks[k]
        if t[2] != 0 or t[0] != 'punct':
            continue
        if t[1] == '?':
            depth += 1
        elif t[1] == ':':
            depth -= 1
            if depth == 0:
                b = toks[q + 1:k]
                return (toks[:q] if not b else b), toks[k + 1:]
    return None


def leaves(toks):
    """展开三元表达式，返回各分支的 token 列表"""
    sp = ternary_split(toks)
    return [toks] if sp is None else leaves(sp[0]) + leaves(sp[1])


def unescape(lits):
    """C 字符串字面量 → 实际 UTF-8 字节"""
    out = bytearray()
    simple = {'n': 10, 't': 9, 'r': 13, '0': 0, 'a': 7, 'b': 8, 'f': 12, 'v': 11}
    for lit in lits:
        body = lit[1:-1]
        i = 0
        while i < len(body):
            c = body[i]
            if c == '\\' and i + 1 < len(body):
                nx = body[i + 1]
                if nx in 'xX':
                    m = re.match(r'[0-9A-Fa-f]+', body[i + 2:])
                    out.append(int(m.group(0), 16) & 0xFF); i += 2 + len(m.group(0))
                elif nx in '01234567':
                    m = re.match(r'[0-7]{1,3}', body[i + 1:])
                    out.append(int(m.group(0), 8) & 0xFF); i += 1 + len(m.group(0))
                else:
                    out.append(simple.get(nx, ord(nx))); i += 2
            else:
                out.extend(c.encode('utf-8')); i += 1
    return bytes(out)


def literal_bytes(toks):
    """表达式只由字符串字面量与 SYM_ 宏组成时返回字节串，否则 None"""
    out = bytearray()
    strs = []
    for kind, text, _ in toks:
        if kind == 'str':
            strs.append(text)
        elif kind == 'sym':
            strs.append('"x"')              # 单字节符号占位
        elif text.strip():
            return None
    out += unescape(strs)
    return bytes(out)


def value_max_bytes(toks):
    """%s 对应实参的最坏字节数 → (字节数, 是否依赖运行期字符串)"""
    best, runtime = 0, False
    for leaf in leaves(toks):
        b = literal_bytes(leaf)
        if b is None:
            return RUNTIME_STR_ESTIMATE, True
        best = max(best, len(b))
    return best, runtime


def estimate_branch(fmt, values):
    """单个格式串分支 + 其余实参 → 最坏字节数"""
    total = len(fmt)
    vi = 0
    for m in SPEC_RE.finditer(fmt.decode('utf-8', 'replace')):
        conv = m.group(1)
        if conv == '%':
            continue
        if conv == 's':
            n, _ = value_max_bytes(values[vi]) if vi < len(values) else (RUNTIME_STR_ESTIMATE, True)
            vi += 1
        elif conv in 'fFeEgG':
            n = (int(m.group(0).split('.')[1].rstrip('fFeEgG')) + 9) if '.' in m.group(0) else 15
        elif conv == 'c':
            n = 1
        else:
            n = 11
        total += n
    return total


def find_calls(code, names):
    """所有 name( 调用 → (name, 实参文本, 调用起始偏移)。括号配平跳过字符串。"""
    pat = re.compile(r'\b(' + names + r')\s*\(')
    calls = []
    for m in pat.finditer(code):
        line_start = code.rfind('\n', 0, m.start()) + 1
        if code[line_start:m.start()].lstrip().startswith('#'):
            continue                                  # 宏定义本身
        depth, j = 0, m.end() - 1
        while j < len(code):
            c = code[j]
            if c == '"':
                sm = STR_RE.match(code, j)
                j = sm.end() if sm else len(code)
                continue
            if c == '(':
                depth += 1
            elif c == ')':
                depth -= 1
                if depth == 0:
                    break
            j += 1
        calls.append((m.group(1), code[m.end():j], m.start()))
    return calls


def array_size(decl):
    """"[8][16]" 之类的下标串 → 总元素数；含非数字表达式返回 None"""
    cap = 1
    dims = re.findall(r'\[([^\]]*)\]', decl)
    for d in dims:
        if not re.fullmatch(r'\d+', d.strip()):
            return None
        cap *= int(d)
    return cap if len(dims) and cap > 1 else None


def const_expr(expr, macros):
    """只含整数、已知宏与 + - * / ( ) 的常量表达式 → 整数，否则 None"""
    toks = re.findall(r'\w+|[^\w\s]', expr)
    for t in toks:
        if re.fullmatch(r'\d+', t) or t in '+-*/()' or t in macros:
            continue
        return None
    py = ''.join(str(macros[t]) if t in macros else t for t in toks)
    try:
        return int(eval(py, {"__builtins__": {}}, {}))
    except Exception:
        return None


def last_array_decl(code_before, name):
    """call_pos 之前最后一次 `name[...]` 数组声明（定义或 sizeof 指向的变量）"""
    decl = None
    for d in re.finditer(r'\bchar\s+' + re.escape(name) + r'\s*((?:\[[^\]]*\]\s*)+)', code_before):
        decl = d.group(1)
    return decl


class Caps:
    """容量解析：宏常量 / sizeof(数组) / sizeof(表达式.成员) / 数字字面量"""

    def __init__(self, sources):
        self.macros = {}
        codes = [lex(src) for src in sources]
        for code in codes:
            for m in re.finditer(r'^[ \t]*#[ \t]*define[ \t]+(\w+)[ \t]+(\d+)[ \t]*$', code, re.M):
                self.macros.setdefault(m.group(1), int(m.group(2)))
        # struct 成员：char name[N];（N 可为宏表达式）
        self.members = {}
        for code in codes:
            for m in re.finditer(r'\bchar\s+(\w+)\s*((?:\[[^\]]*\]\s*)+)\s*;', code):
                self.members.setdefault(m.group(1), set()).add(self.dim_size(m.group(2)))

    def dim_size(self, decl):
        """"[8][16]" → 128；下标可为宏表达式；算不出返回 None"""
        cap = 1
        dims = re.findall(r'\[([^\]]*)\]', decl)
        for d in dims:
            n = const_expr(d, self.macros)
            if n is None:
                return None
            cap *= n
        return cap if len(dims) and cap > 1 else None

    def from_expr(self, expr, code, call_pos):
        expr = expr.strip()
        if expr in self.macros:
            return self.macros[expr]
        mm = re.fullmatch(r'sizeof\s*\(\s*(.+?)\s*\)', expr)
        if not mm:
            return int(expr) if re.fullmatch(r'\d+', expr) else None
        inner = mm.group(1)
        if re.fullmatch(r'[A-Za-z_]\w*', inner):
            decl = last_array_decl(code[:call_pos], inner)
            return self.dim_size(decl) if decl else None
        # sizeof(x->member) / sizeof(a[i].member)：按成员名在各头文件里找声明
        elem = r'[A-Za-z_]\w*(?:\[[^\]]*\])?'           # 变量名或数组元素
        mm = re.fullmatch(elem + r'(?:(?:->|\.)' + elem + r')*(?:->|\.)([A-Za-z_]\w*)', inner)
        if mm:
            sizes = self.members.get(mm.group(1), set())
            return sizes.pop() if len(sizes) == 1 else None
        return None

    def from_decl(self, name, code, call_pos):
        """目标数组 variable[N] 的 N；函数形参（char* p）无法确定 → None"""
        decl = last_array_decl(code[:call_pos], name)
        return self.dim_size(decl) if decl else None


def in_alternative_branch(code, pos):
    """调用是否是 if/else/case/循环块的首条语句（与同函数其它分支互斥，不累加）"""
    i = pos - 1
    while i >= 0 and code[i].isspace():
        i -= 1
    if i < 0:
        return False
    if code[i] == ':':                       # case X: / default: 之后（无花括号）
        j = max(code.rfind(c, 0, i) for c in ';{}') + 1
        return bool(re.search(r'\b(case|default)\b', code[j:i]))
    if code[i] != '{':
        return False
    j = max(code.rfind(c, 0, i) for c in ';{}') + 1
    return bool(re.search(r'\b(if|else|case|default|switch|for|while)\b', code[j:i]))


def collect(entries, caps):
    """entries: [(相对路径, 源码文本)] → 记录字典 + 有序调用表
       记录键 = (路径, 调用名, 文件内序号)，记录 = dict(line, cap, lit, est, cjk, …)
       有序表 = [(键, 形状, 记录或 None)]，供与上游配对。"""
    names = "|".join(sorted(TARGETS, key=len, reverse=True))
    out, order = {}, []
    for rel, src in entries:
        if "zebra-5dc" in rel or "/lua/lua/" in rel:
            continue
        code = lex(src)
        seen = {}
        group = None                   # 正在累积的“追加写入”组
        for name, argtext, pos in find_calls(code, names):
            seen[name] = seen.get(name, -1) + 1
            line = code.count('\n', 0, pos) + 1
            argv = split_top(tokenize(argtext), {','})        # 每个实参是 token 列表
            argv_text = [' '.join(t[1] for t in a) for a in argv]
            fmt_index, fixed, desc = TARGETS[name]
            if not argv_text:
                group = None
                continue
            dest = argv_text[0]
            if name in ("strcpy", "strcat"):
                argv, argv_text, fmt_index, fixed = argv[1:], argv_text[1:], 0, None
            key = (rel, name, seen[name])
            shape = (name, dest)
            rec = None
            if len(argv_text) > fmt_index:
                leaf_list = leaves(argv[fmt_index])
                alts = [b for leaf in leaf_list if (b := literal_bytes(leaf)) is not None]
                if len(alts) == len(leaf_list):             # 格式串全是字面量
                    values = argv[fmt_index + 1:]
                    rec = dict(
                        line=line, cap=None, lit=max(len(a) for a in alts),
                        est=max(estimate_branch(a, values) for a in alts),
                        cjk=any(any(x >= 0x80 for x in a) for a in alts),
                        desc=desc, partial=False, last_line=line, pos=pos,
                        preview=re.sub(r'\s+', ' ', argtext.strip())[:100])
            # 同一段内容：行距足够近，且中间没有顶格的 “}”（函数结束）
            fresh = group is not None and line - group["last_line"] <= MERGE_LINES and not re.search(
                r'^}[ \t]*$', code[group["pos"]:pos], re.M)
            if rec is None:
                group = None
            elif name == "MENU_APPEND_VALUE" and fresh and group["kind"] == "menu":
                group["lit"] += rec["lit"]; group["est"] += rec["est"]
                group["cjk"] = group["cjk"] or rec["cjk"]
                group["last_line"] = line
                rec = group
            elif name in ("STR_APPEND", "strcat"):       # 连续写同一目标 → 累加
                # 互斥分支（各自的 if/case 里）取最大值，顺序语句才相加
                alt = in_alternative_branch(code, pos)
                if fresh and group["kind"] == ("dest", dest):
                    k1, k2 = ("alt_lit", "alt_est") if alt else ("base_lit", "base_est")
                    group[k1] = max(group[k1], rec["lit"]); group[k2] = max(group[k2], rec["est"])
                    group["lit"] = group["base_lit"] + group["alt_lit"]
                    group["est"] = group["base_est"] + group["alt_est"]
                    group["cjk"] = group["cjk"] or rec["cjk"]
                    group["last_line"] = line
                    rec = group
                else:
                    rec["base_lit"], rec["base_est"] = (0, 0) if alt else (rec["lit"], rec["est"])
                    rec["alt_lit"], rec["alt_est"] = (rec["lit"], rec["est"]) if alt else (0, 0)
                    rec["cap"] = caps.from_decl(dest, code, pos)
                    rec["desc"] = f"{name} 目标"
                    if dest in ("info->help", "info -> help", "info->value", "info -> value"):
                        rec["cap"] = 100 if "help" in dest else 35
                    # 前面已有内容而容量未知：无法判断
                    if rec["cap"] is None:
                        rec["partial"] = True
                    rec["kind"] = ("dest", dest)
                    group = rec
            else:
                rec["cap"] = fixed if fixed is not None else caps.from_expr(
                    argv_text[1] if len(argv_text) > 1 else "", code, pos)
                if name == "MENU_SET_VALUE":
                    rec["kind"] = "menu"
                    group = rec
                else:
                    group = None
                    if name == "MENU_APPEND_VALUE":
                        rec["partial"] = True       # 前面写入了未知长度的内容
            out[key] = rec
            order.append((key, shape, rec))
    return out, order


def pair_records(ref_order, our_order):
    """→ {我们的键: 上游记录}。按“调用名 + 首个实参”序列对齐，再逐位配对。"""
    matcher = difflib.SequenceMatcher(None, [s for _, s, _ in ref_order],
                                      [s for _, s, _ in our_order], autojunk=False)
    pairs = {}
    for i, j, n in matcher.get_matching_blocks():
        for k in range(n):
            pairs[our_order[j + k][0]] = ref_order[i + k][2]
    return pairs


def bucketize(rec):
    cap = rec["cap"]
    if cap is None or rec.get("partial"):
        return "UNKNOWN"
    if rec["lit"] >= cap:
        return "TRUNC"
    if rec["est"] >= cap:
        return "RISK"
    return "OK"


def show(title, items):
    print(f"== {title}: {len(items)} 处 ==")
    for (rel, name, _), r in items:
        extra = ""
        if "upstream" in r:
            extra = "" if r["upstream"] is None else f"，上游英文 字面量{r['upstream'][0]}/最坏{r['upstream'][1]}"
        cap = r["cap"] if r["cap"] is not None else "未知"
        print(f"  {rel}:{r['line']}  {name} → {r['desc']}（容量 {cap}，字面量 {r['lit']}，最坏估算 {r['est']}{extra}）")
        print(f"      {r['preview']}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--risk", action="store_true")
    ap.add_argument("--compare", metavar="REF", nargs="?", const=UPSTREAM_BASE, default=None,
                    help="与该 git 提交的英文原文逐调用对照，只报比原文更长的")
    opts = ap.parse_args()

    def load_c_files(ref=None):
        files = sorted(glob.glob(os.path.join(REPO, "src", "*.c")) +
                       glob.glob(os.path.join(REPO, "modules", "*", "*.c")) +
                       glob.glob(os.path.join(REPO, "modules", "*", "*", "*.c")))
        entries = []
        for path in files:
            if ref:
                rel = os.path.relpath(path, REPO)
                r = subprocess.run(["git", "-C", REPO, "show", f"{ref}:{rel}"], capture_output=True)
                if r.returncode:
                    continue
                entries.append((rel, r.stdout.decode("utf-8", "replace")))
            else:
                try:
                    entries.append((os.path.relpath(path, REPO), open(path, encoding="utf-8").read()))
                except (OSError, UnicodeDecodeError):
                    pass
        return entries

    def load_h_files():
        """头文件只用于查宏常量与结构体成员容量"""
        texts = []
        for pattern in ("src/*.h", "modules/*/*.h", "modules/*/*/*.h", "platform/*.h", "platform/*/*.h"):
            for path in glob.glob(os.path.join(REPO, pattern)):
                try:
                    texts.append(open(path, encoding="utf-8").read())
                except (OSError, UnicodeDecodeError):
                    pass
        return texts

    ours, our_order = collect(load_c_files(), Caps(load_h_files()))

    ref = None
    if opts.compare:
        global ASCII_ONLY
        ASCII_ONLY = False                  # 上游是英文：取消“必须含中文”过滤
        ref_recs, ref_order = collect(load_c_files(opts.compare), Caps(load_h_files()))
        ASCII_ONLY = True
        ref = pair_records(ref_order, our_order)

    buckets = {"TRUNC": [], "RISK": [], "UNKNOWN": []}
    shown = set()
    for key, _, rec in our_order:
        if rec is None or (ASCII_ONLY and not rec["cjk"]) or id(rec) in shown:
            continue
        shown.add(id(rec))
        b = bucketize(rec)
        if b == "OK":
            continue
        if ref is not None:
            up = ref.get(key)
            if up is not None and rec["est"] <= up["est"]:
                continue          # 不比上游英文原句更长：非汉化引入，不报
            rec["upstream"] = None if up is None else (up["lit"], up["est"])
        buckets[b].append((key, rec))

    show("TRUNC：仅字面量就超限（必然截断）", buckets["TRUNC"])
    if opts.risk:
        show("RISK：格式符展开后可能超限（需看数值实际范围）", buckets["RISK"])
    if opts.all:
        show("UNKNOWN：容量无法静态确定", buckets["UNKNOWN"])
    else:
        print()
        print(f"(可能超限 {len(buckets['RISK'])} 处，加 --risk 查看；容量未知 {len(buckets['UNKNOWN'])} 处，加 --all 查看)")
    return 1 if buckets["TRUNC"] else 0


if __name__ == "__main__":
    sys.exit(main())
