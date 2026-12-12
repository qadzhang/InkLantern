#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
verify_release.py — 交付前验证：双机型 zip 的结构、二进制探针与源码守卫

WHAT : 对构建产出的 magiclantern.zip 做发布门禁检查，对应 AGENTS.md §6 清单的
       第 2～3 项（字库无缺字、固件内探针命中），外加字符串配对三定律的静态守卫。
WHY  : ML 大量逻辑靠字符串耦合，漏译、旧文案残留、页签内部名被改成中文
       （EOSM 开机红灯常亮的事故根因）、脚本查找键的页签名没跟着改
       （MLV 声音/静音拍摄菜单丢失的事故根因）都不会报编译错误，
       只能在产物和源码里查。
HOW  :
       A. zip 结构：autoexec.bin 存在；ML/fonts/cjk.rbf 与 data/fonts/cjk.rbf
          逐字节一致且头部合法（魔数、字高、码点索引升序无重复）；
       B. 模块齐全：platform/<机型>/modules.included 列出的模块都在包内；
       C. 二进制探针（在包内所有文件里搜 UTF-8 字节）：
          - 页签内部名必须是英文（NUL 结尾的独立字符串），且显示层的中文
            页签名同时存在——两者取自 src/menu.c 的 tab_labels 表；
          - 关键中文条目、配置键 idle.dis.30min；
          - RELEASE_PROBES：本轮修复涉及的文案（每次发布手工维护）；
          - NEGATIVE_PROBES：已修正的旧文案不得残留；
       D. 源码守卫（交付范围：src/ + 两机型 modules.included 的模块 + 自带脚本）：
          1. 以页签名/菜单名作键的调用（menu_add/menu_remove/menu_find_by_name/
             is_menu_active/select_menu_by_name/*_from_script/streq(menu->name,…)）：
             顶层页签名必须与 tab_labels 的英文列一致；动态页签常量
             （MY_MENU_NAME/MOD_MENU_NAME/"Recent"）必须为 ASCII；
             其余非 ASCII 的菜单名必须是已定义的菜单分组或子菜单名
             （中文显示名不得当键用）；
          2. 二元查找键 (菜单名, 条目名)：条目必须真实存在；
          3. 自带 Lua 脚本里 menu.get/set/select 的页签名同规则 1；
          4. 字库字符集 == 源码字面量需求；渲染器与生成器的符号映射表一致。
用法 : python3 tools/cjk/verify_release.py [--dist]
       默认检查 platform/{EOSM.202,6D.116}/build/magiclantern.zip；
       --dist 检查 dist/ 下的两个成品 zip。全部通过退出码 0，否则 1。
"""
import argparse
import glob
import os
import re
import struct
import sys
import zipfile

sys.dont_write_bytecode = True
REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gen_cjk_font as g      # noqa: E402  (复用字符集扫描，保证与生成器同口径)

CAMS = [("EOSM.202", "magiclantern-EOSM.202-中文版.zip"),
        ("6D.116", "magiclantern-6D.116-中文版.zip")]

# 关键中文条目：核心功能在两个机型的 autoexec.bin 里都必须是中文
KEY_ENTRIES = ["剩余内存", "实时取景省电", "30分钟定时器", "斑马纹", "峰值对焦"]
KEY_CONFIG = ["idle.dis.30min"]

# 本轮修复涉及的文案：(包内文件, UTF-8 文本)。发布前按实际改动维护。
RELEASE_PROBES = [
    ("autoexec.bin",                      "画质非 RAW"),                    # 开机提醒缩短
    ("autoexec.bin",                      "崩溃，日志已保存。"),              # 崩溃提示缩短
    ("autoexec.bin",                      "没有适合 %s 的分配器：%s:%d，任务 %s。"),
    ("ML/modules/mlv_play.mo",            "保存索引（%d 项）..."),           # 进度条提示缩短
    ("ML/modules/autoexpo.mo",            "：每 BV -%d.%d EV"),              # 曲线菜单值缩短
    ("ML/modules/lua.mo",                 "后台运行。复杂脚本"),
    ("ML/modules/mlv_lite.mo",            "RAW 视频"),                       # RAW video 条目名
    ("autoexec.bin",                      "过曝提示：%s"),                    # 通用开关值/直方图补译
    ("ML/modules/silent.mo",              "全分辨率实时取景需要加载 crop_rec 模块。"),
]
# 已修正的旧文案：任何文件里都不得再出现
NEGATIVE_PROBES = [
    "选择锚点元素，SET：元素锚点",
    "(CFn/自定义控制)，或改用手动对焦",
    "已检测到崩溃，日志文件已保存",
    "正在保存索引",
    "在 BV %s%d.%d 时每 BV",
    "画质不是RAW", "白平衡不是自动", "模式不是 M",
    "Clip warning", "YUV buffer was not",        # 补译前的英文
]

results = []


def check(ok, what, detail=""):
    results.append(ok)
    print(("PASS  " if ok else "FAIL  ") + what + (f"  ({detail})" if detail else ""))
    return ok


def tab_labels():
    """src/menu.c 的 tab_labels 表 → [(英文内部名, 中文显示名)]"""
    src = open(os.path.join(REPO, "src", "menu.c"), encoding="utf-8").read()
    m = re.search(r'tab_labels\[\]\s*=\s*\{(.*?)\n\s*\};', src, re.S)
    if not m:
        raise SystemExit("verify_release: 找不到 src/menu.c 的 tab_labels 表")
    return re.findall(r'\{\s*"([^"]+)"\s*,\s*"([^"]+)"\s*\}', m.group(1))


def font_index(path):
    b = open(path, "rb").read()
    magic, height, wbytes, count, ioff, goff = struct.unpack_from("<IHHIII", b, 0)
    if magic != 0x314B4A43:
        return None
    idx = struct.unpack_from("<%dH" % count, b, ioff)
    return dict(height=height, wbytes=wbytes, count=count, idx=idx, size=len(b), goff=goff, ioff=ioff)


def verify_zip(cam, zip_path):
    print(f"== {cam}: {os.path.relpath(zip_path, REPO)} ==")
    if not check(os.path.isfile(zip_path), "zip 存在"):
        return
    z = zipfile.ZipFile(zip_path)
    names = z.namelist()
    check("autoexec.bin" in names, "含 autoexec.bin")
    auto = z.read("autoexec.bin") if "autoexec.bin" in names else b""
    check(len(auto) > 0, "autoexec.bin 非空", f"{len(auto)} 字节")

    # A. 字库
    local = font_index(os.path.join(REPO, "data", "fonts", "cjk.rbf"))
    ok = "ML/fonts/cjk.rbf" in names
    if ok:
        packed = z.read("ML/fonts/cjk.rbf")
        ok &= packed == open(os.path.join(REPO, "data", "fonts", "cjk.rbf"), "rb").read()
    check(ok, "ML/fonts/cjk.rbf 在包内且为最新字库", f"{local['count']} 字 / {local['size']} 字节")
    idx = local["idx"]
    check(local["height"] > 0 and local["wbytes"] > 0 and list(idx) == sorted(idx)
          and len(set(idx)) == len(idx) and min(idx) > 0x9F,
          "字库头部合法（字高 %d，码点升序无重复，最小码点 U+%04X 高于单字节符号区）"
          % (local["height"], min(idx)))

    # B. 模块
    inc_path = os.path.join(REPO, "platform", cam, "modules.included")
    included = []
    if os.path.isfile(inc_path):
        for line in open(inc_path, encoding="utf-8"):
            line = line.split("#")[0].strip()
            included += line.split()
    missing = [m for m in included if f"ML/modules/{m}.mo" not in names]
    check(not missing, "modules.included 的模块全部在包内", f"{len(included)} 个" + (f"，缺 {missing}" if missing else ""))

    # C. 探针
    blobs = {n: z.read(n) for n in names if n.endswith((".bin", ".mo"))}
    tabs = tab_labels()
    en_missing = [en for en, _ in tabs if (en.encode() + b"\0") not in auto]
    zh_missing = [zh for _, zh in tabs if (zh.encode() + b"\0") not in auto]
    check(not en_missing, "页签内部名（英文）在 autoexec.bin 中命中", f"{len(tabs) - len(en_missing)}/{len(tabs)}"
          + (f"，缺 {en_missing}" if en_missing else ""))
    check(not zh_missing, "页签显示名（中文）在 autoexec.bin 中命中", f"{len(tabs) - len(zh_missing)}/{len(tabs)}"
          + (f"，缺 {zh_missing}" if zh_missing else ""))
    key_missing = [s for s in KEY_ENTRIES + KEY_CONFIG if s.encode() not in auto]
    check(not key_missing, "关键中文条目与配置键命中", f"{len(KEY_ENTRIES) + len(KEY_CONFIG) - len(key_missing)}/{len(KEY_ENTRIES) + len(KEY_CONFIG)}"
          + (f"，缺 {key_missing}" if key_missing else ""))
    rel_missing = [s for f, s in RELEASE_PROBES if s.encode() not in blobs.get(f, b"")]
    check(not rel_missing, "本轮修复文案已进入固件", f"{len(RELEASE_PROBES) - len(rel_missing)}/{len(RELEASE_PROBES)}"
          + (f"，缺 {rel_missing}" if rel_missing else ""))
    stale = [(n, s) for n, b in blobs.items() for s in NEGATIVE_PROBES if s.encode() in b]
    check(not stale, "旧文案无残留", "" if not stale else f"{stale}")


# ---------------------------------------------------------------- 源码守卫

def strip_comments(t, lua=False):
    """去注释但保留行号；C 源码用 audit_buffers 的字符串感知词法器
       （朴素正则会把 "ML/CROPMKS/*" 这类字符串当成注释开头）"""
    if lua:
        return re.sub(r'--[^\n]*', '', t)
    import audit_buffers as ab
    return ab.lex(t)


def delivered_sources(all_modules=False):
    """交付范围的 C 源码与 Lua 脚本 → [(相对路径, 去注释后的文本)]
       all_modules=True 时连非交付模块（如 mlv_rec）也纳入，用于查可选模块的条目"""
    files = sorted(glob.glob(os.path.join(REPO, "src", "*.c")))
    mods = set()
    for cam, _ in CAMS:
        for line in open(os.path.join(REPO, "platform", cam, "modules.included"), encoding="utf-8"):
            line = line.split("#")[0].strip()
            mods |= set(line.split())
    if all_modules:
        files += glob.glob(os.path.join(REPO, "modules", "**", "*.c"), recursive=True)
    else:
        for mod in sorted(mods):
            files += glob.glob(os.path.join(REPO, "modules", "*", mod + ".c"))
            files += glob.glob(os.path.join(REPO, "modules", "*", "*", mod + ".c"))
        files += glob.glob(os.path.join(REPO, "scripts", "*.lua"))
    out = []
    for p in sorted(set(files)):
        rel = os.path.relpath(p, REPO)
        if "zebra-5dc" in rel or "/lua/lua/" in rel or "/tcc/" in rel or "/build/" in rel:
            continue
        out.append((rel, strip_comments(open(p, encoding="utf-8", errors="replace").read(), rel.endswith(".lua"))))
    return out


def is_ascii(s):
    return all(ord(c) < 0x80 for c in s)


def verify_pairing(texts, tabs):
    """字符串配对守卫。tabs = [(英文内部名, 中文显示名)]"""
    en_tabs = {en for en, _ in tabs} | {"MyMenu", "Modified", "Recent"}
    zh_tabs = {zh for _, zh in tabs}
    menu_src = dict(texts)["src/menu.c"]
    for macro in ("MY_MENU_NAME", "MOD_MENU_NAME"):
        m = re.search(r'#define\s+' + macro + r'\s+"([^"]*)"', menu_src)
        if not check(m and is_ascii(m.group(1)), f"动态页签常量 {macro} 为 ASCII", m.group(1) if m else "未找到"):
            return
    for m in re.finditer(r'my_menu->name\s*=\s*"([^"]*)"', menu_src):
        check(is_ascii(m.group(1)), "动态页签名 my_menu->name 为 ASCII", m.group(1))
    check("MyMenu" in en_tabs and "Modified" in en_tabs and "Recent" in en_tabs, "tab_labels 含 MyMenu/Modified/Recent")

    # 已定义的菜单名：menu_add 的组名 + 带子菜单的条目名
    defined = set()
    for _, t in texts:
        defined |= set(re.findall(r'\bmenu_add2?\s*\(\s*"([^"]*)"', t))
        for m in re.finditer(r'\.name\s*=\s*"([^"]+)"', t):
            tail = t[m.end():m.end() + 600]
            if re.search(r'\.children', tail.split('},')[0] if '},' in tail else tail):
                defined.add(m.group(1))
    # 已定义的条目名（含可选模块，如 mlv_rec 的 "RAW video (MLV)"）
    everything = "\n".join(t for _, t in delivered_sources(all_modules=True))

    call = re.compile(r'\b(menu_add2?|menu_remove|menu_find_by_name|is_menu_active|is_menu_selected|select_menu_by_name'
                      r'|menu_get_value_from_script|menu_set_value_from_script|menu_set_str_value_from_script'
                      r'|menu_get_str_value_from_script)\s*\(\s*"([^"]*)"(?:\s*,\s*"([^"]*)")?')
    streq = re.compile(r'\bstreq\s*\(\s*[\w>\-\[\]\.]*name\s*,\s*"([^"]*)"')
    bad_key, bad_entry = [], []
    names = set()
    for f, t in texts:
        for m in call.finditer(t):
            name, entry = m.group(2), m.group(3)
            names.add(name)
            if not is_ascii(name) and name not in defined:
                why = "用了中文页签显示名作键（页签内部名必须是英文）" if name in zh_tabs else "菜单名未定义"
                bad_key.append(f"{f}: {m.group(1)}({name!r}) {why}")
            if entry is not None and (m.group(1).endswith("from_script") or m.group(1) == "select_menu_by_name"):
                if not re.search(r'\.name\s*=\s*"' + re.escape(entry) + r'"', everything):
                    bad_entry.append(f"{f}: ({name!r}, {entry!r}) 条目不存在")
        for m in streq.finditer(t):
            name = m.group(1)
            if not is_ascii(name) and not re.search(r'\.name\s*=\s*"' + re.escape(name) + r'"', everything):
                bad_key.append(f"{f}: streq(…name, {name!r}) 名称未定义")
    check(not bad_key, "以菜单名作键的调用全部有效（页签名英文、中文键均已定义）", f"{len(names)} 个不同菜单名"
          + ("" if not bad_key else "；" + "；".join(bad_key[:6])))
    check(not bad_entry, "脚本查找键 (菜单名, 条目名) 的条目全部存在", "" if not bad_entry else "；".join(bad_entry[:6]))

    # 自带 Lua 脚本
    lua_call = re.compile(r'\bmenu\.(?:select|get|set|get_str|set_str)\s*\(\s*"([^"]*)"')
    bad_lua = []
    for f, t in texts:
        if not f.endswith(".lua"):
            continue
        for m in lua_call.finditer(t):
            name = m.group(1)
            if not is_ascii(name) and name not in defined:
                bad_lua.append(f"{f}: menu.*({name!r})")
    check(not bad_lua, "自带 Lua 脚本的菜单名引用全部有效", "" if not bad_lua else "；".join(sorted(set(bad_lua))[:6]))


def verify_sources():
    print("== 源码守卫 ==")
    texts = delivered_sources()
    tabs = tab_labels()
    verify_pairing(texts, tabs)

    need = g.scan_codepoints([os.path.join(REPO, r) for r in ("src", "modules", "platform")])
    need |= {ord(c) for c in g.ALWAYS_INCLUDE}
    need -= g.SYMBOL_MAPPED
    have = set(font_index(os.path.join(REPO, "data", "fonts", "cjk.rbf"))["idx"])
    check(need == have, "字库字符集 == 源码字面量需求", f"{len(have)} 字"
          + (f"，缺 {''.join(chr(c) for c in sorted(need - have))}" if need - have else "")
          + (f"，多余 {len(have - need)} 字" if have - need else ""))

    src = open(os.path.join(REPO, "src", "rbf_font.c"), encoding="utf-8").read()
    m = re.search(r"unicode_to_rbf_symbol\(int cp\)\s*\{(.*?)\n\}", src, re.S)
    ren = {int(x, 16) for x in re.findall(r"case 0x([0-9A-Fa-f]+):", m.group(1))} if m else set()
    check(ren == g.SYMBOL_MAPPED, "渲染器与生成器的符号映射表一致", f"{len(ren)} 个符号")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dist", action="store_true", help="检查 dist/ 下的成品 zip")
    ap.add_argument("zip", nargs="*", help="只检查指定的 zip")
    opts = ap.parse_args()
    if opts.zip:
        for p in opts.zip:
            verify_zip(os.path.basename(p), os.path.abspath(p) if os.path.isabs(p) else os.path.join(REPO, p))
    elif opts.dist:
        for cam, name in CAMS:
            verify_zip(cam, os.path.join(REPO, "dist", name))
    else:
        for cam, _ in CAMS:
            verify_zip(cam, os.path.join(REPO, "platform", cam, "build", "magiclantern.zip"))
    verify_sources()
    n_pass, n_all = sum(results), len(results)
    print(f"==== {n_pass}/{n_all} PASS, {n_all - n_pass} FAIL ====")
    return 0 if n_pass == n_all else 1


if __name__ == "__main__":
    sys.exit(main())
