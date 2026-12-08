#!/bin/sh
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 caddaric <https://github.com/caddaric9527>
#
# lanlog 构建脚本：产出 opkg(.ipk) / apk(.apk) / 自解压(.run)
#
#   sh build/build.sh --ipk     # 24.10 及更早用
#   sh build/build.sh --apk     # 25.12+ 用（需要 apk-tools 3，如 Alpine 3.23 容器）
#   sh build/build.sh --run     # 合并 dist 里已有产物为单文件安装包
#   sh build/build.sh --all     # 三者都做
#
# 环境：REL 包修订号，默认 r1
set -eu

ROOT=$(cd "$(dirname "$0")/.." && pwd)
DIST="$ROOT/dist"
STAGE="$ROOT/build/.stage"
SCRIPTS="$ROOT/build/scripts"
REL="${REL:-r1}"

die() { printf '\033[31m错误: %s\033[0m\n' "$*" >&2; exit 1; }
log() { printf '\033[36m==> %s\033[0m\n' "$*"; }
ok()  { printf '\033[32m    %s\033[0m\n' "$*"; }

[ -f "$ROOT/lanlog.py" ] || die "找不到 lanlog.py，请在仓库内运行"
VERSION=$(sed -n 's/^VERSION *= *"\([^"]*\)".*/\1/p' "$ROOT/lanlog.py" | head -n 1)
[ -n "$VERSION" ] || die "从 lanlog.py 读不到 VERSION"

# 工作区可能是 CRLF（Windows），装到路由器上会变成 /bin/sh^M 报错，统一转 LF
cp_text() {
	sed 's/\r$//' "$1" > "$2"
}

stage_lanlog() {
	R=$1
	rm -rf "$R"
	mkdir -p "$R/usr/lib/lanlog/web" "$R/etc/init.d" "$R/etc/config"
	cp_text "$ROOT/lanlog.py"            "$R/usr/lib/lanlog/lanlog.py"
	cp_text "$ROOT/web/index.html"         "$R/usr/lib/lanlog/web/index.html"
	cp_text "$ROOT/etc/lanlog.init"      "$R/etc/init.d/lanlog"
	cp_text "$ROOT/etc/lanlog.config"    "$R/etc/config/lanlog"
	# MIT 要求在分发副本中带上许可与版权声明，包里也放一份
	cp_text "$ROOT/LICENSE-MIT"          "$R/usr/lib/lanlog/LICENSE-MIT"
	# 权限必须在这里定死：cp 出来的文件是 umask 默认的 644，apk mkpkg 会原样收录，
	# 装到机器上 /etc/init.d/lanlog 没有可执行位，procd 启动直接 Permission denied
	chmod 755 "$R/usr/lib/lanlog/lanlog.py" "$R/etc/init.d/lanlog"
	[ -x "$R/etc/init.d/lanlog" ] || die "打包目录里 init 脚本没有可执行位"
	[ -x "$R/usr/lib/lanlog/lanlog.py" ] || die "打包目录里 lanlog.py 没有可执行位"
}

stage_luci() {
	R=$1
	rm -rf "$R"
	mkdir -p "$R/usr/share/luci/menu.d" \
	         "$R/usr/share/rpcd/acl.d" \
	         "$R/usr/libexec/rpcd" \
	         "$R/www/luci-static/resources/view/lanlog"
	cp_text "$ROOT/luci/usr/share/luci/menu.d/luci-app-lanlog.json" \
	        "$R/usr/share/luci/menu.d/luci-app-lanlog.json"
	cp_text "$ROOT/luci/usr/share/rpcd/acl.d/luci-app-lanlog.json" \
	        "$R/usr/share/rpcd/acl.d/luci-app-lanlog.json"
	# rpcd 后端：LuCI 状态页的数据由路由器本机取，浏览器不必直连端口。
	# 必须是 0755，否则 rpcd 不会把它当成可执行插件（ubus list 里看不到 lanlog）。
	cp_text "$ROOT/luci/usr/libexec/rpcd/lanlog" \
	        "$R/usr/libexec/rpcd/lanlog"
	chmod 755 "$R/usr/libexec/rpcd/lanlog"
	[ -x "$R/usr/libexec/rpcd/lanlog" ] || die "打包目录里 rpcd 后端没有可执行位"
	cp_text "$ROOT/luci/www/luci-static/resources/view/lanlog/status.js" \
	        "$R/www/luci-static/resources/view/lanlog/status.js"
}

build_ipk() {
	command -v python3 >/dev/null 2>&1 || die "构建 ipk 需要 python3"
	log "构建 ipk（opkg / OpenWrt 24.10 及更早）"
	mkdir -p "$DIST"
	stage_lanlog "$STAGE/ipk-lanlog"
	stage_luci    "$STAGE/ipk-luci"

	python3 "$ROOT/build/mkipk.py" \
		--root "$STAGE/ipk-lanlog" --name lanlog --version "$VERSION" --arch all \
		--depends "python3-light, python3-sqlite3, python3-email, python3-urllib" \
		--desc "设备连接与断开时间记录；采集在线时长，提供 Web 界面与 REST API" \
		--conffiles "/etc/config/lanlog" \
		--postinst "$SCRIPTS/lanlog.postinst" \
		--prerm    "$SCRIPTS/lanlog.prerm" \
		--out      "$DIST/lanlog_${VERSION}_all.ipk"

	python3 "$ROOT/build/mkipk.py" \
		--root "$STAGE/ipk-luci" --name luci-app-lanlog --version "$VERSION" --arch all \
		--depends "luci-base, lanlog" \
		--desc "lanlog 的 LuCI 入口：状态 -> 设备记录" \
		--postinst "$SCRIPTS/luci.postinst" \
		--prerm    "$SCRIPTS/luci.prerm" \
		--out      "$DIST/luci-app-lanlog_${VERSION}_all.ipk"
}

build_apk() {
	command -v apk >/dev/null 2>&1 || \
		die "构建 apk 需要 apk-tools 3（在 Alpine 3.23 容器或 OpenWrt 构建树里跑本脚本）"
	# OpenWrt 25.12 的包是 APKv3（ADB 容器），只能由 apk mkpkg 生成，不能手工拼 tar
	log "构建 apk（apk-tools 3 / OpenWrt 25.12+）"
	mkdir -p "$DIST"

	stage_lanlog "$STAGE/apk-lanlog"
	mkdir -p "$STAGE/apk-lanlog/lib/apk/packages"
	printf '/etc/config/lanlog\n' > "$STAGE/apk-lanlog/lib/apk/packages/lanlog.conffiles"
	stage_luci "$STAGE/apk-luci"

	# post-install 只在全新安装时跑，升级走 post-upgrade —— 两个都挂同一个脚本，
	# 否则 apk upgrade 后服务不会重启，跑的还是内存里的旧代码（2.1.1 踩过）。
	apk mkpkg \
		--info "name:lanlog" \
		--info "version:${VERSION}-${REL}" \
		--info "arch:noarch" \
		--info "description:设备连接与断开时间记录；采集在线时长，提供 Web 界面与 REST API" \
		--info "license:MIT" \
		--info "origin:lanlog" \
		--info "url:https://github.com/caddaric9527/luci-app-lanlog" \
		--info "maintainer:caddaric <https://github.com/caddaric9527>" \
		--info "depends:python3-light python3-sqlite3 python3-email python3-urllib" \
		--script "post-install:$SCRIPTS/lanlog.postinst" \
		--script "post-upgrade:$SCRIPTS/lanlog.postinst" \
		--script "pre-deinstall:$SCRIPTS/lanlog.prerm" \
		--files "$STAGE/apk-lanlog" \
		--output "$DIST/lanlog-${VERSION}-${REL}.apk"

	apk mkpkg \
		--info "name:luci-app-lanlog" \
		--info "version:${VERSION}-${REL}" \
		--info "arch:noarch" \
		--info "description:lanlog 的 LuCI 入口：状态 -> 设备记录" \
		--info "license:MIT" \
		--info "origin:luci-app-lanlog" \
		--info "url:https://github.com/caddaric9527/luci-app-lanlog" \
		--info "maintainer:caddaric <https://github.com/caddaric9527>" \
		--info "depends:luci-base lanlog" \
		--script "post-install:$SCRIPTS/luci.postinst" \
		--script "post-upgrade:$SCRIPTS/luci.postinst" \
		--script "pre-deinstall:$SCRIPTS/luci.prerm" \
		--files "$STAGE/apk-luci" \
		--output "$DIST/luci-app-lanlog-${VERSION}-${REL}.apk"
}

build_run() {
	log "构建自解压安装包 .run"
	mkdir -p "$DIST"
	RUN="$STAGE/run"
	rm -rf "$RUN"
	mkdir -p "$RUN"

	n=0
	# 只收当前版本，避免 dist 里旧版本残留被一起塞进 .run
	for f in "$DIST"/lanlog_"$VERSION"_*.ipk "$DIST"/luci-app-lanlog_"$VERSION"_*.ipk \
	         "$DIST"/lanlog-"$VERSION"-*.apk "$DIST"/luci-app-lanlog-"$VERSION"-*.apk; do
		if [ -f "$f" ]; then
			cp "$f" "$RUN/"
			n=$((n + 1))
		fi
	done
	[ "$n" -gt 0 ] || die "dist 里没有任何包，先跑 --ipk 或 --apk"
	if [ "$n" -lt 4 ]; then
		printf '\033[33m!!  只有 %d 个包，.run 在另一套包管理器的系统上会退回文件覆盖安装\033[0m\n' "$n"
	fi

	# 文件覆盖安装用的源码树（包管理器装不上时兜底）
	FB="$STAGE/fallback"
	rm -rf "$FB"
	mkdir -p "$FB/web" "$FB/etc"
	cp_text "$ROOT/lanlog.py"         "$FB/lanlog.py"
	cp_text "$ROOT/web/index.html"      "$FB/web/index.html"
	cp_text "$ROOT/etc/lanlog.init"   "$FB/etc/lanlog.init"
	cp_text "$ROOT/etc/lanlog.config" "$FB/etc/lanlog.config"
	cp_text "$ROOT/install.sh"          "$FB/install.sh"
	( cd "$FB" && tar -czf "$RUN/src.tar.gz" . )

	( cd "$RUN" && tar -czf "$STAGE/payload.tar.gz" . )

	sed "s/__VERSION__/$VERSION/g" "$ROOT/build/run-header.sh" > "$DIST/lanlog-${VERSION}.run"
	cat "$STAGE/payload.tar.gz" >> "$DIST/lanlog-${VERSION}.run"
	chmod +x "$DIST/lanlog-${VERSION}.run" 2>/dev/null || true
	ok "$(ls -l "$DIST/lanlog-${VERSION}.run" | awk '{print $5" B"}')"
}

DO_IPK=0
DO_APK=0
DO_RUN=0
if [ $# -eq 0 ]; then
	DO_IPK=1; DO_APK=1; DO_RUN=1
fi
for arg in "$@"; do
	case "$arg" in
	--ipk) DO_IPK=1 ;;
	--apk) DO_APK=1 ;;
	--run) DO_RUN=1 ;;
	--all) DO_IPK=1; DO_APK=1; DO_RUN=1 ;;
	-h|--help) sed -n '2,12p' "$0"; exit 0 ;;
	*) die "未知参数：$arg（-h 看用法）" ;;
	esac
done

log "lanlog $VERSION（包修订 $REL）"

if [ "$DO_IPK" = "1" ]; then build_ipk; fi
if [ "$DO_APK" = "1" ]; then build_apk; fi
if [ "$DO_RUN" = "1" ]; then build_run; fi

printf '\n产物：\n'
ls -1 "$DIST" 2>/dev/null | sed 's/^/  /' || true
