# lanlog

**iStoreOS / OpenWrt 上的设备连接与断开时间记录工具。**

谁在什么时间连上、什么时间断开、在线多久 —— 只记这些，**不采集任何流量数据**。

单文件 Python 服务 + 内置 Web 界面，另附一个只有 20 行的 LuCI 入口（**状态 → 设备记录**）。无需外部数据库、无 CDN 依赖，断网环境照常使用。

> **关于名字**：`lanlog` = LAN + log，即「局域网日志」。名字直说它做的事——记录局域网里谁连上、谁断开，不做探测、不管连通性、不碰流量。
>
> 仓库叫 `luci-app-lanlog`，是沿用 OpenWrt 的包命名习惯（`luci-app-<名字>` 与守护进程同名）；**软件本身、服务名、命令都还是 `lanlog`**。

[![release](https://img.shields.io/github/v/release/caddaric9527/luci-app-lanlog?style=flat-square&color=38bdf8)](https://github.com/caddaric9527/luci-app-lanlog/releases)
[![license](https://img.shields.io/badge/license-MIT%20OR%20GPL--2.0-blue?style=flat-square)](LICENSING.md)
[![platform](https://img.shields.io/badge/platform-OpenWrt%20%7C%20iStoreOS-00a0e9?style=flat-square)](#环境要求)
[![python](https://img.shields.io/badge/python-3.7%2B-3776ab?style=flat-square&logo=python&logoColor=white)](#环境要求)

<p align="center">
  <img src="docs/screenshot.png" width="900" alt="lanlog 主界面：左侧设备列表，右侧上下线事件流">
</p>

---

## 目录

- [特性](#特性)
- [快速开始](#快速开始)
- [环境要求](#环境要求)
- [配置](#配置)
- [隐私与访问控制](#隐私与访问控制)
- [HTTP API](#http-api)
- [工作原理](#工作原理)
- [故障排查](#故障排查)
- [已知限制](#已知限制)
- [目录结构](#目录结构)
- [许可证](#许可证)
- [发版（维护者）](#发版维护者)

## 特性

| | |
|---|---|
| **连接 / 断开事件** | 记录每台设备每次上线、下线的时间点，形成完整事件流 |
| **在线时长** | 本次已在线多久，历史每次连接又持续了多久 |
| **会话历史** | 按设备查看全部连接记录，含起止时间与时长 |
| **实时状态** | 是否在线、接入方式（无线 / 有线）、无线信号强度、当前 IP |
| **今日概览** | 今日上线次数、下线次数、新增设备数 |
| **设备别名** | 给 MAC 起中文名（如「客厅电视」），重启后保留 |
| **自动清理** | 会话记录默认保留 90 天，到期自动删除 |
| **LuCI 入口** | 可选的 `luci-app-lanlog`，在「状态」菜单内嵌完整界面，不装也不影响使用 |

界面为单页应用：左侧设备列表（搜索 MAC / IP / 名称），右侧按时间倒序的上下线事件流，前端每 5 秒拉一次数据。

<details>
<summary>设备详情页截图</summary>

<p align="center">
  <img src="docs/device-detail.png" width="760" alt="设备详情：连接历史与会话时长">
</p>

</details>

## 快速开始

三种方式任选，装完都能直接访问 Web 界面；装了 LuCI 的机器还会在 **状态 → 设备记录** 多一个入口。

> 首次安装会**自动开启密码保护并生成随机密码**，密码在安装输出里打印一次。查看：`uci get lanlog.main.password`；不想要密码加 `--no-auth`。网页登录**只要密码、不要用户名**，输对了记 30 天。

### 单文件安装包 `.run`（推荐）

自动识别 `opkg` / `apk`，装依赖、注册服务、加 LuCI 菜单一步到位：

```sh
wget -O /tmp/lanlog.run \
  https://github.com/caddaric9527/luci-app-lanlog/releases/latest/download/lanlog-1.2.0.run
sh /tmp/lanlog.run
```

| 参数 | 说明 |
|---|---|
| `--port 9000` | 指定 Web 端口 |
| `--password 'xxx'` | 指定访问密码（网页只输密码，没有用户名） |
| `--no-luci` | 只装后端，不加 LuCI 入口 |
| `--no-auth` | 不设密码（局域网内任何人都能看记录） |
| `--files` | 跳过包管理器，直接覆盖文件安装 |

包管理器装不上（源不可达、依赖解析失败）会自动退回文件覆盖模式，不会留下半装状态。

### 包管理器安装（ipk / apk）

适合已配好软件源、想用包管理器统一管理的场景。

```sh
# OpenWrt 24.10 及更早（opkg）
opkg install lanlog_1.2.0_all.ipk luci-app-lanlog_1.2.0_all.ipk

# OpenWrt 25.12+（apk-tools 3，未签名包需 --allow-untrusted）
apk add --allow-untrusted lanlog-1.2.0-r1.apk luci-app-lanlog-1.2.0-r1.apk
```

| 包 | 内容 | 依赖 |
|---|---|---|
| `lanlog` | 后端服务 + Web 界面 + `/etc/init.d/lanlog` | `python3-light` `python3-sqlite3` `python3-email` `python3-urllib` |
| `luci-app-lanlog` | 只在「状态」加菜单入口，不想用 LuCI 可以不装 | `luci-base` `lanlog` |

两个包都是 `arch=all`，aarch64 / x86_64 / mips 通用，不用按架构挑文件。
`/etc/config/lanlog` 已标记为 conffile，升级包不会覆盖你改过的端口等配置。

### 一键脚本（源码方式）

```sh
wget -qO- https://raw.githubusercontent.com/caddaric9527/luci-app-lanlog/main/get.sh | sh
```

没有 `wget` 就用 `curl`：

```sh
curl -fsSL https://raw.githubusercontent.com/caddaric9527/luci-app-lanlog/main/get.sh | sh
```

`get.sh` 依次执行：检查 root → 下载最新 Release 源码包 → 校验 SHA256 → 解压到 `/tmp` → 调用 `install.sh` → 清理临时目录。任何一步失败都会立刻中止，不会留下半装状态。

**参数透传**（写在 `sh -s --` 之后，下面用 `$GET` 指代上面的地址）：

```sh
GET=https://raw.githubusercontent.com/caddaric9527/luci-app-lanlog/main/get.sh

curl -fsSL $GET | sh -s -- --port 9000               # 换端口
curl -fsSL $GET | sh -s -- --password 'your-password'  # 指定访问密码（网页只输密码，无用户名）
curl -fsSL $GET | sh -s -- --mock                    # 模拟数据预览界面
```

> 一键安装的实质是执行远端脚本。介意的话可以先看一眼再跑：
> `wget -qO- https://raw.githubusercontent.com/caddaric9527/luci-app-lanlog/main/get.sh | less`，
> 或者下载包手工装，配合 Release 页里的 SHA256 自行校验。

### 从源码离线安装

把仓库整个传到路由器（如 `/tmp/lanlog`），然后：

```sh
cd /tmp/lanlog
sh install.sh
```

源码包也可以从 Release 直接拉：

```sh
cd /tmp
wget -O lanlog.tar.gz https://github.com/caddaric9527/luci-app-lanlog/releases/latest/download/lanlog.tar.gz
tar -xzf lanlog.tar.gz && cd lanlog
sh install.sh
```

附件名固定为 `lanlog.tar.gz`，所以 `releases/latest/download/...` 永远指向最新版，不必知道版本号。

### LuCI 入口

装了 `luci-app-lanlog` 后，LuCI 的 **状态 → 设备记录** 会直接用表格列出概览、设备清单和最近连接事件 —— 纯文字渲染，不是 iframe 内嵌，所以登录 LuCI 后点开就能看，不会再弹一次密码框。

- 取数走 lanlog 的 HTTP 接口，凭据是 UCI 里的只读令牌 `lanlog.main.token`（自动生成，只放行 GET）
- 页面每 10 秒自动刷新；端口值实时读 UCI，改 `lanlog.main.port` 不用动 LuCI 文件
- 改名、删除设备这类写操作仍要去独立页面：页面底部有「在新窗口打开完整界面」链接，**链接右侧直接标出访问密码**（读 `lanlog.main.password`），不用再 SSH 上去查
- 密码后面跟着「**重置密码**」按钮：点一下生成 16 位随机密码、写进 UCI 并重启服务，新密码立刻显示在页面上。等价的命令行是 `/etc/init.d/lanlog reset_password`
- LuCI 侧只被授权执行 `reset_password` 这一条命令（见 `acl.d/luci-app-lanlog.json`），不能读改其他配置
- LuCI 走 HTTPS 时浏览器不允许页面读 http 接口，页面会提示改用 http 或直接开独立页面
- 不装 LuCI 包不影响任何功能，Web 界面照常独立使用

### 卸载

包管理器装的：

```sh
opkg remove luci-app-lanlog lanlog     # 24.10 及更早
apk del luci-app-lanlog lanlog         # 25.12+
```

脚本装的：

```sh
sh uninstall.sh        # 移除程序，保留数据库与配置
sh uninstall.sh -p     # 连数据一起删除
```


## 环境要求

| 项目 | 要求 |
|---|---|
| 系统 | iStoreOS / OpenWrt 21.02+（`opkg` 与 `apk` 两种包管理器都支持） |
| 运行时 | `python3-light`、`python3-sqlite3`、`python3-email`、`python3-urllib` |
| LuCI | 可选。装 `luci-app-lanlog` 才有「状态 → 设备记录」入口，需要 `luci-base` |
| 内存占用 | 常驻约 15 MB |
| 磁盘占用 | 30 台设备约 1 MB / 月（纯时间记录，体积很小） |

安装脚本会自动识别包管理器补齐依赖，并以**真实 `import` 通过**作为判断标准 —— 解释器能跑但缺 `sqlite3`，会自动补装对应模块。

> **四个包缺一不可**：OpenWrt 把 `sqlite3`、`email`、`urllib` 从 `python3-light` 里拆成了独立包，而 `http.server` 依赖 `email`。只装了 `python3-light` 会在启动时报 `ModuleNotFoundError: No module named 'email'`。

## 配置

配置走 UCI，改完 `uci commit` 再重启服务生效：

| 选项 | 默认值 | 说明 |
|---|---|---|
| `lanlog.main.enabled` | `1` | 是否启用（`0` 时不启动服务） |
| `lanlog.main.port` | `8765` | Web 与 API 监听端口 |
| `lanlog.main.host` | `0.0.0.0` | 监听地址，只想内网访问可留默认 |
| `lanlog.main.lan` | `br-lan` | LAN 网桥名（iStoreOS 默认 `br-lan`） |
| `lanlog.main.interval` | `10` | 采集周期（秒），最小 3 |
| `lanlog.main.offline_grace` | `60` | 离线判定宽限（秒），避免漫游抖动误判 |
| `lanlog.main.password` | 随机 | 访问密码；**首次安装自动生成 16 位随机密码**，留空则关闭认证。只要密码，没有用户名。不要含空格（服务脚本按空格分词）。查看：`uci get lanlog.main.password` |
| `lanlog.main.token` | 随机 | 只读令牌，供 LuCI 状态页取数（仅 GET）；留空则状态页无法取数据 |
| `lanlog.main.mock` | `0` | `1` = 使用模拟数据（调试用） |
| `lanlog.main.python` | `/usr/bin/python3` | 解释器路径，由 `install.sh` 写入；失效时回退到 PATH 中的 `python3` |

```sh
uci set lanlog.main.port=9000
uci set lanlog.main.offline_grace=120
uci commit lanlog
/etc/init.d/lanlog restart
```

**运维命令**

```sh
/etc/init.d/lanlog status                 # 运行状态
/etc/init.d/lanlog restart                # 重启
/etc/init.d/lanlog reset_password         # 重置访问密码，新的打印到屏幕（LuCI 那个按钮走的就是它）
logread -e lanlog                         # 查看上下线日志
wget -qO- http://127.0.0.1:8765/api/health  # 健康检查（公开接口，不认证，只回版本与开关）
sqlite3 /etc/lanlog/lanlog.db '.tables' # 直接看库（需装 sqlite3-cli）
```

## 隐私与访问控制

记录的是「谁在什么时间连上网、在线多久」——设备名单加作息规律，等于把全家的生活节奏摊开。所以**首装会自动开启密码保护并生成随机密码**，安装结束时会打印一次（`uci get lanlog.main.password` 随时可查）。

登录只要密码，**没有用户名**——打开页面就是一个密码框，输对了记 30 天，之后打开直接看。右上角「退出登录」可以立刻结束这个状态。

不想要密码也可以，但那意味着同一局域网内任何设备只要知道地址就能看全部记录：

```sh
uci set lanlog.main.password=''
uci commit lanlog && /etc/init.d/lanlog restart
```

注意密码是走 **HTTP 明文**提交的，局域网内能抓包的人可以看到。它挡的是「随手点开看一眼」，挡不住专业嗅探 —— 密码别和别处复用，也别设成一两位。要更强的隔离，用下面第 2、3 种。

### 1. 改密码

```sh
uci set lanlog.main.password='换成一个长密码'
uci commit lanlog && /etc/init.d/lanlog restart
```

浏览器下次打开会要求重新输密码（改密码会让所有已登录的会话立即失效）。安装时也能一次设好：`sh install.sh --password '你的密码'`。忘了密码不用慌，在路由器上跑 `/etc/init.d/lanlog reset_password` 会生成新密码并打印出来。

### 2. 只监听回环（最严）

```sh
uci set lanlog.main.host='127.0.0.1'
uci commit lanlog && /etc/init.d/lanlog restart
```

端口不再对局域网开放，只有路由器本机能连。要用浏览器看，从自己电脑建隧道：

```sh
ssh -L 8765:127.0.0.1:8765 root@192.168.100.1
# 然后浏览器打开 http://127.0.0.1:8765
```

> 这种模式下 LuCI 的「状态 → 设备记录」会提示连不上 —— 端口只在路由器本机可达，页面在你电脑上跑，够不到。要么走隧道，要么用第 1 种。

### 3. 防火墙限制来源

只允许固定设备访问：

```sh
uci add firewall rule
uci set firewall.@rule[-1].name='lanlog-allow'
uci set firewall.@rule[-1].src='lan'
uci set firewall.@rule[-1].src_ip='192.168.100.137'
uci set firewall.@rule[-1].proto='tcp'
uci set firewall.@rule[-1].dest_port='8765'
uci set firewall.@rule[-1].target='ACCEPT'
uci commit firewall && /etc/init.d/firewall restart
```

这条要配合 `lan` 区域 input 为 `DROP` 才有效；iStoreOS / OpenWrt 默认 input `ACCEPT`，单加这条拦不住别人。

### 怎么确认生效

```sh
# 页面本身公开（要能显示密码框），数据接口需要登录：不带 Cookie 应 401
curl -s -o /dev/null -w '%{http_code}\n' http://192.168.100.1:8765/                       # 200
curl -s -o /dev/null -w '%{http_code}\n' http://192.168.100.1:8765/api/summary             # 401

# 用密码换 Cookie，再带着它读
P="$(uci get lanlog.main.password)"
curl -s -c /tmp/ll.jar -o /dev/null -w '%{http_code}\n' -X POST \
  -d "{\"password\":\"$P\"}" http://192.168.100.1:8765/api/login                          # 200
curl -s -b /tmp/ll.jar -o /dev/null -w '%{http_code}\n' http://192.168.100.1:8765/api/summary   # 200

# 只读令牌：能读、不能写
T="$(uci get lanlog.main.token)"
curl -s -o /dev/null -w '%{http_code}\n' "http://192.168.100.1:8765/api/summary?t=$T"                     # 200
curl -s -o /dev/null -w '%{http_code}\n' -X POST "http://192.168.100.1:8765/api/alias?t=$T" -d '{}'        # 401
```

令牌只存在 UCI 里，能读它的只有登录 LuCI 的人（ACL 只授权读 `lanlog` 配置），所以「LuCI 里能看」= 「有令牌」。怀疑泄漏就换一个：

```sh
uci set lanlog.main.token="$(tr -dc A-Za-z0-9 < /dev/urandom | head -c 24)"
uci commit lanlog && /etc/init.d/lanlog restart
```

## HTTP API

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/health` | 版本、是否 mock、采集周期、是否设了密码；**公开，不需认证** |
| POST | `/api/login` | `{"password":".."}` 换登录 Cookie（有效期 30 天） |
| POST | `/api/logout` | 清除登录 Cookie |
| GET | `/api/summary` | 在线数、今日上/下线次数、新增设备数 |
| GET | `/api/devices` | 设备列表（在线状态、接入方式、会话时长） |
| GET | `/api/events?limit=60` | 上下线事件流 |
| GET | `/api/sessions?mac=` | 单设备连接历史 |
| POST | `/api/alias` | `{"mac":"..","alias":"客厅电视"}` 设置别名 |
| POST | `/api/forget` | `{"mac":".."}` 删除该设备全部记录 |

认证是「一个密码 + 签名 Cookie」：`POST /api/login` 成功后服务端回一个 `lanlog_sid`（HttpOnly，30 天），之后浏览器自动带上。Cookie 的签名密钥由密码派生，所以改密码会让所有旧 Cookie 立即失效。

例外有三处：

- `/api/health` 公开 —— 只回版本与开关，装机和排障时不必先登录。
- 静态文件（页面本身）公开 —— 不然连密码框都加载不出来。数据全在 `/api/` 后面。
- `?t=<只读令牌>` 可以读 GET 接口，供 LuCI 跨源取数；**令牌不能用于 POST**，写操作必须用密码登录过。

## 工作原理

```
┌─────────────┐  iw station dump  ┌───────────┐  SQLite   ┌───────────┐
│  wlan0/1    │──────────────────▶│           │──────────▶│  devices  │
├─────────────┤  dhcp.leases      │ Collector │           │  sessions │
│  br-lan     │──────────────────▶│           │           └─────┬─────┘
└─────────────┘  ip neigh         └───────────┘                 │
                                        HTTP API (8765) ◀───────┘
                                              │
                                        Web 界面（单页）
```

- **无线设备**：每 `interval` 秒执行 `iw dev <if> station dump`，客户端出现在列表里即判在线；消失超过 `offline_grace` 秒判离线。同时读取输出里的 `signal` 字段用于展示信号强度，**不读取任何字节计数**。
- **有线设备**：读取 dnsmasq 的 `/tmp/dhcp.leases`，并交叉校验 `ip neigh` 的 ARP 状态判定在线。
- **会话**：一次「上线 → 下线」记一条 session。设备在宽限期内重新出现（如 Wi-Fi 漫游）不会断开重建，避免产生碎片记录。
- **进程重启**：未关闭的会话会被接管，不会把同一段在线拆成两条。

## 故障排查

先看这张速查表，再往下找对应小节：

| 现象 | 原因 | 处理 |
|---|---|---|
| `opkg: not found` | 25.12 起包管理器换成 `apk` | 脚本会自动判断；手动见 [下方](#opkg-not-found) |
| `ModuleNotFoundError: No module named 'email'` | 少装拆分包 | 补 `python3-email` 等四个包 |
| `Command failed: Not found` | `rc.common` 在服务未运行时执行 stop | 良性提示，服务通常在跑 |
| `/etc/init.d/lanlog: Permission denied` | 1.0.1 及更早的 apk 包漏了可执行位 | 升级到 1.0.2 或更新，或手工 `chmod 755 /etc/init.d/lanlog /usr/lib/lanlog/lanlog.py` |
| `in a crash loop` + `LookupError: unknown encoding: idna` | 精简 Python 缺 `encodings.idna` | 用最新版（已绕开） |
| `in a crash loop` + `Errno 98` | 端口被别的进程占用 | 杀掉占用者或换端口 |
| 页面打不开、进程却在 | 解释器路径失效 | `uci set lanlog.main.python=...` |
| LuCI 状态页显示「缺少只读令牌」 | 从 1.0.3 及更早升级上来，`lanlog.main.token` 还是空的 | `uci set lanlog.main.token="$(tr -dc A-Za-z0-9 < /dev/urandom \| head -c 24)"` 后 `uci commit lanlog && /etc/init.d/lanlog restart` |
| LuCI 状态页显示「令牌不被接受（401）」 | 令牌被改过但服务没重启，或浏览器缓存了旧页面 | 重启服务后刷新；仍不行就核对 `uci get lanlog.main.token` |

### `opkg: not found`

iStoreOS / OpenWrt **25.12 起包管理器从 `opkg` 换成了 `apk`**（跟随上游迁移），24.10 及更早仍是 `opkg`。先确认系统线：

```sh
grep DISTRIB_RELEASE /etc/openwrt_release
```

| 输出 | 系统线 | 装包命令 |
|---|---|---|
| `24.10.x` / `23.05.x` / `22.03.x` | opkg | `opkg update && opkg install …` |
| `25.12.x` 及以后 | apk | `apk update && apk add …` |

安装脚本会自动判断，不需要手动选。手动装依赖：

```sh
opkg update && opkg install python3-light python3-sqlite3 python3-email python3-urllib  # 24.10 及更早
apk  update && apk  add     python3-light python3-sqlite3 python3-email python3-urllib  # 25.12 及以后
```

### 依赖装不上

`install.sh` 失败时会打印一段「环境诊断」（固件版本、包管理器、python3 路径、PATH）和包管理器最近 12 行输出，可直接贴出来定位。完整日志在 `/tmp/lanlog-install.log`。

系统里既没有 `opkg` 也没有 `apk` 的精简固件，可走 LuCI「系统 → 软件包」或 iStore 商店搜索 `python3` 安装，装完再跑一次 `sh install.sh`。

### 启动时报 `Command failed: Not found`

这是 `rc.common` 在服务**尚未运行时执行 stop** 触发的 procd 报错（ubus 返回 `NOT_FOUND`），属于良性提示，服务本身通常已经起来了 —— OpenClash 等插件在 25.12 上也有同样现象。

安装脚本不依赖 init 脚本的退出码：先收掉旧进程，再 `start`，并以**进程是否真的存在**为判断依据。手动确认：

```sh
/etc/init.d/lanlog status
wget -qO- http://127.0.0.1:8765/api/health
```

### `in a crash loop`，崩在 `ThreadingHTTPServer((HOST, PORT), Handler)`

这一行是 `main()` 里唯一会抛异常的语句，两种原因。

**① `LookupError: unknown encoding: idna`（OpenWrt 精简 Python 特有）**

`http.server.HTTPServer.server_bind()` 末尾要算 `socket.getfqdn(host)`，而 `getfqdn("0.0.0.0")` 会把主机名交给 `socket.gethostbyaddr()`，CPython 用 `idna` codec 解析这个参数。OpenWrt 的 `python3-light` 把 `encodings.idna` 拆了出去，于是直接 `LookupError`。

注意它**不是 `OSError`**，`getfqdn` 内部的 `except error` 抓不到，所以和端口、和 DNS 配置都无关，表现就是 bind 阶段崩溃。`LanlogHTTPServer` 已自行实现 `server_bind()`，不调用 `getfqdn`，因此不需要额外装包。

确认是不是这个原因：

```sh
python3 /usr/lib/lanlog/lanlog.py                       # 前台跑一次，Ctrl-C 退出，直接看异常
python3 -c "import socket; print(socket.getfqdn('0.0.0.0'))" # 报 LookupError 即是
```

急着用也可以 `apk add python3-codecs` / `opkg install python3-codecs` 补上 codec，升级到最新版更省事。

**② 端口被别的进程占用（`OSError: [Errno 98] Address already in use`）**

崩溃或换版本留下的孤儿进程 procd 不认领，`restart` 杀不掉，新实例抢不到端口。安装脚本会先清理残留进程；端口仍被别的程序占着，就自动改用下一个空闲端口并写回 UCI。

手动排查占用者（路由器上通常没有 `lsof`）：

```sh
netstat -lntp 2>/dev/null | grep 8765
ps w | grep [l]anlog
grep -n ":223D " /proc/net/tcp     # 8765 = 0x223D，状态 0A = LISTEN
```

确认后二选一：`kill` 掉占用进程，或者换端口：

```sh
uci set lanlog.main.port=8766 && uci commit lanlog && /etc/init.d/lanlog restart
```

> 日志每行都带 `[lanlog]` 前缀。procd 把 stdout 记成 `python3[pid]`，
> 不带前缀的话 `logread -e lanlog` 会把 `OSError:` / `LookupError:` 这些
> 不含 `lanlog` 的行过滤掉，只剩没头没尾的堆栈。

### 服务起不来

```sh
/etc/init.d/lanlog status
logread -e lanlog
```

常见原因是解释器路径变化（重装 Python、换固件）。服务脚本优先用 `uci get lanlog.main.python` 记录的路径，失效时回退到 PATH 中的 `python3`；也可手动指定：

```sh
uci set lanlog.main.python=/usr/bin/python3.11
uci commit lanlog && /etc/init.d/lanlog restart
```

## 已知限制

1. **时间精度**等于采集周期（默认 10 秒），断开时间最多滞后「一个宽限期 + 一个周期」（默认 60 + 10 秒）。
2. **无法补记历史**：设备首次被发现时才写 `first_seen`，此前的连接无从得知。
3. **停机期间的上下线无法补记**：重启或断电时发生的连断不会出现在事件流里；重启后仍在线且在会话表中的设备会延续为同一条会话。
4. **旧库自动迁移**：若数据库来自含流量统计的早期构建，首次启动会丢弃 `samples` 表与流量字段，保留设备、别名与会话历史。

## 目录结构

```
lanlog/
├── lanlog.py          # 服务主程序（采集 + 存储 + API）
├── web/index.html       # 单页前端（?embed=1 时隐藏顶栏供 LuCI 内嵌）
├── etc/lanlog.init    # procd 服务脚本 → /etc/init.d/lanlog
├── etc/lanlog.config  # 默认配置 → /etc/config/lanlog
├── luci/                # luci-app-lanlog 的安装树
│   ├── usr/share/luci/menu.d/luci-app-lanlog.json   # 状态 → 设备记录
│   ├── usr/share/rpcd/acl.d/luci-app-lanlog.json    # 读 uci lanlog 的权限
│   └── www/luci-static/resources/view/lanlog/status.js
├── build/               # 打包：ipk / apk / .run
│   ├── build.sh         # 入口：--ipk / --apk / --run / --all
│   ├── mkipk.py         # 生成 .ipk（手写 ar，不依赖 binutils）
│   ├── verify-ipk.py    # 校验包结构与可执行位
│   ├── run-header.sh    # .run 的自解压脚本模板
│   └── scripts/         # 安装/卸载钩子
├── docs/                # 界面截图
├── install.sh           # 源码安装
├── uninstall.sh         # 源码卸载
├── get.sh               # 在线一键安装引导脚本
├── LICENSING.md         # 双许可说明（MIT 或 GPL-2.0，二选一）
├── LICENSE-MIT          # MIT 全文
├── LICENSE-GPL-2.0      # GPL-2.0 全文
└── .github/workflows/   # release.yml：打标签自动发版
```

运行时目录：`/usr/lib/lanlog`（程序）、`/etc/lanlog/lanlog.db`（数据）。
LuCI 包只写 `/usr/share/luci`、`/usr/share/rpcd`、`/www/luci-static` 三个位置，与后端解耦，可单独卸载。

## 许可证

本项目**双许可**，任选其一：

| 许可 | 适用场景 |
|---|---|
| [MIT](LICENSE-MIT) | 想最省事：自由修改、商用、闭源分发，只需保留版权声明 |
| [GPL-2.0](LICENSE-GPL-2.0) | 要把它并进 GPL 作品（如 OpenWrt / iStoreOS 固件镜像）一起分发 |

SPDX 标识：`MIT OR GPL-2.0-only`。

注意这是**二选一**，不是两个许可同时生效 —— 它们的条款互相冲突，同一份副本只能由一个许可约束。详见 [LICENSING.md](LICENSING.md)。

## 发版（维护者）

发布由 GitHub Actions 自动完成，不要手动传附件。

```sh
# 1. 改版本号（唯一需要手改的地方）
sed -i 's/^VERSION = ".*"/VERSION = "1.0.0"/' lanlog.py
git commit -am "chore(release): v1.0.0"
git push origin main

# 2. 打附注标签并推送，触发发版
git tag -a v1.0.0 -m "lanlog v1.0.0

这里写发布说明，会原样成为 Release 正文。"
git push origin v1.0.0
```

workflow 依次执行：

1. 校验标签与 `lanlog.py` 里的 `VERSION` 一致（不一致直接失败，避免发出错版本）
2. Python / shell 语法检查、JSON 校验 + mock 数据源冒烟测试
3. `build/build.sh --ipk` → 两个 `arch=all` 的 `.ipk`（opkg，24.10 及更早）
4. 在 `alpine:3.23` 容器里 `build/build.sh --apk` → 两个 `.apk`（APKv3，25.12+）。25.12 的包是 ADB 容器，**只能由 `apk mkpkg` 生成**，手工拼 tar/gzip 是不行的
5. `build/build.sh --run` → `lanlog-<版本>.run`，内含四个包 + 一份源码树（包管理器失败时兜底）
6. `verify-ipk.py` 校验 control 字段、conffile 标记、文件权限、无 CRLF；再解出 `.run` 的负载逐项核对
7. `git archive` 打包 `lanlog.tar.gz`（顶层 `lanlog/`，LF，可复现）并校验关键文件
8. 生成 `sha256sum`、`SHA256SUMS`，创建 Release 上传全部附件

本地只想验证包结构，不必跑完整 CI：

```sh
sh build/build.sh --ipk        # 需要 python3
python3 build/verify-ipk.py dist/lanlog_<版本>_all.ipk --name lanlog \
  --version <版本> --depends "python3-light, python3-sqlite3, python3-email, python3-urllib" \
  --conffile /etc/config/lanlog
```

`--apk` 需要 apk-tools 3（Alpine 3.23 容器或 OpenWrt 构建树），路由器自带的 `apk` 没有 `mkpkg` 子命令。

注意事项：

- 附件名**必须**保持 `lanlog.tar.gz` —— `get.sh` 依赖 `releases/latest/download/lanlog.tar.gz` 这个固定路径。
- `.run` 文件名带版本号（`lanlog-1.2.0.run`），Release 说明里的下载链接会拼上当前版本，改版时不需要手改。
- 只想验证构建不发布，可在 Actions 页面手动触发（`workflow_dispatch`），此时跳过版本比对与发布，但仍会走完整的双格式打包与校验。
- 标签注释即发布说明，写清楚改了什么。
