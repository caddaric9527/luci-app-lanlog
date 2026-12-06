#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR GPL-2.0-only
# Copyright (c) 2026 caddaric <https://github.com/caddaric9527>
"""生成 opkg 可安装的 .ipk（ar 归档 + control.tar.gz + data.tar.gz）。

不依赖 binutils 的 ar：OpenWrt 上装包、Windows 上构建都能用同一套逻辑。
data.tar.gz 内的路径统一加 "./" 前缀，与 ipkg-build 产物一致。
"""
import argparse
import gzip
import io
import os
import sys
import tarfile

AR_MAGIC = b"!<arch>\n"

# 需要可执行位的后缀 / 路径。Windows 上 os.chmod 无法置 755，只能在这里兜住
EXEC_SUFFIX = (".sh", ".py")
EXEC_PATH_PARTS = ("/etc/init.d/", "/etc/uci-defaults/", "usr/bin/", "usr/sbin/")


def is_exec(rel):
    if rel.endswith(EXEC_SUFFIX):
        return True
    return any(p in "/" + rel for p in EXEC_PATH_PARTS)


def add_files(tar, root, epoch):
    """递归加入目录内容，路径为 ./rel，属主 root:root。"""
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        for name in sorted(filenames):
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            with open(full, "rb") as fh:
                data = fh.read()
            info = tarfile.TarInfo("./" + rel)
            info.size = len(data)
            info.mtime = epoch
            info.mode = 0o755 if is_exec(rel) else 0o644
            info.uid = info.gid = 0
            info.uname = info.gname = "root"
            tar.addfile(info, io.BytesIO(data))


def add_text(tar, name, text, epoch, mode=0o644):
    data = text.encode()
    info = tarfile.TarInfo("./" + name)
    info.size = len(data)
    info.mtime = epoch
    info.mode = mode
    info.uid = info.gid = 0
    info.uname = info.gname = "root"
    tar.addfile(info, io.BytesIO(data))


def gz(raw, epoch):
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", mtime=epoch, compresslevel=9) as f:
        f.write(raw)
    return buf.getvalue()


def tar_gz(build, epoch):
    """build(tar) 回调填充内容，返回 gzip 压缩后的字节。"""
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.GNU_FORMAT) as tar:
        build(tar)
    return gz(raw.getvalue(), epoch)


def ar_member(name, data, epoch):
    # GNU ar 头：name(16) mtime(12) uid(6) gid(6) mode(8) size(10) magic(2)
    header = "%-16s%-12s%-6s%-6s%-8s%-10s`\n" % (
        name + "/", str(epoch), "0", "0", "100644", str(len(data)))
    assert len(header) == 60, len(header)
    return header.encode() + data + (b"\n" if len(data) % 2 else b"")


def control_text(a, installed_kb):
    lines = [
        "Package: " + a.name,
        "Version: " + a.version,
        "Architecture: " + a.arch,
        "Maintainer: " + a.maintainer,
        "Section: " + a.section,
        "Priority: " + a.priority,
        "Installed-Size: %d" % installed_kb,
    ]
    if a.depends:
        lines.append("Depends: " + a.depends)
    if a.license:
        lines.append("License: " + a.license)
    desc = a.desc.splitlines() or [a.name]
    lines.append("Description: " + desc[0])
    for extra in desc[1:]:
        lines.append(" " + extra)
    return "\n".join(lines) + "\n"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--root", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--version", required=True)
    p.add_argument("--arch", default="all")
    p.add_argument("--depends", default="")
    p.add_argument("--section", default="utils")
    p.add_argument("--priority", default="optional")
    p.add_argument("--desc", default="")
    p.add_argument("--maintainer", default="caddaric <https://github.com/caddaric9527>")
    p.add_argument("--license", default="MIT OR GPL-2.0-only")
    p.add_argument("--conffiles", default="")
    p.add_argument("--postinst", default="")
    p.add_argument("--prerm", default="")
    p.add_argument("--epoch", type=int, default=int(os.environ.get("SOURCE_DATE_EPOCH", "0")))
    p.add_argument("--out", required=True)
    a = p.parse_args()

    if not os.path.isdir(a.root):
        sys.exit("root 不存在: " + a.root)

    installed_kb = 0
    for dirpath, _, filenames in os.walk(a.root):
        for n in filenames:
            installed_kb += os.path.getsize(os.path.join(dirpath, n))
    installed_kb = max(1, (installed_kb + 1023) // 1024)

    def build_control(tar):
        add_text(tar, "control", control_text(a, installed_kb), a.epoch)
        if a.conffiles:
            add_text(tar, "conffiles",
                     "\n".join(x for x in a.conffiles.split() if x) + "\n", a.epoch)
        if a.postinst:
            add_text(tar, "postinst", open(a.postinst, encoding="utf-8").read(), a.epoch, 0o755)
        if a.prerm:
            add_text(tar, "prerm", open(a.prerm, encoding="utf-8").read(), a.epoch, 0o755)

    control = tar_gz(build_control, a.epoch)
    data = tar_gz(lambda t: add_files(t, a.root, a.epoch), a.epoch)

    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "wb") as f:
        f.write(AR_MAGIC)
        f.write(ar_member("debian-binary", b"2.0\n", a.epoch))
        f.write(ar_member("control.tar.gz", control, a.epoch))
        f.write(ar_member("data.tar.gz", data, a.epoch))
    print("%s  (%d B, data=%d B, control=%d B)" % (a.out, os.path.getsize(a.out), len(data), len(control)))


if __name__ == "__main__":
    main()
