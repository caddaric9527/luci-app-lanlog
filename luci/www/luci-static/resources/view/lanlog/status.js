'use strict';
/* SPDX-License-Identifier: MIT */
/* Copyright (c) 2026 caddaric <https://github.com/caddaric9527> */

/*
 * 状态 → 设备记录
 *
 * 这里用原生表格直接渲染文字，不用 iframe 内嵌 Web 界面：内嵌页面在开认证后
 * 会在框里弹一次登录框，且 LuCI 走 HTTPS 时会被浏览器按混合内容拦掉。
 *
 * 取数有两条路，优先第一条：
 *   1. rpcd 后端（/usr/libexec/rpcd/lanlog）—— 路由器本机拿只读令牌请求
 *      127.0.0.1，浏览器只跟 LuCI 自己的同源接口说话。内网 HTTP、外网 HTTPS
 *      反代都能用，且不需要动反代的任何配置。
 *   2. 浏览器直连 http://<路由器>:<端口>/api/* —— 只在页面本身是 HTTP，或反代
 *      恰好把 /lanlog/ 同源转到本服务时可用，留给旧环境兜底。
 *
 * 令牌（lanlog.main.token）只允许做 GET，改别名、删除设备仍需去独立页面输密码。
 */

'require view';
'require uci';
'require poll';
'require fs';
'require rpc';

var REFRESH = 10;
var EVENT_LIMIT = 15;

/* rpcd 后端声明。方法是 /usr/libexec/rpcd/lanlog 里的 status。 */
var callStatus = rpc.declare({
	object: 'lanlog',
	method: 'status',
	expect: { }
});

function pad(n) {
	return (n < 10 ? '0' : '') + n;
}

function fmtTime(ts) {
	if (!ts)
		return '—';
	var d = new Date(ts * 1000);

	return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate()) +
		' ' + pad(d.getHours()) + ':' + pad(d.getMinutes()) + ':' + pad(d.getSeconds());
}

function fmtAgo(ts) {
	if (!ts)
		return '—';

	var s = Math.floor(Date.now() / 1000) - ts;

	if (s < 0)
		s = 0;
	if (s < 60)
		return s + ' 秒前';
	if (s < 3600)
		return Math.floor(s / 60) + ' 分钟前';
	if (s < 86400)
		return Math.floor(s / 3600) + ' 小时前';

	return Math.floor(s / 86400) + ' 天前';
}

function fmtDur(s) {
	if (!s || s < 0)
		return '—';
	if (s < 60)
		return s + ' 秒';

	var h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60);

	if (h > 0)
		return h + ' 小时 ' + m + ' 分';

	return m + ' 分钟';
}

function cell(text, props, label) {
	props = props || {};
	if (!props['style'])
		props['style'] = 'text-align:left';
	else if (props['style'].indexOf('text-align') < 0)
		props['style'] += ';text-align:left';

	/* 窄屏（手机竖屏）会把表格拆成卡片，每格前面用 ::before 显示列名，
	 * 列名就存在 data-label 里。 */
	if (label)
		props['data-label'] = label;

	return E('td', props, text);
}

/* 表格行变卡片：只在窄屏生效，宽屏仍是原来的表格。 */
var CSS = [
	'@media screen and (max-width:760px){',
	'.lanlog-tbl{display:block;width:100%}',
	'.lanlog-tbl thead{display:none}',
	'.lanlog-tbl tbody{display:block}',
	'.lanlog-tbl tbody tr{display:block;margin:0 0 .6em;padding:.5em .7em;',
	'border:1px solid rgba(128,128,128,.3);border-radius:.5em}',
	'.lanlog-tbl tbody td{display:flex;align-items:baseline;gap:.7em;border:0;',
	'padding:.15em 0;text-align:left;word-break:break-all}',
	'.lanlog-tbl tbody td[data-label]::before{content:attr(data-label);',
	'flex:0 0 4.8em;color:#8a8a8a;font-size:92%}',
	'.lanlog-tbl tbody td.lanlog-empty{display:block;text-align:center}',
	'}'
].join('');

return view.extend({
	load: function() {
		return uci.load('lanlog');
	},

	render: function() {
		var port = uci.get('lanlog', 'main', 'port') || '8765';
		var token = uci.get('lanlog', 'main', 'token') || '';
		var pass = uci.get('lanlog', 'main', 'password') || '';
		/* 兜底路径（仅在 rpcd 后端不可用时才会走到）：
		 *   PROXY  —— 同源相对路径，靠反代把 /lanlog/ 转到本服务；页面是
		 *             HTTPS 时这是唯一可行的浏览器直连方式。
		 *   direct —— 直连端口，只在页面本身是 HTTP 时允许。
		 * 具体用哪个由 detect() 探测后决定，优先同源。 */
		var PROXY = '/lanlog';
		var direct = 'http://' + window.location.hostname + ':' + port;
		/* 反代把本服务挂在独立 HTTPS 子域名上时（frp、纯端口映射的场景），
		 * 在 uci 里填 lanlog.main.weburl，这里就多一个候选；同源子路径做不到
		 * 时才需要它。 */
		var weburl = (uci.get('lanlog', 'main', 'weburl') || '').replace(/\/+$/, '');
		var base = null;
		/* 本机有没有射频，由 rpcd 后端告知；没有就藏掉「接入」列（全是「有线」没意义）。 */
		var showWifi = true;

		var noticeEl = E('div', {});
		var summaryEl = E('p', { 'class': 'cbi-section-descr' }, '正在连接…');
		var devBody = E('tbody', {});
		var evBody = E('tbody', {});
		var footEl = E('p', { 'class': 'cbi-section-descr' }, '');

		function api(path) {
			var url = base + path + (path.indexOf('?') >= 0 ? '&' : '?') +
				't=' + encodeURIComponent(token);

			return fetch(url, { credentials: 'omit', cache: 'no-store' })
				.then(function(r) {
					if (!r.ok)
						throw new Error('HTTP ' + r.status);
					return r.json();
				});
		}

		function showNotice(msg, kind) {
			noticeEl.innerHTML = '';
			noticeEl.appendChild(E('p', {
				'class': 'alert-message ' + (kind === 'success' ? 'success' : 'warning')
			}, msg));
		}

		function clearNotice() {
			noticeEl.innerHTML = '';
		}

		/* 逐个探测候选路径，返回第一个能响应 /api/health 的。health 是公开
		 * 接口，不需要令牌，用来看「这条路径能不能通到服务」。 */
		function detect() {
			var cands = [];

			if (weburl)
				cands.push(weburl);

			cands.push(PROXY);

			/* HTTPS 页面里直连端口一定被浏览器拦掉，试都不必试；
			 * HTTP 页面则允许，作为没配反代时的后备。 */
			if (window.location.protocol !== 'https:')
				cands.push(direct);

			return cands.reduce(function(prev, cand) {
				return prev.then(function(found) {
					if (found)
						return found;

					return fetch(cand + '/api/health', { credentials: 'omit', cache: 'no-store' })
						.then(function(r) { return r.ok ? cand : null; })
						.catch(function() { return null; });
				});
			}, Promise.resolve(null));
		}

		function showNoRoute() {
			var isHttps = window.location.protocol === 'https:';
			var msg = isHttps
				? '读不到数据：当前页面是 HTTPS，浏览器不允许它直接访问 http://' +
					window.location.hostname + ':' + port + '（混合内容限制）。'
				: '读不到数据：http://' + window.location.hostname + ':' + port +
					' 无响应，确认服务已启动、端口正确。';

			noticeEl.innerHTML = '';
			noticeEl.appendChild(E('p', { 'class': 'alert-message warning' }, [ msg ]));
			noticeEl.appendChild(E('p', { 'class': 'cbi-section-descr' }, [
				'正常情况下本页经 rpcd 由路由器本机取数，不受这里影响 —— 出现这条提示说明 ' +
					'rpcd 后端没有注册上（2.1.0 起随 luci-app-lanlog 一起安装）。先试：',
				E('br'),
				E('code', { 'style': 'user-select:all' },
					'/etc/init.d/rpcd restart && ubus list | grep lanlog'),
				E('br'),
				'仍然没有，就是包没升到 2.1.0。',
				E('br'),
				'临时办法：让反向代理把 ' + PROXY + '/ 转到 ' + direct + '/，nginx 在对应 server 段加一行：',
				E('br'),
				E('code', { 'style': 'user-select:all' },
					'location ' + PROXY + '/ { proxy_pass ' + direct + '/; }'),
				E('br'),
				'或者把本服务暴露成独立子域名，再设 lanlog.main.weburl=https://你的子域名。',
				E('br'),
				'这些都不用重启 lanlog，改完刷新本页即可。'
			]));
		}

		function renderSummary(s) {
			summaryEl.textContent = '在线 ' + (s.online || 0) + ' / 共 ' + (s.devices || 0) +
				' 台 · 今日上线 ' + (s.today_connects || 0) + ' 次 · 断开 ' +
				(s.today_disconnects || 0) + ' 次 · 今日新设备 ' +
				(s.today_new_devices || 0) + ' 台 · 历史会话 ' +
				(s.total_sessions || 0) + ' 条 · 版本 ' + (s.version || '?');
		}

		function renderDevices(list) {
			list = list.slice(0).sort(function(a, b) {
				if (!!a.online !== !!b.online)
					return a.online ? -1 : 1;
				return String(a.name || a.mac).localeCompare(String(b.name || b.mac));
			});

			devBody.innerHTML = '';

			if (!list.length) {
				devBody.appendChild(E('tr', {}, [
					cell('暂无设备记录', {
						'colspan': showWifi ? 7 : 6,
						'class': 'lanlog-empty',
						'style': 'text-align:center;color:#888'
					})
				]));
				return;
			}

			list.forEach(function(d) {
				var label = d.name || d.hostname || d.mac;
				var extra = (d.alias && d.alias !== label) ? '（' + d.alias + '）' : '';
				var link = d.wireless ?
					('无线' + (d.signal ? ' ' + d.signal + ' dBm' : '')) :
					'有线';
				var tds = [
					cell(d.online ? '● 在线' : '○ 离线', {
						'style': d.online ? 'color:#2e9e44;white-space:nowrap' : 'color:#999;white-space:nowrap'
					}, '状态'),
					cell(label + extra, { 'style': 'word-break:break-all' }, '设备'),
					cell(d.ip || '—', {}, 'IP'),
					cell(d.mac, { 'style': 'font-family:monospace;white-space:nowrap' }, 'MAC')
				];

				/* 本机没有射频（例如外挂一台无线路由器当 AP）时这列全是「有线」，
				 * 没有信息量，直接不显示这一列。 */
				if (showWifi)
					tds.push(cell(link, {}, '接入'));

				tds.push(cell(fmtAgo(d.last_seen), { 'title': fmtTime(d.last_seen) }, '最后在线'));
				tds.push(cell(String(d.sessions || 0), {}, '会话'));

				devBody.appendChild(E('tr', {}, tds));
			});
		}

		function renderEvents(list) {
			evBody.innerHTML = '';

			if (!list.length) {
				evBody.appendChild(E('tr', {}, [
					cell('暂无连接事件', {
						'colspan': 5,
						'class': 'lanlog-empty',
						'style': 'text-align:center;color:#888'
					})
				]));
				return;
			}

			list.forEach(function(e) {
				var on = (e.type === 'connect');

				evBody.appendChild(E('tr', {}, [
					cell(fmtTime(e.ts), { 'style': 'white-space:nowrap' }, '时间'),
					cell(on ? '连接' : '断开', {
						'style': on ? 'color:#2e9e44' : 'color:#c0442b'
					}, '事件'),
					cell(e.name || e.mac || '—', { 'style': 'word-break:break-all' }, '设备'),
					cell(e.ip || '—', {}, 'IP'),
					cell(on ? '—' : fmtDur(e.duration), {}, '在线时长')
				]));
			});
		}

		/* 两条取数路径共用同一套渲染。 */
		function paint(sum, dev, ev) {
			clearNotice();
			renderSummary(sum || {});
			renderDevices((dev && dev.devices) || []);
			renderEvents((ev && ev.events) || []);
		}

		function stamp(via) {
			footEl.textContent = '最后刷新 ' + fmtTime(Math.floor(Date.now() / 1000)) +
				'，每 ' + REFRESH + ' 秒自动刷新，' + via +
				'。改名与删除请在新窗口打开完整界面。';
		}

		/* 首选：rpcd 后端。取数在路由器本机完成，浏览器不直连端口，所以
		 * HTTPS 页面（外网反代）也不会被混合内容限制挡住。 */
		function refreshRpcd() {
			return callStatus().then(function(res) {
				if (!res || !res.ok) {
					summaryEl.textContent = '';
					if (!token)
						showNotice('缺少只读令牌，状态页无法取数据。在路由器上执行：' +
							'uci set lanlog.main.token="$(tr -dc A-Za-z0-9 < /dev/urandom | ' +
							'head -c 24)" && uci commit lanlog && /etc/init.d/lanlog restart');
					else
						showNotice('服务在跑，但取数被拒（令牌可能已失效）。核对 ' +
							'uci get lanlog.main.token，改过密码或令牌后需要重启服务。');
					return;
				}

				paint(res.summary, res.devices, res.events);
				stamp('经 rpcd 由路由器本机读取');
			}).catch(function(e) {
				showNotice('读取失败：' + ((e && e.message) || e) +
					'　确认服务在跑：/etc/init.d/lanlog status');
			});
		}

		function refresh() {
			if (!token) {
				showNotice('缺少只读令牌，状态页无法取数据。在路由器上执行：' +
					'uci set lanlog.main.token="$(tr -dc A-Za-z0-9 < /dev/urandom | head -c 24)" ' +
					'&& uci commit lanlog && /etc/init.d/lanlog restart');
				return Promise.resolve();
			}

			return Promise.all([
				api('/api/summary'),
				api('/api/devices'),
				api('/api/events?limit=' + EVENT_LIMIT)
			]).then(function(r) {
				paint(r[0], r[1], r[2]);
				stamp('浏览器直连 ' + base);
			}).catch(function(e) {
				var msg = String((e && e.message) || e);

				if (msg.indexOf('401') >= 0) {
					showNotice('令牌不被接受（401）。核对 uci get lanlog.main.token 与页面读到的是否一致，' +
						'改过密码或令牌后需要重启服务。');
				}
				else if (msg.indexOf('HTTP ') === 0) {
					showNotice('接口返回 ' + msg + '，请检查服务状态：/etc/init.d/lanlog status');
				}
				else {
					showNotice('连不上 ' + base + ' —— 确认服务在跑（/etc/init.d/lanlog status），' +
						'端口是否被改（uci get lanlog.main.port）。');
				}
			});
		}

		/* 独立界面的密码存在 uci 里 —— 直接摆出来，省得用户为了看一次还得
		 * SSH 上去 uci get。能进这个页面的人本来就有读 lanlog 配置的权限，
		 * 显示密码没有扩大权限面。 */
		var loginEl = E('span', {});
		var resetBtn = E('button', {
			'class': 'btn cbi-button cbi-button-action',
			'style': 'margin-left:.6em;padding:1px 10px;font-size:90%',
			'click': function(ev) {
				ev.preventDefault();
				resetPassword();
			}
		}, '重置密码');

		function renderLogin() {
			loginEl.innerHTML = '';
			loginEl.appendChild(document.createTextNode('　'));

			if (pass) {
				loginEl.appendChild(document.createTextNode('访问密码：'));
				loginEl.appendChild(E('code', { 'style': 'user-select:all' }, pass));
			}
			else {
				loginEl.appendChild(document.createTextNode('未设访问密码，局域网内任何人都能打开'));
			}

			loginEl.appendChild(resetBtn);
		}

		var resetting = false;

		function resetPassword() {
			if (resetting)
				return;

			if (!window.confirm('重置访问密码？\n\n会生成新的 16 位随机密码，并立即重启 lanlog 服务。' +
					'浏览器里记住的旧密码随即失效，需要用页面上显示的新密码重新登录完整界面。'))
				return;

			resetting = true;
			resetBtn.disabled = true;
			resetBtn.textContent = '重置中…';

			/* 密码生成、写 uci、重启服务都在 init 脚本里做；这里只拿回新密码显示。
			 * ACL 只授权 /etc/init.d/lanlog reset_password 这一条命令。 */
			fs.exec('/etc/init.d/lanlog', [ 'reset_password' ]).then(function(r) {
				var out = String((r && r.stdout) || '');
				var m = out.match(/[A-Za-z0-9]{16}/);

				if ((r && r.code) || !m)
					throw new Error(((r && r.stderr) || '').trim() || ('退出码 ' + (r && r.code)));

				pass = m[0];
				renderLogin();
				showNotice('密码已重置为 ' + pass + '，完整界面需要重新登录。', 'success');
			}).catch(function(e) {
				window.alert('重置失败：' + ((e && e.message) || e));
			}).finally(function() {
				resetting = false;
				resetBtn.disabled = false;
				resetBtn.textContent = '重置密码';
			});
		}

		renderLogin();

		/* 默认指向端口直达；探测出同源反代后改写成相对路径，HTTPS 页面下
		 * 这样点开新窗口才不会又跳回 http。 */
		var openEl = E('a', {
			'href': (weburl || direct) + '/',
			'target': '_blank',
			'rel': 'noopener noreferrer'
		}, '在新窗口打开完整界面');

		/* 外网 HTTPS 又没配 weburl 时，上面这个链接指的是局域网端口，从外网点不开 ——
		 * 至少用 tooltip 说清楚，别让人以为服务挂了。 */
		if (window.location.protocol === 'https:' && !weburl)
			openEl.title = '这是局域网地址（' + direct + '），外网打不开。' +
				'把服务反代成独立域名后执行 uci set lanlog.main.weburl=https://你的域名 即可指过去。';

		/* 「接入」列在宽屏是表头、窄屏是卡片里的标签来源；没有射频时整列撤掉。 */
		var wifiTh = E('th', { 'style': 'width:7em;text-align:left' }, '接入');

		function applyWifiColumn() {
			wifiTh.style.display = showWifi ? '' : 'none';
		}

		var root = E('div', {}, [
			E('style', {}, CSS),
			noticeEl,
			E('div', { 'class': 'cbi-section' }, [
				E('h3', {}, '概览'),
				summaryEl
			]),
			E('div', { 'class': 'cbi-section' }, [
				E('h3', {}, '设备'),
				E('table', { 'class': 'table lanlog-tbl', 'style': 'width:100%;text-align:left' }, [
					E('thead', {}, [
						E('tr', {}, [
							E('th', { 'style': 'width:5em;text-align:left' }, '状态'),
							E('th', { 'style': 'width:28%;text-align:left' }, '设备'),
							E('th', { 'style': 'width:11em;text-align:left' }, 'IP'),
							E('th', { 'style': 'width:12em;text-align:left' }, 'MAC'),
							wifiTh,
							E('th', { 'style': 'width:8em;text-align:left' }, '最后在线'),
							E('th', { 'style': 'width:4em;text-align:left' }, '会话')
						])
					]),
					devBody
				])
			]),
			E('div', { 'class': 'cbi-section' }, [
				E('h3', {}, '最近事件'),
				E('table', { 'class': 'table lanlog-tbl', 'style': 'width:100%;text-align:left' }, [
					E('thead', {}, [
						E('tr', {}, [
							E('th', { 'style': 'width:11em;text-align:left' }, '时间'),
							E('th', { 'style': 'width:4em;text-align:left' }, '事件'),
							E('th', { 'style': 'width:28%;text-align:left' }, '设备'),
							E('th', { 'style': 'width:11em;text-align:left' }, 'IP'),
							E('th', { 'style': 'width:8em;text-align:left' }, '在线时长')
						])
					]),
					evBody
				])
			]),
			E('div', { 'class': 'cbi-section' }, [
				footEl,
				E('p', { 'class': 'cbi-section-descr' }, [
					openEl,
					loginEl,
					'（改名、删除设备在那里操作）'
				])
			])
		]);

		/* 先问 rpcd：这条路径与外网 HTTPS、反代怎么配都无关，是唯一稳的一条。
		 * 只有 rpcd 后端不存在（例如浏览器缓存了旧版资源、或只装了旧包）时，
		 * 才退回浏览器直连 —— 那条路在 HTTPS 页面下本来就走不通。 */
		callStatus().then(function(res) {
			if (!res)
				throw new Error('rpcd: 无返回');

			var p = res.port || port;

			showWifi = !!res.wireless;
			applyWifiColumn();

			openEl.href = (weburl || ('http://' + window.location.hostname + ':' + p)) + '/';
			refreshRpcd();
			poll.add(refreshRpcd, REFRESH);
		}).catch(function() {
			detect().then(function(found) {
				if (!found) {
					/* 两条路都不通：说清楚是混合内容还是服务没起，并给出反代写法 */
					summaryEl.textContent = '';
					showNoRoute();
					return;
				}

				base = found;
				openEl.href = base + '/';
				refresh();

				if (token)
					poll.add(refresh, REFRESH);
			});
		});

		return root;
	},

	handleSaveApply: null,
	handleSave: null,
	handleReset: null
});
