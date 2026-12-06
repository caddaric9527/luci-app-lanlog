#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR GPL-2.0-only
# Copyright (c) 2026 caddaric <https://github.com/caddaric9527>
"""校验 .ipk 结构（CI 与本地共用）。

检查 ar 成员、control 关键字段、data 里的关键文件、可执行位，以及文本文件是否
混入 CR（Windows 工作区残留会导致路由器上 /bin/sh^M 报错）。
"""
import argparse
import io
import sys
import tarfile

AR_MAGIC = b"!<arch>\n"

# 默认必检文件：包名 -> 路径列表
EXPECT = {
    "lanlog": [
        "usr/lib/lanlog/lanlog.py",
        "usr/lib/lanlog/web/index.html",
        "etc/init.d/lanlog",
        "etc/config/lanlog",
    ],
    "luci-app-lanlog": [
        "usr/share/luci/menu.d/luci-app-lanlog.json",
        "usr/share/rpcd/acl.d/luci-app-lanlog.json",
        "www/luci-static/resources/view/lanlog/status.js",
    ],
}
EXEC = ("etc/init.d/lanlog", "usr/lib/lanlog/lanlog.py")


def parse_ar(data):
    if not data.startswith(AR_MAGIC):
        sys.exit("不是 ar 归档：magic 不匹配")
    out = {}
    pos = len(AR_MAGIC)
    while pos + 60 <= len(data):
        head = data[pos:pos + 60]
        name = head[0:16].decode().strip().rstrip("/")
        size = int(head[48:58].decode().strip())
        pos += 60
        out[name] = data[pos:pos + size]
        pos += size + (size % 2)
    return out


def read_tar(raw):
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tar:
        return {m.name.lstrip("./"): m for m in tar.getmembers() if m.isfile()}, tar


def main():
    p = argparse.ArgumentParser()
    p.add_argument("ipk")
    p.add_argument("--name", required=True)
    p.add_argument("--version", required=True)
    p.add_argument("--depends", default="")
    p.add_argument("--conffile", default="")
    a = p.parse_args()

    raw = open(a.ipk, "rb").read()
    members = parse_ar(raw)
    for need in ("debian-binary", "control.tar.gz", "data.tar.gz"):
        if need not in members:
            sys.exit("缺少 ar 成员: " + need)
    if members["debian-binary"] != b"2.0\n":
        sys.exit("debian-binary 内容应为 2.0\\n")

    ctrl_files, _ = read_tar(members["control.tar.gz"])
    if "control" not in ctrl_files:
        sys.exit("control.tar.gz 里没有 control")
    with tarfile.open(fileobj=io.BytesIO(members["control.tar.gz"]), mode="r:gz") as t:
        control = t.extractfile("./control").read().decode()

    fields = {}
    for line in control.splitlines():
        if ":" in line and not line.startswith(" "):
            k, v = line.split(":", 1)
            fields[k.strip()] = v.strip()

    problems = []
    if fields.get("Package") != a.name:
        problems.append("Package=%r，期望 %r" % (fields.get("Package"), a.name))
    if fields.get("Version") != a.version:
        problems.append("Version=%r，期望 %r" % (fields.get("Version"), a.version))
    if fields.get("Architecture") != "all":
        problems.append("Architecture=%r，期望 all" % fields.get("Architecture"))
    if a.depends and fields.get("Depends", "") != a.depends:
        problems.append("Depends=%r，期望 %r" % (fields.get("Depends"), a.depends))
    if a.conffile:
        if "conffiles" not in ctrl_files:
            problems.append("缺 conffiles")
        else:
            with tarfile.open(fileobj=io.BytesIO(members["control.tar.gz"]), mode="r:gz") as t:
                cf = t.extractfile("./conffiles").read().decode()
            if a.conffile not in cf:
                problems.append("conffiles 未包含 " + a.conffile)

    data_files, _ = read_tar(members["data.tar.gz"])
    for path in EXPECT.get(a.name, []):
        if path not in data_files:
            problems.append("data 缺少 " + path)

    for path, member in data_files.items():
        if member.mode & 0o111 and path not in EXEC:
            problems.append("%s 意外可执行（mode=%o）" % (path, member.mode))
    for path in EXEC:
        m = data_files.get(path)
        if m and not (m.mode & 0o111):
            problems.append("%s 缺少可执行位（mode=%o）" % (path, m.mode))

    with tarfile.open(fileobj=io.BytesIO(members["data.tar.gz"]), mode="r:gz") as t:
        for m in t.getmembers():
            if not m.isfile() or m.size > 512 * 1024:
                continue
            blob = t.extractfile(m).read()
            if b"\r\n" in blob:
                problems.append("%s 含 CRLF" % m.name.lstrip("./"))

    if problems:
        print("FAIL " + a.ipk)
        for x in problems:
            print("  - " + x)
        sys.exit(1)
    print("OK   %-42s %d 个文件" % (a.ipk, len(data_files)))


if __name__ == "__main__":
    main()
