'use strict';
/* SPDX-License-Identifier: MIT OR GPL-2.0-only */
/* Copyright (c) 2026 caddaric <https://github.com/caddaric9527> */

'require view';
'require uci';

return view.extend({
	load: function() {
		return uci.load('lanlog');
	},

	render: function() {
		var port = uci.get('lanlog', 'main', 'port') || '8765';
		var host = window.location.hostname;
		var http = 'http://' + host + ':' + port + '/';
		var https = (window.location.protocol === 'https:');

		/* lanlog 只提供 http，LuCI 走 https 时浏览器会拦截混合内容 */
		if (https) {
			return E('div', { 'class': 'cbi-section' }, [
				E('p', { 'class': 'alert-message warning' }, [
					'当前 LuCI 使用 HTTPS，浏览器不允许在 HTTPS 页面内嵌 HTTP 内容。' +
					'请直接在新窗口打开：' + http + '?embed=1 或改用 http 访问 LuCI。'
				])
			]);
		}

		return E('div', { 'class': 'cbi-section' }, [
			E('iframe', {
				'src': http + '?embed=1',
				'title': 'lanlog 设备记录',
				'style': 'width:100%;height:calc(100vh - 210px);min-height:520px;' +
					'border:0;border-radius:8px;background:#0a0e14'
			}),
			E('p', { 'class': 'cbi-section-descr' }, [
				'数据来自 ' + http + '，可在浏览器新窗口独立打开。'
			])
		]);
	},

	handleSaveApply: null,
	handleSave: null,
	handleReset: null
});
