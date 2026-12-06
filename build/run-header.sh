#!/bin/sh
# SPDX-License-Identifier: MIT OR GPL-2.0-only
# Copyright (c) 2026 caddaric <https://github.com/caddaric9527>
#
# lanlog 自解压安装包模板。build.sh 把 @VERSION@ 替换后拼上 tar.gz 负载。
# 目标：OpenWrt 24.10（opkg）/ 25.12（apk-tools 3）同一份脚本通吃。
set -eu

VERSION="__VERSION__"
PAYLOAD_MARK="__LANLOG_PAYLOAD__"

die()  { printf '\033[31m错误: %s\033[0m\n' "$*" >&2; exit 1; }
log()  { printf '\033[36m==> %s\033[0m\n' "$*"; }
ok()   { printf '\033[32m    %s\033[0m\n' "$*"; }
warn() { printf '\033[33m!!  %s\033[0m\n' "$*"; }

usage() {
	cat <<'EOF'
用法: sh lanlog-<版本>.run [选项]

  --port <端口>   指定 Web 端口（默认沿用配置 / 8765）
  --no-luci       不安装 LuCI 入口（只装后端服务）
  --files         跳过包管理器，直接覆盖文件安装
  -h, --help      显示本帮助
EOF
}

[ "$(id -u)" = "0" ] || die "请用 root 运行"

PORT=""
WANT_LUCI=1
FILES_ONLY=0
while [ $# -gt 0 ]; do
	case "$1" in
	--port)      [ $# -ge 2 ] || die "--port 需要参数"; PORT="$2"; shift 2 ;;
	--no-luci)   WANT_LUCI=0; shift ;;
	--files)     FILES_ONLY=1; shift ;;
	-h|--help)   usage; exit 0 ;;
	*)           die "未知参数：$1（用 -h 看用法）" ;;
	esac
done

TMP="$(mktemp -d /tmp/lanlog-run.XXXXXX)" || die "无法创建临时目录"
trap 'rm -rf "$TMP"' EXIT INT TERM

log "lanlog $VERSION 安装包"

# ---- 取出尾随的 tar.gz 负载 ----
LINE="$(awk "/^$PAYLOAD_MARK\$/ {print NR + 1; exit}" "$0")"
[ -n "$LINE" ] || die "安装包损坏：找不到负载标记"
tail -n +"$LINE" "$0" > "$TMP/payload.tar.gz"
tar -xzf "$TMP/payload.tar.gz" -C "$TMP" || die "负载解包失败"
ok "负载已解包"

# ---- 环境探测 ----
MGR=""
if command -v apk >/dev/null 2>&1; then
	MGR=apk
elif command -v opkg >/dev/null 2>&1; then
	MGR=opkg
fi

have_luci() {
	if [ -d /usr/share/luci/menu.d ] && [ -x /etc/init.d/uhttpd ]; then
		return 0
	fi
	return 1
}

if [ "$WANT_LUCI" = "1" ] && ! have_luci; then
	warn "未检测到 LuCI，本次只安装后端服务"
	WANT_LUCI=0
fi

collect() {
	# $1 = 通配前缀，输出匹配到的绝对路径（空格分隔）
	_acc=""
	for _f in "$@"; do
		if [ -f "$_f" ]; then
			_acc="$_acc $_f"
		fi
	done
	printf '%s' "$_acc"
}

LOG=/tmp/lanlog-run.log
: > "$LOG"

# ---- 旧版 netwatch（改名前的安装）：先收干净 ----
# 不清理会残留一个老服务跟新服务抢同一个端口，两边都会 respawn 失败。
purge_legacy() {
	if [ ! -f /etc/init.d/netwatch ] && [ ! -d /usr/lib/netwatch ] && \
	   [ ! -f /etc/config/netwatch ] && [ ! -f /etc/netwatch/netwatch.db ]; then
		return 0
	fi
	log "检测到旧版 netwatch，停用并迁移数据"
	if [ -x /etc/init.d/netwatch ]; then
		/etc/init.d/netwatch stop    >/dev/null 2>&1 || true
		/etc/init.d/netwatch disable >/dev/null 2>&1 || true
	fi
	if command -v pgrep >/dev/null 2>&1; then
		for _p in $(pgrep -f /usr/lib/netwatch/netwatch.py 2>/dev/null || true); do
			kill -9 "$_p" 2>/dev/null || true
		done
	fi
	if [ -f /etc/netwatch/netwatch.db ] && [ ! -f /etc/lanlog/lanlog.db ]; then
		mkdir -p /etc/lanlog
		cp -f /etc/netwatch/netwatch.db /etc/lanlog/lanlog.db
		ok "历史数据已迁到 /etc/lanlog/lanlog.db"
	fi
	if [ -f /etc/config/netwatch ] && [ ! -f /etc/config/lanlog ]; then
		cp -f /etc/config/netwatch /etc/config/lanlog
		sed -i 's/^config netwatch/config lanlog/' /etc/config/lanlog
		ok "已继承旧配置 /etc/config/lanlog"
	fi
	if [ "$MGR" = "apk" ]; then
		if apk info -e luci-app-netwatch >/dev/null 2>&1; then apk del luci-app-netwatch >>"$LOG" 2>&1 || true; fi
		if apk info -e netwatch          >/dev/null 2>&1; then apk del netwatch          >>"$LOG" 2>&1 || true; fi
	elif [ "$MGR" = "opkg" ]; then
		if opkg list-installed 2>/dev/null | grep -q '^luci-app-netwatch '; then opkg remove luci-app-netwatch >>"$LOG" 2>&1 || true; fi
		if opkg list-installed 2>/dev/null | grep -q '^netwatch ';          then opkg remove netwatch          >>"$LOG" 2>&1 || true; fi
	fi
	rm -rf /usr/lib/netwatch
	rm -f  /etc/init.d/netwatch /etc/config/netwatch
	rm -f  /usr/share/luci/menu.d/luci-app-netwatch.json
	rm -f  /usr/share/rpcd/acl.d/luci-app-netwatch.json
	rm -rf /www/luci-static/resources/view/netwatch
	rm -f  /tmp/luci-indexcache* 2>/dev/null || true
	ok "旧版已移除（旧数据目录 /etc/netwatch 保留作备份）"
}

purge_legacy

install_by_pkg() {
	if [ "$MGR" = "apk" ]; then
		PKGS="$(collect "$TMP"/lanlog-*.apk)"
		if [ "$WANT_LUCI" = "1" ]; then
			PKGS="$PKGS $(collect "$TMP"/luci-app-lanlog-*.apk)"
		fi
		[ -n "$PKGS" ] || return 1
		log "apk add（OpenWrt 25.12+）"
		# shellcheck disable=SC2086
		if apk add --allow-untrusted $PKGS >>"$LOG" 2>&1; then
			return 0
		fi
		return 1
	fi
	if [ "$MGR" = "opkg" ]; then
		PKGS="$(collect "$TMP"/lanlog_*.ipk)"
		if [ "$WANT_LUCI" = "1" ]; then
			PKGS="$PKGS $(collect "$TMP"/luci-app-lanlog_*.ipk)"
		fi
		[ -n "$PKGS" ] || return 1
		log "opkg install（OpenWrt 24.10 及更早）"
		# shellcheck disable=SC2086
		if opkg install $PKGS >>"$LOG" 2>&1; then
			return 0
		fi
		return 1
	fi
	return 1
}

install_by_files() {
	log "文件覆盖安装（不经过包管理器）"
	rm -rf "$TMP/src"
	mkdir -p "$TMP/src"
	tar -xzf "$TMP/src.tar.gz" -C "$TMP/src" || return 1
	if [ -n "$PORT" ]; then
		( cd "$TMP/src" && sh install.sh --port "$PORT" )
	else
		( cd "$TMP/src" && sh install.sh )
	fi
}

INSTALLED=0
if [ "$FILES_ONLY" = "0" ] && [ -n "$MGR" ]; then
	if install_by_pkg; then
		INSTALLED=1
		ok "包管理器安装成功（$MGR）"
	else
		warn "包管理器安装失败，改用文件覆盖"
		if [ -s "$LOG" ]; then
			tail -n 5 "$LOG" | sed 's/^/      /'
		fi
	fi
fi

if [ "$INSTALLED" = "0" ]; then
	install_by_files || die "安装失败，日志：$LOG"
	INSTALLED=1
fi

# ---- 端口覆盖（包管理器方式下 postinst 已启动服务） ----
if [ "$PORT" != "" ] && command -v uci >/dev/null 2>&1; then
	uci set "lanlog.main.port=$PORT" || true
	uci commit lanlog || true
	/etc/init.d/lanlog restart >/dev/null 2>&1 || true
	ok "端口已设为 $PORT"
fi

# ---- 确保服务在跑 ----
/etc/init.d/lanlog enable >/dev/null 2>&1 || true
if /etc/init.d/lanlog status >/dev/null 2>&1; then
	ok "服务运行中"
else
	/etc/init.d/lanlog start >/dev/null 2>&1 || true
	sleep 2
	if /etc/init.d/lanlog status >/dev/null 2>&1; then
		ok "服务已启动"
	else
		warn "服务未启动，查看日志：logread -e lanlog"
	fi
fi

# ---- 收尾 ----
WEB_PORT="$(uci -q get lanlog.main.port 2>/dev/null || echo 8765)"
LAN_IP="$(uci -q get network.lan.ipaddr 2>/dev/null || echo '')"

printf '\n%s\n' "============================================"
printf ' lanlog %s 安装完成\n' "$VERSION"
if [ -n "$LAN_IP" ]; then
	printf ' 访问地址 : http://%s:%s\n' "$LAN_IP" "$WEB_PORT"
fi
if [ "$WANT_LUCI" = "1" ]; then
	printf ' LuCI入口 : 状态 → 设备记录\n'
fi
printf ' 数据库   : /etc/lanlog/lanlog.db\n'
printf ' 配置文件 : /etc/config/lanlog\n'
printf ' 查看日志 : logread -e lanlog\n'
printf '%s\n\n' "============================================"

exit 0
__LANLOG_PAYLOAD__
