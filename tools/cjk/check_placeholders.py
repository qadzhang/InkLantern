#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
check_placeholders.py — 占位符自检：翻译前后格式串的转换符必须一致

WHAT : 对比工作区与某个 git 提交（默认 HEAD）之间有改动的 C 源码，逐个
       格式串字面量比较 % 转换符的序列。
WHY  : 翻译规范要求“% 占位符数量与位置不变”。少一个 %d 会让对应实参丢失，
       多一个会读越界——两者都能通过编译（-Wno-format），只能在源码层查。
HOW  : 用 audit_buffers.py 的词法器找出写入显示缓冲区的调用，取格式串各
       分支字面量里的转换符序列，按文件统计多重集的差异。
       代码改动（增删调用、strcat 改 snprintf 等）造成的差异属预期，
       用 --allow 文件名 跳过并人工复核。
用法 : python3 tools/cjk/check_placeholders.py [REF] [--allow 文件 ...]
       REF 默认 HEAD。有未允许的差异时退出码 1。
"""
import argparse
import collections
import os
import re
import subprocess
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import audit_buffers as ab      # noqa: E402

CALLS = "|".join(ab.TARGETS)


def specs(src):
    """→ {(调用名, 转换符序列): 次数}"""
    code = ab.lex(src)
    out = collections.Counter()
    for name, argtext, pos in ab.find_calls(code, CALLS):
        argv = ab.split_top(ab.tokenize(argtext), {","})
        fmt_index = ab.TARGETS[name][0]
        if name in ("strcpy", "strcat"):
            argv, fmt_index = argv[1:], 0
        if len(argv) <= fmt_index:
            continue
        for leaf in ab.leaves(argv[fmt_index]):
            b = ab.literal_bytes(leaf)
            if b is not None:
                out[(name, tuple(m.group(0) for m in ab.SPEC_RE.finditer(b.decode("utf-8", "replace"))))] += 1
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ref", nargs="?", default="HEAD")
    ap.add_argument("--allow", nargs="*", default=[], help="含有意代码改动的文件：只提示不判失败")
    opts = ap.parse_args()

    repo = ab.REPO
    changed = subprocess.run(["git", "-C", repo, "diff", "--name-only", opts.ref, "--", "*.c"],
                             capture_output=True, text=True).stdout.split()
    bad = 0
    for rel in changed:
        path = os.path.join(repo, rel)
        if not os.path.isfile(path) or "/build/" in rel or rel.endswith(".h"):
            continue
        r = subprocess.run(["git", "-C", repo, "show", f"{opts.ref}:{rel}"], capture_output=True)
        if r.returncode:
            continue
        a = specs(r.stdout.decode("utf-8", "replace"))
        b = specs(open(path, encoding="utf-8", errors="replace").read())
        if a == b:
            print("OK   ", rel)
            continue
        allowed = rel in opts.allow
        bad += 0 if allowed else 1
        print(("SKIP " if allowed else "DIFF "), rel)
        for k, n in sorted((a - b).items()):
            print("        - %s×%d  %s" % (k[0], n, " ".join(k[1]) or "(无转换符)"))
        for k, n in sorted((b - a).items()):
            print("        + %s×%d  %s" % (k[0], n, " ".join(k[1]) or "(无转换符)"))
    print("==== 占位符自检 %s ====" % ("通过" if not bad else f"{bad} 个文件存在未复核的差异"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
