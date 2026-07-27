// RPC 客户端：封装对 Python RPC server 的调用（HTTP POST /rpc）。
// 使用 Node.js 内置 http 模块，不引入 npm 包。
//
// 三个 Python RPC server（wps-bridge / ai-gateway / template-engine）共用
// 同一协议：POST /rpc，body = {"method": "...", "params": {...}}。
//
// 响应体格式存在差异：
//   - wps-bridge：直接返回 dispatch 结果，如 {"ok": true, ...} 或 {"error": "..."}
//   - ai-gateway / template-engine：包一层 {"ok": true, "result": {...}}
//     或 {"ok": false, "error": "...", "error_type": "..."}
//
// 调用方根据返回结构自行处理；RpcClient.call 只负责把 JSON 解出来。

'use strict';

const http = require('http');

class RpcClient {
  /**
   * @param {string} baseUrl 形如 http://127.0.0.1:54321
   */
  constructor(baseUrl) {
    if (!baseUrl || typeof baseUrl !== 'string') {
      throw new Error('RpcClient: baseUrl 不能为空');
    }
    let url;
    try {
      url = new URL(baseUrl);
    } catch (err) {
      throw new Error(`RpcClient: 非法 baseUrl: ${baseUrl}`);
    }
    this.baseUrl = baseUrl;
    this.host = url.hostname || '127.0.0.1';
    this.port = parseInt(url.port, 10);
    if (!Number.isFinite(this.port) || this.port <= 0) {
      throw new Error(`RpcClient: 非法端口: ${url.port}`);
    }
  }

  /**
   * 调用 RPC 方法。
   * @param {string} method
   * @param {object} [params]
   * @returns {Promise<any>} 解析后的 JSON 响应
   */
  call(method, params) {
    const bodyStr = JSON.stringify({ method: method, params: params || {} });
    const bodyBuf = Buffer.byteLength(bodyStr);

    return new Promise((resolve, reject) => {
      const req = http.request(
        {
          method: 'POST',
          host: this.host,
          port: this.port,
          path: '/rpc',
          headers: {
            'Content-Type': 'application/json; charset=utf-8',
            'Content-Length': String(bodyBuf),
            'Accept': 'application/json',
          },
          timeout: 30000,
        },
        (res) => {
          const chunks = [];
          res.on('data', (c) => chunks.push(c));
          res.on('end', () => {
            const raw = Buffer.concat(chunks).toString('utf-8');
            if (res.statusCode !== 200) {
              reject(new Error(`RPC HTTP ${res.statusCode}: ${raw.slice(0, 200)}`));
              return;
            }
            try {
              resolve(JSON.parse(raw));
            } catch (err) {
              reject(new Error(`RPC 响应解析失败: ${err.message}`));
            }
          });
        }
      );
      req.on('error', (err) => {
        reject(new Error(`RPC 请求失败 (${method}): ${err.message}`));
      });
      req.on('timeout', () => {
        req.destroy(new Error(`RPC 请求超时 (${method})`));
      });
      req.write(bodyStr);
      req.end();
    });
  }
}

module.exports = { RpcClient };
