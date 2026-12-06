#!/bin/sh
# SPDX-License-Identifier: MIT OR GPL-2.0-only
# Copyright (c) 2026 caddaric <https://github.com/caddaric9527>
# lanlog 卸载脚本
#   sh uninstall.sh        保留数据库
#   sh uninstall.sh -p     连同数据库一起删除
set -e

PURGE=0
if [ "$1" = "-p" ]; then
	PURGE=1
fi

[ "$(id -u)" = "0" ] || { echo "请用 root 运行"; exit 1; }

if [ -x /etc/init.d/lanlog ]; then
	/etc/init.d/lanlog stop 2>/dev/null || true
	/etc/init.d/lanlog disable 2>/dev/null || true
	rm -f /etc/init.d/lanlog
fi

rm -rf /usr/lib/lanlog
rm -f /etc/config/lanlog
# LuCI 入口（脚本方式安装时由 .run / install.sh 放置）
rm -f /usr/share/luci/menu.d/luci-app-lanlog.json
rm -f /usr/share/rpcd/acl.d/luci-app-lanlog.json
rm -rf /www/luci-static/resources/view/lanlog
rm -f /tmp/luci-indexcache* 2>/dev/null || true

if [ "$PURGE" = "1" ]; then
	rm -rf /etc/lanlog
	echo "已删除数据库 /etc/lanlog"
else
	echo "数据库保留在 /etc/lanlog/lanlog.db（加 -p 参数可一并删除）"
fi

echo "lanlog 已卸载"
