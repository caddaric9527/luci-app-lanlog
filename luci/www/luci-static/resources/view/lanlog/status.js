'use strict';
/* SPDX-License-Identifier: MIT OR GPL-2.0-only */
/* Copyright (c) 2026 caddaric <https://github.com/caddaric9527> */

/*
 * 状态 → 设备记录
 *
 * 这里用原生表格直接渲染文字，不再用 iframe 内嵌 Web 界面：
 * 内嵌页面在开认证后会在框里弹一次登录框，且 LuCI 走 HTTPS 时会被
 * 浏览器按混合内容拦掉。
 *
 * 数据取自 http://<路由器>:<端口>/api/*，跨源请求靠 uci 里的只读令牌
 * （lanlog.main.token）放行；令牌只有登录 LuCI 的人读得到，服务端只允许
 * 它做 GET。改别名、删除设备仍需去独立页面输密码。
 */

'require view';
'require uci';
'require poll';
'require fs';

var REFRESH = 10;
var EVENT_LIMIT = 15;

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

function cell(text, props) {
	props = props || {};
	if (!props['style'])
		props['style'] = 'text-align:left';
	else if (props['style'].indexOf('text-align') < 0)
		props['style'] += ';text-align:left';

	return E('td', props, text);
}

return view.extend({
	load: function() {
		return uci.load('lanlog');
	},

	render: function() {
		var port = uci.get('lanlog', 'main', 'port') || '8765';
		var token = uci.get('lanlog', 'main', 'token') || '';
		var user = uci.get('lanlog', 'main', 'user') || '';
		var pass = uci.get('lanlog', 'main', 'password') || '';
		var base = 'http://' + window.location.hostname + ':' + port;

		/* lanlog 只提供 http；LuCI 走 https 时浏览器不允许页面发跨源 http 请求 */
		if (window.location.protocol === 'https:') {
			return E('div', { 'class': 'cbi-section' }, [
				E('p', { 'class': 'alert-message warning' }, [
					'当前 LuCI 使用 HTTPS，浏览器不允许页面内读取 HTTP 接口。' +
					'请改用 http 访问 LuCI，或在新窗口打开：' + base + '/'
				])
			]);
		}

		var noticeEl = E('div', {});
		var summaryEl = E('p', { 'class': 'cbi-section-descr' }, '正在读取…');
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
					cell('暂无设备记录', { 'colspan': 7, 'style': 'text-align:center;color:#888' })
				]));
				return;
			}

			list.forEach(function(d) {
				var label = d.name || d.hostname || d.mac;
				var extra = (d.alias && d.alias !== label) ? '（' + d.alias + '）' : '';
				var link = d.wireless ?
					('无线' + (d.signal ? ' ' + d.signal + ' dBm' : '')) :
					'有线';

				devBody.appendChild(E('tr', {}, [
					cell(d.online ? '● 在线' : '○ 离线', {
						'style': d.online ? 'color:#2e9e44;white-space:nowrap' : 'color:#999;white-space:nowrap'
					}),
					cell(label + extra, { 'style': 'word-break:break-all' }),
					cell(d.ip || '—'),
					cell(d.mac, { 'style': 'font-family:monospace;white-space:nowrap' }),
					cell(link),
					cell(fmtAgo(d.last_seen), { 'title': fmtTime(d.last_seen) }),
					cell(String(d.sessions || 0))
				]));
			});
		}

		function renderEvents(list) {
			evBody.innerHTML = '';

			if (!list.length) {
				evBody.appendChild(E('tr', {}, [
					cell('暂无连接事件', { 'colspan': 5, 'style': 'text-align:center;color:#888' })
				]));
				return;
			}

			list.forEach(function(e) {
				var on = (e.type === 'connect');

				evBody.appendChild(E('tr', {}, [
					cell(fmtTime(e.ts), { 'style': 'white-space:nowrap' }),
					cell(on ? '连接' : '断开', {
						'style': on ? 'color:#2e9e44' : 'color:#c0442b'
					}),
					cell(e.name || e.mac || '—', { 'style': 'word-break:break-all' }),
					cell(e.ip || '—'),
					cell(on ? '—' : fmtDur(e.duration))
				]));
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
				clearNotice();
				renderSummary(r[0] || {});
				renderDevices((r[1] && r[1].devices) || []);
				renderEvents((r[2] && r[2].events) || []);
				footEl.textContent = '最后刷新 ' + fmtTime(Math.floor(Date.now() / 1000)) +
					'，每 ' + REFRESH + ' 秒自动刷新。改名与删除请在新窗口打开完整界面。';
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

		/* 完整界面是另一个端口上的独立服务，凭据存在 uci 里 —— 直接摆出来，
		 * 省得用户为了看一次还得 SSH 上去 uci get。能进这个页面的人本来就有
		 * 读 lanlog 配置的权限，显示密码没有扩大权限面。 */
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

			if (user && pass) {
				loginEl.appendChild(document.createTextNode('账号：'));
				loginEl.appendChild(E('code', { 'style': 'user-select:all' }, user + ' / ' + pass));
			}
			else if (user) {
				loginEl.appendChild(document.createTextNode('账号：'));
				loginEl.appendChild(E('code', { 'style': 'user-select:all' }, user));
				loginEl.appendChild(document.createTextNode('（未设密码）'));
			}
			else {
				loginEl.appendChild(document.createTextNode('未启用访问认证，局域网内任何人都能打开'));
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
				user = user || 'admin';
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

		var root = E('div', {}, [
			noticeEl,
			E('div', { 'class': 'cbi-section' }, [
				E('h3', {}, '概览'),
				summaryEl
			]),
			E('div', { 'class': 'cbi-section' }, [
				E('h3', {}, '设备'),
				E('table', { 'class': 'table', 'style': 'width:100%;text-align:left' }, [
					E('thead', {}, [
						E('tr', {}, [
							E('th', { 'style': 'width:5em;text-align:left' }, '状态'),
							E('th', { 'style': 'width:28%;text-align:left' }, '设备'),
							E('th', { 'style': 'width:11em;text-align:left' }, 'IP'),
							E('th', { 'style': 'width:12em;text-align:left' }, 'MAC'),
							E('th', { 'style': 'width:7em;text-align:left' }, '接入'),
							E('th', { 'style': 'width:8em;text-align:left' }, '最后在线'),
							E('th', { 'style': 'width:4em;text-align:left' }, '会话')
						])
					]),
					devBody
				])
			]),
			E('div', { 'class': 'cbi-section' }, [
				E('h3', {}, '最近事件'),
				E('table', { 'class': 'table', 'style': 'width:100%;text-align:left' }, [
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
					E('a', { 'href': base + '/', 'target': '_blank', 'rel': 'noopener noreferrer' },
						'在新窗口打开完整界面'),
					loginEl,
					'（改名、删除设备在那里操作）'
				])
			])
		]);

		refresh();

		if (token)
			poll.add(refresh, REFRESH);

		return root;
	},

	handleSaveApply: null,
	handleSave: null,
	handleReset: null
});
