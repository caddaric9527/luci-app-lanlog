# lanlog

**iStoreOS / OpenWrt 上的设备连接与断开时间记录工具。**

谁在什么时间连上、什么时间断开、在线多久 —— 只记这些，**不采集任何流量数据**。

单文件 Python 服务 + 内置 Web 界面，另附一个 20 行的 LuCI 入口（**状态 → 设备记录**）。无外部数据库、无 CDN 依赖，断网环境照常使用。

> **关于名字**：`lanlog` = LAN + log。仓库叫 `luci-app-lanlog`，是沿用 OpenWrt 的包命名习惯（`luci-app-<名字>` 与守护进程同名）；**软件本身、服务名、命令都还是 `lanlog`**。

[![release](https://img.shields.io/github/v/release/caddaric9527/luci-app-lanlog?style=flat-square&color=38bdf8)](https://github.com/caddaric9527/luci-app-lanlog/releases)
[![license](https://img.shields.io/badge/license-MIT-blue?style=flat-square)](LICENSE-MIT)
[![platform](https://img.shields.io/badge/platform-OpenWrt%20%7C%20iStoreOS-00a0e9?style=flat-square)](#环境要求)
[![python](https://img.shields.io/badge/python-3.7%2B-3776ab?style=flat-square&logo=python&logoColor=white)](#环境要求)

<p align="center">
  <img src="docs/screenshot.png" width="900" alt="lanlog 主界面：左侧设备列表，右侧上下线事件流">
</p>

## 特性

| | |
|---|---|
| **上下线事件** | 每台设备每次上线、下线的时间点，形成完整事件流 |
| **在线时长** | 本次已在线多久，历史每次连接又持续了多久 |
| **会话历史** | 按设备查看全部连接记录，含起止时间与时长 |
| **实时状态** | 是否在线、接入方式（无线 / 有线）、信号强度、当前 IP |
| **今日概览** | 今日上线次数、下线次数、新增设备数 |
| **设备别名** | 给 MAC 起中文名（如「客厅电视」），重启后保留 |
| **自动清理** | 会话记录默认保留 90 天，到期自动删除 |
| **LuCI 入口** | 可选包，在「状态」菜单内嵌完整界面，不装也不影响使用 |

界面为单页应用：左侧设备列表（可搜 MAC / IP / 名称），右侧按时间倒序的事件流，每 5 秒自动刷新。

<details>
<summary>设备详情页截图</summary>

<p align="center">
  <img src="docs/device-detail.png" width="760" alt="设备详情：连接历史与会话时长">
</p>

</details>

## 快速开始

三种方式任选，装完都能直接访问 Web 界面；装了 LuCI 的机器还会在 **状态 → 设备记录** 多一个入口。

> 首装会**自动生成 16 位访问密码**并打印一次（`uci get lanlog.main.password` 随时可查）。网页登录**只要密码、不要用户名**，输对了记 30 天；不想要密码加 `--no-auth`。

### 方式一：单文件安装包（推荐）

自动识别 `opkg` / `apk`，装依赖、注册服务、加 LuCI 菜单一步到位：

```sh
wget -O /tmp/lanlog.run \
  https://github.com/caddaric9527/luci-app-lanlog/releases/latest/download/lanlog-2.1.0.run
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

### 方式二：包管理器（ipk / apk）

适合已配好软件源、想统一管理的场景。两个包都是 `arch=all`，aarch64 / x86_64 / mips 通用。

```sh
# OpenWrt 24.10 及更早（opkg）
opkg install lanlog_2.1.0_all.ipk luci-app-lanlog_2.1.0_all.ipk

# OpenWrt 25.12+（apk-tools 3，未签名包需 --allow-untrusted）
apk add --allow-untrusted lanlog-2.1.0-r1.apk luci-app-lanlog-2.1.0-r1.apk
```

| 包 | 内容 | 依赖 |
|---|---|---|
| `lanlog` | 后端服务 + Web 界面 + `/etc/init.d/lanlog` | `python3-light` `python3-sqlite3` `python3-email` `python3-urllib` |
| `luci-app-lanlog` | 只在「状态」加菜单入口，不用 LuCI 可不装 | `luci-base` `lanlog` |

`/etc/config/lanlog` 已标记为 conffile，升级不会覆盖你改过的端口等配置。

### 方式三：源码 / 一键脚本

```sh
curl -fsSL https://raw.githubusercontent.com/caddaric9527/luci-app-lanlog/main/get.sh | sh
```

`get.sh` 依次执行：检查 root → 下载最新 Release 源码包 → 校验 SHA256 → 解压到 `/tmp` → 调用 `install.sh` → 清理。任何一步失败立刻中止，不留半装状态。参数写在 `sh -s --` 之后：

```sh
GET=https://raw.githubusercontent.com/caddaric9527/luci-app-lanlog/main/get.sh
curl -fsSL $GET | sh -s -- --port 9000                # 换端口
curl -fsSL $GET | sh -s -- --password 'your-password' # 指定访问密码
curl -fsSL $GET | sh -s -- --mock                     # 模拟数据预览界面
```

离线安装：把仓库整个传到路由器（如 `/tmp/lanlog`），`cd /tmp/lanlog && sh install.sh`。

> 一键脚本的实质是执行远端代码，介意可先 `curl -fsSL …/get.sh | less` 看一眼，或下载包手工装并结合 Release 页的 SHA256 自行校验。

### LuCI 入口

装了 `luci-app-lanlog` 后，**状态 → 设备记录** 会用原生表格列出概览、设备清单和最近事件 —— 纯文字渲染，不是 iframe，登录 LuCI 点开就能看，不会再弹一次密码框。

- 取数经 **rpcd 后端**在本机完成（`/usr/libexec/rpcd/lanlog`），凭据是 UCI 里的只读令牌 `lanlog.main.token`（自动生成，**只放行 GET**）；每 10 秒刷新，端口实时读 UCI
- 浏览器不直连服务端口，所以**外网用 HTTPS 域名访问 LuCI 也能正常显示**，不用给反代加路径转发
- 改名、删除设备这类写操作仍要去独立页面：底部「在新窗口打开完整界面」旁边**直接标出访问密码**，不用 SSH 上去查
- 密码旁的「重置密码」按钮会生成 16 位随机密码、写入 UCI 并重启服务，新密码立即显示；等价命令 `/etc/init.d/lanlog reset_password`。LuCI 侧只被授权执行这一条命令

### 卸载

```sh
opkg remove luci-app-lanlog lanlog   # 24.10 及更早
apk del luci-app-lanlog lanlog       # 25.12+

sh uninstall.sh                      # 脚本装的：移除程序，保留数据与配置
sh uninstall.sh -p                   # 连数据一起删
```

## 环境要求

| 项目 | 要求 |
|---|---|
| 系统 | iStoreOS / OpenWrt 21.02+（`opkg` 与 `apk` 都支持） |
| 运行时 | `python3-light`、`python3-sqlite3`、`python3-email`、`python3-urllib` |
| LuCI | 可选，需 `luci-base` |
| 内存 | 常驻约 15 MB |
| 磁盘 | 30 台设备约 1 MB / 月 |

安装脚本以**真实 `import` 通过**为判断标准，解释器能跑但缺 `sqlite3` 会自动补装。四个包缺一不可：OpenWrt 把 `sqlite3`、`email`、`urllib` 从 `python3-light` 拆了出去，而 `http.server` 依赖 `email`，只装 `python3-light` 会在启动时报 `ModuleNotFoundError: No module named 'email'`。

## 配置

走 UCI，改完 `uci commit` 再重启服务生效：

| 选项 | 默认 | 说明 |
|---|---|---|
| `lanlog.main.enabled` | `1` | 是否启用（`0` 不启动） |
| `lanlog.main.port` | `8765` | Web 与 API 端口 |
| `lanlog.main.host` | `0.0.0.0` | 监听地址 |
| `lanlog.main.lan` | `br-lan` | LAN 网桥名 |
| `lanlog.main.interval` | `10` | 采集周期（秒），最小 3 |
| `lanlog.main.offline_grace` | `60` | 离线判定宽限（秒），避免漫游抖动误判 |
| `lanlog.main.password` | 随机 | 访问密码，留空则关闭认证；**不要含空格**（服务脚本按空格分词） |
| `lanlog.main.token` | 随机 | 只读令牌，供 LuCI 取数；留空则状态页无数据 |
| `lanlog.main.weburl` | 空 | 完整界面的外部地址，只影响状态页里「在新窗口打开」的链接，见[反向代理](#反向代理外网访问) |
| `lanlog.main.mock` | `0` | `1` = 模拟数据 |
| `lanlog.main.python` | `/usr/bin/python3` | 解释器路径，失效时回退 PATH 中的 `python3` |

```sh
uci set lanlog.main.port=9000 && uci commit lanlog && /etc/init.d/lanlog restart
```

**运维命令**

```sh
/etc/init.d/lanlog status                    # 运行状态
/etc/init.d/lanlog reset_password            # 重置密码，新密码打印到屏幕
logread -e lanlog                            # 上下线日志
wget -qO- http://127.0.0.1:8765/api/health   # 健康检查（公开接口）
sqlite3 /etc/lanlog/lanlog.db '.tables'      # 直接看库（需 sqlite3-cli）
```

## 隐私与访问控制

记录的是「谁在什么时间连上网、在线多久」—— 设备名单加作息规律，等于把全家的生活节奏摊开。所以首装默认开密码保护。

登录只要密码，**没有用户名**：打开页面就是一个密码框，输对记 30 天，右上角「退出登录」可立即结束。密码走 **HTTP 明文**提交，挡的是「同网段随手点开看一眼」，挡不住抓包 —— 别和别处复用，也别设成一两位。要更强的隔离，见下面第 2、3 种。

```sh
# 改密码（改完所有已登录会话立即失效）；忘了就在路由器上跑 reset_password
uci set lanlog.main.password='换成一个长密码' && uci commit lanlog && /etc/init.d/lanlog restart

# 关闭认证：局域网内任何设备知道地址就能看全部记录
uci set lanlog.main.password='' && uci commit lanlog && /etc/init.d/lanlog restart
```

### 1. 只监听回环（最严）

```sh
uci set lanlog.main.host='127.0.0.1' && uci commit lanlog && /etc/init.d/lanlog restart
# 从自己电脑建隧道，再开 http://127.0.0.1:8765
ssh -L 8765:127.0.0.1:8765 root@192.168.1.1   # 192.168.1.1 换成你自己的路由器地址
```

这种模式下 LuCI 状态页会提示连不上 —— 端口只在路由器本机可达，浏览器在你电脑上，够不到。

### 2. 防火墙限制来源

```sh
uci add firewall rule
uci set firewall.@rule[-1].name='lanlog-allow'
uci set firewall.@rule[-1].src='lan'
uci set firewall.@rule[-1].src_ip='192.168.1.100'   # 只放行这一台设备，换成你自己的客户端 IP
uci set firewall.@rule[-1].proto='tcp'
uci set firewall.@rule[-1].dest_port='8765'
uci set firewall.@rule[-1].target='ACCEPT'
uci commit firewall && /etc/init.d/firewall restart
```

要配合 `lan` 区域 input 为 `DROP` 才有效；默认 input `ACCEPT` 时单加这条拦不住别人。

### 3. 验证是否生效

```sh
B=http://192.168.1.1:8765   # 换成你自己的路由器地址
curl -s -o /dev/null -w '%{http_code}\n' $B/                   # 200，页面公开（要显示密码框）
curl -s -o /dev/null -w '%{http_code}\n' $B/api/summary        # 401，数据需登录

curl -s -c /tmp/ll.jar -o /dev/null -w '%{http_code}\n' -X POST \
  -d "{\"password\":\"$(uci get lanlog.main.password)\"}" $B/api/login   # 200
curl -s -b /tmp/ll.jar -o /dev/null -w '%{http_code}\n' $B/api/summary  # 200

T="$(uci get lanlog.main.token)"
curl -s -o /dev/null -w '%{http_code}\n' "$B/api/summary?t=$T"                    # 200
curl -s -o /dev/null -w '%{http_code}\n' -X POST "$B/api/alias?t=$T" -d '{}'       # 401
```

令牌只存在 UCI 里，能读它的只有登录 LuCI 的人，所以「LuCI 里能看」= 「有令牌」。怀疑泄漏就换一个：

```sh
uci set lanlog.main.token="$(tr -dc A-Za-z0-9 < /dev/urandom | head -c 24)"
uci commit lanlog && /etc/init.d/lanlog restart
```

## 反向代理（外网访问）

### LuCI 状态页：不用改反代

状态页的数据由 **rpcd 后端**（`/usr/libexec/rpcd/lanlog`）在路由器本机取：它用 UCI 里的只读令牌请求 `127.0.0.1:8765`，浏览器只跟 LuCI 自己的同源接口通信。所以无论你是内网 HTTP、外网 HTTPS 反代，还是整域名映射，**都不用额外配置**，也不会被混合内容限制挡住。

出问题先确认后端注册上了：

```sh
ubus list | grep lanlog      # 正常应输出 lanlog
/etc/init.d/rpcd restart     # 没有就重启（rpcd 只在启动时扫插件目录）
```

### 独立界面：反代到端口即可

独立界面是普通 HTTP 服务，反代写法和别的服务一样，把域名/端口指到 `8765` 就行：

```nginx
server {
    listen 443 ssl;
    server_name lanlog.example.com;

    location / {
        proxy_pass http://192.168.1.1:8765;   # 换成你的路由器地址
        proxy_set_header Host $host;
    }
}
```

```caddy
# Caddy
lanlog.example.com {
    reverse_proxy 192.168.1.1:8765
}
```

在路由器上用 Lucky、Nginx Proxy Manager 之类做反代同理：**域名 → `http://<路由器>:8765`**，根路径，不加前缀。

想让状态页底部的「在新窗口打开完整界面」直接跳到这个域名，再填一下 `weburl`（不填则指向局域网地址）：

```sh
uci set lanlog.main.weburl='https://lanlog.example.com'
uci commit lanlog
```

不用重启服务，刷新状态页生效。

### 兼容旧式同源子路径

仍然可以把服务挂在 LuCI 同域名的子路径下（2.0.x 的写法，现在一般不需要）——服务端认 `/lanlog` 前缀，反代原样转发或剥掉前缀都能用：

```nginx
location /lanlog/ {
    proxy_pass http://192.168.1.1:8765/;   # 末尾斜杠会剥掉前缀
    proxy_set_header Host $host;
}
```

验证一下（把地址换成你的域名）：

```sh
curl -s -o /dev/null -w '%{http_code}\n' https://wrt.example.com/lanlog/api/health   # 200
```

## HTTP API

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/health` | 版本、是否 mock、采集周期、是否设了密码；**公开** |
| POST | `/api/login` | `{"password":".."}` 换登录 Cookie（30 天） |
| POST | `/api/logout` | 清除登录 Cookie |
| GET | `/api/summary` | 在线数、今日上/下线次数、新增设备数 |
| GET | `/api/devices` | 设备列表（在线状态、接入方式、会话时长） |
| GET | `/api/events?limit=60` | 上下线事件流 |
| GET | `/api/sessions?mac=` | 单设备连接历史 |
| POST | `/api/alias` | `{"mac":"..","alias":"客厅电视"}` 设置别名 |
| POST | `/api/forget` | `{"mac":".."}` 删除该设备全部记录 |

认证是「一个密码 + 签名 Cookie」：登录成功回 `lanlog_sid`（HttpOnly，30 天），之后浏览器自动带上；签名密钥由密码派生，**改密码即作废所有旧 Cookie**。

三处例外：`/api/health` 公开（只回版本与开关）；静态页面公开（否则密码框都加载不出来，数据全在 `/api/` 后面）；`?t=<只读令牌>` 可读 GET，**不能用于 POST**。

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

- **无线**：每 `interval` 秒跑 `iw dev <if> station dump`，客户端出现即在线；消失超过 `offline_grace` 秒判离线。顺带读 `signal` 用于展示信号强度，**不读任何字节计数**。
- **有线**：读 dnsmasq 的 `/tmp/dhcp.leases`，交叉校验 `ip neigh` 的 ARP 状态。
- **会话**：一次「上线 → 下线」记一条。宽限期内重新出现（如 Wi-Fi 漫游）不重建，避免碎片记录；进程重启会接管未关闭的会话，不把同一段在线拆成两条。

## 故障排查

| 现象 | 原因 | 处理 |
|---|---|---|
| `opkg: not found` | 25.12 起换成 `apk` | 脚本自动判断；手动见下 |
| `ModuleNotFoundError: No module named 'email'` | 少装拆分包 | 补齐四个 python3 包 |
| `Command failed: Not found` | 服务未运行时执行 stop | 良性提示，服务通常在跑 |
| `/etc/init.d/lanlog: Permission denied` | 1.0.1 及更早的 apk 包漏了可执行位 | 升级，或 `chmod 755 /etc/init.d/lanlog /usr/lib/lanlog/lanlog.py` |
| crash loop + `LookupError: unknown encoding: idna` | 精简 Python 缺 `encodings.idna` | 升级到最新版（已绕开），或补 `python3-codecs` |
| crash loop + `Errno 98` | 端口被占用 | 杀掉占用者或换端口 |
| 页面打不开、进程却在 | 解释器路径失效 | `uci set lanlog.main.python=...` |
| LuCI 提示「缺少只读令牌」 | 从 1.0.3 及更早升级上来，token 还是空 | 按上文重置令牌后重启服务 |
| LuCI 提示「令牌不被接受（401）」 | 改了令牌没重启，或浏览器缓存旧页面 | 重启服务后刷新，仍不行核对 `uci get lanlog.main.token` |
| HTTPS 访问 LuCI 时读不到数据 | 反代没把 `/lanlog/` 转到本服务，浏览器拦了混合内容 | 按[HTTPS 反向代理](#https-反向代理)加一条转发，或设 `weburl` |

### 包管理器与依赖

`opkg` 在 25.12 起换成了 `apk`（`grep DISTRIB_RELEASE /etc/openwrt_release` 确认系统线），脚本会自动判断，手动装依赖：

```sh
opkg update && opkg install python3-light python3-sqlite3 python3-email python3-urllib  # 24.10 及更早
apk  update && apk  add     python3-light python3-sqlite3 python3-email python3-urllib  # 25.12 及以后
```

`install.sh` 失败会打印环境诊断（固件版本、包管理器、python3 路径、PATH）和最近 12 行包管理器输出，完整日志在 `/tmp/lanlog-install.log`。既无 `opkg` 也无 `apk` 的精简固件，可走 LuCI「系统 → 软件包」或 iStore 搜 `python3` 装完再跑。

### 启动时报 `Command failed: Not found`

`rc.common` 在服务**尚未运行**时执行 stop，procd 返回 `NOT_FOUND`，属良性提示，服务通常已经起来（OpenClash 等插件在 25.12 上同样如此）。安装脚本不依赖 init 退出码，以**进程是否真的存在**为判据。手动确认：

```sh
/etc/init.d/lanlog status && wget -qO- http://127.0.0.1:8765/api/health
```

### crash loop 崩在 `ThreadingHTTPServer((HOST, PORT), Handler)`

这是 `main()` 里唯一会抛异常的语句，两种原因。

**① `LookupError: unknown encoding: idna`** — `HTTPServer.server_bind()` 末尾要算 `socket.getfqdn(host)`，`getfqdn("0.0.0.0")` 会走 `gethostbyaddr()`，CPython 用 `idna` codec 解析，而 OpenWrt 的 `python3-light` 把 `encodings.idna` 拆了出去。它**不是 `OSError`**，`getfqdn` 内部的 `except error` 抓不到，所以跟端口、DNS 无关，就是 bind 阶段崩溃。`LanlogHTTPServer` 已自行实现 `server_bind()` 不调 `getfqdn`，无需装包。确认：

```sh
python3 /usr/lib/lanlog/lanlog.py                          # 前台跑一次直接看异常
python3 -c "import socket; print(socket.getfqdn('0.0.0.0'))" # 报 LookupError 即是
```

**② `OSError: [Errno 98] Address already in use`** — 崩溃或换版本留下的孤儿进程 procd 不认领，`restart` 杀不掉，新实例抢不到端口。安装脚本会先清残留，端口仍被占就自动改用下一个空闲端口并写回 UCI。手动排查（路由器上通常没有 `lsof`）：

```sh
netstat -lntp 2>/dev/null | grep 8765
ps w | grep [l]anlog
grep -n ":223D " /proc/net/tcp      # 8765 = 0x223D，状态 0A = LISTEN
```

> 日志每行都带 `[lanlog]` 前缀。procd 把 stdout 记成 `python3[pid]`，不带前缀 `logread -e lanlog` 会把 `OSError:` 这类不含 `lanlog` 的行过滤掉，只剩没头没尾的堆栈。

### 服务起不来

```sh
/etc/init.d/lanlog status; logread -e lanlog
```

常见原因是解释器路径变化（重装 Python、换固件）。服务优先用 `lanlog.main.python` 记录的路径，失效回退 PATH；也可手动指定：

```sh
uci set lanlog.main.python=/usr/bin/python3.11 && uci commit lanlog && /etc/init.d/lanlog restart
```

## 已知限制

1. **时间精度**等于采集周期（默认 10 秒），断开时间最多滞后「宽限期 + 一个周期」（默认 60 + 10 秒）。
2. **无法补记历史**：设备首次被发现时才写 `first_seen`，此前的连接无从得知。
3. **停机期间不补记**：重启或断电时的连断不会出现在事件流里；重启后仍在线的设备延续同一条会话。
4. **旧库自动迁移**：来自含流量统计的早期构建，首启会丢弃 `samples` 表与流量字段，保留设备、别名与会话历史。

## 目录结构

```
lanlog/
├── lanlog.py            # 服务主程序（采集 + 存储 + API）
├── web/index.html       # 单页前端
├── etc/lanlog.init      # procd 服务脚本 → /etc/init.d/lanlog
├── etc/lanlog.config    # 默认配置 → /etc/config/lanlog
├── luci/                # luci-app-lanlog 的安装树
│   ├── usr/share/luci/menu.d/luci-app-lanlog.json    # 状态 → 设备记录
│   ├── usr/share/rpcd/acl.d/luci-app-lanlog.json     # 读 uci lanlog 的权限
│   └── www/luci-static/resources/view/lanlog/status.js
├── build/               # 打包：ipk / apk / .run
│   ├── build.sh         # 入口：--ipk / --apk / --run / --all
│   ├── mkipk.py         # 生成 .ipk（手写 ar，不依赖 binutils）
│   ├── verify-ipk.py    # 校验包结构与可执行位
│   └── scripts/         # 安装/卸载钩子
├── docs/                # 界面截图
├── install.sh / uninstall.sh / get.sh
├── LICENSE-MIT          # MIT 许可全文
└── .github/workflows/   # release.yml：打标签自动发版
```

运行时：`/usr/lib/lanlog`（程序）、`/etc/lanlog/lanlog.db`（数据）。LuCI 包只写 `/usr/share/luci`、`/usr/share/rpcd`、`/www/luci-static`，与后端解耦，可单独卸载。

## 许可证

[MIT](LICENSE-MIT)，SPDX：`MIT`。

自由修改、商用、闭源分发都行，只需在副本中保留版权与许可声明。源码安装会把 `LICENSE-MIT` 复制到 `/usr/lib/lanlog/`，ipk / apk 包内也带同一份。

## 发版（维护者）

发布由 GitHub Actions 自动完成，不要手动传附件。

```sh
VER=2.1.0                                                  # 改成要发的版本号
sed -i "s/^VERSION = \".*\"/VERSION = \"$VER\"/" lanlog.py   # 唯一需要手改的地方
git commit -am "chore(release): v$VER" && git push origin main

git tag -a "v$VER" -m "lanlog v$VER

这里写发布说明，会原样成为 Release 正文。"
git push origin "v$VER"
```

workflow 依次：校验标签与 `VERSION` 一致 → 语法检查 + mock 冒烟测试 → `--ipk`（24.10 及更早）→ `alpine:3.23` 容器里 `--apk`（APKv3，25.12+，**只能由 `apk mkpkg` 生成**）→ `--run`（内含四个包 + 源码树兜底）→ 校验包结构、权限、无 CRLF → `git archive` 出 `lanlog.tar.gz` → 生成 SHA256 并建 Release。

本地只验包结构：

```sh
sh build/build.sh --ipk
python3 build/verify-ipk.py dist/lanlog_<版本>_all.ipk --name lanlog \
  --version <版本> --depends "python3-light, python3-sqlite3, python3-email, python3-urllib" \
  --conffile /etc/config/lanlog
```

`--apk` 需要 apk-tools 3，路由器自带的 `apk` 没有 `mkpkg` 子命令。附件名**必须**保持 `lanlog.tar.gz`（`get.sh` 依赖这个固定路径）；只想验证不发布，可在 Actions 页面手动触发 `workflow_dispatch`。
