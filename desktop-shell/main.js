// WPS AI 论文写作助手 - Electron 主进程
// 职责：创建分屏 BrowserWindow、注册 IPC handler、
//       懒加载启动 Python RPC 子进程（wps-bridge / ai-gateway / template-engine）。
//
// Task 2: 分屏比例持久化 + WPS 启动/嵌入（占位）。
// Task 6: 接入真实 RPC：dialog:openImage / wps:captureScreenshot /
//         wps:getCurrentSelection / workflow:insertImage / ai:capability。

const { app, BrowserWindow, ipcMain, dialog } = require('electron');
const path = require('path');
const fs = require('fs');
const { spawn } = require('child_process');

const { RpcClient } = require('./rpc-client');

const APP_VERSION = '0.1.0';

// 默认 WPS 可执行文件路径（Windows）。后续由配置中心覆盖。
// 设为常量便于 Task 7 配置中心接入时替换为用户自定义路径。
const DEFAULT_WPS_PATH = 'C:\\Program Files\\Kingsoft\\WPS Office\\office6\\wps.exe';

// 合法分屏比例区间
const RATIO_MIN = 0.2;
const RATIO_MAX = 0.8;
const RATIO_DEFAULT = 0.5;

// Python RPC 子进程启动超时（毫秒）
const RPC_BOOT_TIMEOUT_MS = 15000;

// ============ 子进程状态 ============
// 每个 Python RPC server 一份状态：缓存 child_process 引用、端口、RpcClient。
// 懒加载：只有相关 IPC 被调用时才启动对应子进程。
const wpsBridgeState = {
  child: null,
  port: null,
  client: null,
  starting: null, // Promise 进行中
};

const aiGatewayState = {
  child: null,
  port: null,
  client: null,
  starting: null,
};

const templateEngineState = {
  child: null,
  port: null,
  client: null,
  starting: null,
};

function getProjectRoot() {
  // main.js 位于 desktop-shell/，项目根是上一级
  return path.resolve(__dirname, '..');
}

function pickPython() {
  // Windows 优先 `python`，其它平台优先 `python3`，并回退
  return process.platform === 'win32' ? 'python' : 'python3';
}

/**
 * 启动一个 Python RPC server 子进程，解析 stdout 上的端口行。
 *
 * @param {object} opts
 * @param {string} opts.name     服务名（用于日志与错误信息）
 * @param {string} opts.cwd      子进程工作目录（src 目录，便于 -m 加载）
 * @param {string} opts.module   Python 模块名（如 'wps_bridge'）
 * @param {string} opts.portEnvKey  stdout 上端口行前缀（如 'WPS_BRIDGE_PORT'）
 * @param {object} opts.state    状态对象（child / port / client / starting）
 * @returns {Promise<RpcClient>}
 */
function startPythonRpcServer(opts) {
  const { name, cwd, module, portEnvKey, state } = opts;
  return new Promise((resolve, reject) => {
    let child;
    try {
      child = spawn(pickPython(), ['-m', module, '--port', '0'], {
        cwd,
        env: {
          ...process.env,
          PYTHONPATH: cwd,
          PYTHONUNBUFFERED: '1',
          PYTHONIOENCODING: 'utf-8',
        },
        stdio: ['ignore', 'pipe', 'pipe'],
      });
    } catch (err) {
      reject(new Error(`启动 ${name} 失败：${err.message}`));
      return;
    }

    state.child = child;
    let settled = false;
    let stdoutBuf = '';
    let stderrBuf = '';
    const portRegex = new RegExp(`${portEnvKey}=(\\d+)`);

    const timer = setTimeout(() => {
      if (!settled) {
        settled = true;
        try { child.kill(); } catch (_) {}
        reject(
          new Error(
            `启动 ${name} 超时（${RPC_BOOT_TIMEOUT_MS}ms 未收到 ${portEnvKey}）。` +
            (stderrBuf ? `\nstderr: ${stderrBuf.slice(-512)}` : '')
          )
        );
      }
    }, RPC_BOOT_TIMEOUT_MS);

    const handleLine = (line) => {
      const m = line.match(portRegex);
      if (m && !settled) {
        settled = true;
        clearTimeout(timer);
        const port = parseInt(m[1], 10);
        state.port = port;
        try {
          const client = new RpcClient(`http://127.0.0.1:${port}`);
          state.client = client;
          resolve(client);
        } catch (err) {
          reject(new Error(`创建 ${name} RpcClient 失败：${err.message}`));
        }
      }
    };

    child.stdout.on('data', (d) => {
      stdoutBuf += d.toString('utf-8');
      let i;
      while ((i = stdoutBuf.indexOf('\n')) >= 0) {
        const line = stdoutBuf.slice(0, i);
        stdoutBuf = stdoutBuf.slice(i + 1);
        if (line.trim()) handleLine(line.trim());
      }
    });

    child.stderr.on('data', (d) => {
      const text = d.toString('utf-8');
      stderrBuf += text;
      // 按行打印，便于排错
      process.stderr.write(`[${name}] ${text}`);
    });

    child.on('error', (err) => {
      if (!settled) {
        settled = true;
        clearTimeout(timer);
        reject(new Error(`启动 ${name} 子进程失败：${err.message}`));
      }
    });

    child.on('exit', (code, signal) => {
      state.child = null;
      state.client = null;
      state.port = null;
      if (!settled) {
        settled = true;
        clearTimeout(timer);
        reject(
          new Error(
            `${name} 子进程意外退出（code=${code} signal=${signal}）` +
            (stderrBuf ? `\nstderr: ${stderrBuf.slice(-512)}` : '')
          )
        );
      }
    });
  });
}

/**
 * 懒加载启动 wps-bridge 子进程，返回 RpcClient。
 * 失败时抛错；调用方应捕获并提示"未启动 WPS 桥接服务"。
 */
function ensureWpsBridge() {
  if (wpsBridgeState.client) return Promise.resolve(wpsBridgeState.client);
  if (wpsBridgeState.starting) return wpsBridgeState.starting;
  wpsBridgeState.starting = startPythonRpcServer({
    name: 'wps-bridge',
    cwd: path.join(getProjectRoot(), 'wps-bridge', 'src'),
    module: 'wps_bridge',
    portEnvKey: 'WPS_BRIDGE_PORT',
    state: wpsBridgeState,
  })
    .then((client) => {
      wpsBridgeState.starting = null;
      return client;
    })
    .catch((err) => {
      wpsBridgeState.starting = null;
      throw err;
    });
  return wpsBridgeState.starting;
}

function ensureAiGateway() {
  if (aiGatewayState.client) return Promise.resolve(aiGatewayState.client);
  if (aiGatewayState.starting) return aiGatewayState.starting;
  aiGatewayState.starting = startPythonRpcServer({
    name: 'ai-gateway',
    cwd: path.join(getProjectRoot(), 'ai-gateway', 'src'),
    module: 'ai_gateway',
    portEnvKey: 'AI_GATEWAY_PORT',
    state: aiGatewayState,
  })
    .then((client) => {
      aiGatewayState.starting = null;
      return client;
    })
    .catch((err) => {
      aiGatewayState.starting = null;
      throw err;
    });
  return aiGatewayState.starting;
}

function ensureTemplateEngine() {
  if (templateEngineState.client) return Promise.resolve(templateEngineState.client);
  if (templateEngineState.starting) return templateEngineState.starting;
  templateEngineState.starting = startPythonRpcServer({
    name: 'template-engine',
    cwd: path.join(getProjectRoot(), 'template-engine', 'src'),
    module: 'template_engine',
    portEnvKey: 'TEMPLATE_ENGINE_PORT',
    state: templateEngineState,
  })
    .then((client) => {
      templateEngineState.starting = null;
      return client;
    })
    .catch((err) => {
      templateEngineState.starting = null;
      throw err;
    });
  return templateEngineState.starting;
}

// ============ 工具：从 ai-gateway / template-engine 的 {ok, result} 中取 result ============
function unwrapResult(resp) {
  if (!resp) return resp;
  // ai-gateway / template-engine 失败：{ok: false, error, error_type}
  if (resp.ok === false) {
    const err = new Error(resp.error || 'RPC 调用失败');
    err.errorType = resp.error_type;
    throw err;
  }
  // 成功：{ok: true, result: {...}}
  if (resp.ok === true && Object.prototype.hasOwnProperty.call(resp, 'result')) {
    return resp.result;
  }
  // wps-bridge 直接返回 dispatch 结果
  return resp;
}

function getRatioFilePath() {
  return path.join(app.getPath('userData'), 'ratio.json');
}

function clampRatio(r) {
  if (!Number.isFinite(r)) return RATIO_DEFAULT;
  if (r < RATIO_MIN) return RATIO_MIN;
  if (r > RATIO_MAX) return RATIO_MAX;
  return r;
}

function createWindow() {
  const win = new BrowserWindow({
    width: 1400,
    height: 900,
    title: 'WPS AI 论文写作助手',
    backgroundColor: '#fafafa',
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });

  win.loadFile('index.html');
  return win;
}

// ============ IPC: 应用版本 ============
ipcMain.handle('app:version', () => APP_VERSION);

// ============ IPC: 启动 WPS（并排托管模式）============
// 使用 child_process.spawn 启动 WPS 可执行文件，detached + unref 让其独立运行。
// Task 3 将接入 wps-bridge 做更精细的进程管理与文档加载。
ipcMain.handle('wps:launch', async () => {
  const wpsPath = DEFAULT_WPS_PATH;
  try {
    const child = spawn(wpsPath, [], { detached: true, stdio: 'ignore' });
    child.unref();
    return { ok: true, path: wpsPath, pid: child.pid };
  } catch (err) {
    return {
      ok: false,
      error: `启动 WPS 失败：${err.message}。请在配置中心修改 WPS 可执行文件路径。`,
    };
  }
});

// ============ IPC: 嵌入模式（实验，Task 3 实现）============
ipcMain.handle('wps:embed', async () => {
  return {
    ok: false,
    placeholder: true,
    message: '嵌入模式待 Task 3 实现（Windows SetParent + 几何调整 + WPS COM 集成）',
  };
});

// ============ IPC: 截图当前 WPS（Task 6 重写：调用 wps-bridge RPC）============
// 兼容旧 handler 名 wps:screenshot；同时新增 wps:captureScreenshot 走同一逻辑。
async function captureScreenshotImpl() {
  let client;
  try {
    client = await ensureWpsBridge();
  } catch (err) {
    return {
      ok: false,
      error: `未启动 WPS 桥接服务：${err.message || err}`,
    };
  }
  try {
    const resp = await client.call('screenshot.capture', {});
    if (!resp || resp.error) {
      return { ok: false, error: (resp && resp.error) || '截图返回空响应' };
    }
    const b64 = resp.image_base64 || '';
    const width = resp.width || 0;
    const height = resp.height || 0;
    if (!b64) {
      return { ok: false, error: '截图返回空图片数据' };
    }
    return {
      ok: true,
      image_base64: b64,
      dataUrl: `data:image/png;base64,${b64}`,
      width,
      height,
      name: `screenshot_${Date.now()}.png`,
    };
  } catch (err) {
    return { ok: false, error: String(err.message || err) };
  }
}

ipcMain.removeHandler('wps:screenshot');
ipcMain.handle('wps:screenshot', captureScreenshotImpl);
// 新增：截图当前 WPS（与 wps:screenshot 等价，命名更明确，供新工具条按钮调用）
ipcMain.handle('wps:captureScreenshot', captureScreenshotImpl);

// ============ IPC: 弹出图片选择对话框（Task 6 新增）============
// 返回 [{path, name, base64, dataUrl}]，dataUrl 为 base64 编码的 PNG/JPEG
ipcMain.handle('dialog:openImage', async () => {
  let dialogResult;
  try {
    dialogResult = await dialog.showOpenDialog({
      title: '选择图片',
      properties: ['openFile', 'multiSelections'],
      filters: [
        { name: '图片', extensions: ['png', 'jpg', 'jpeg'] },
      ],
    });
  } catch (err) {
    return { ok: false, error: String(err.message || err) };
  }
  if (!dialogResult || dialogResult.canceled || !dialogResult.filePaths || dialogResult.filePaths.length === 0) {
    return { ok: true, files: [] };
  }
  const files = [];
  for (const p of dialogResult.filePaths) {
    try {
      const buf = fs.readFileSync(p);
      const ext = path.extname(p).toLowerCase();
      const mime = ext === '.png' ? 'image/png' : 'image/jpeg';
      const b64 = buf.toString('base64');
      files.push({
        path: p,
        name: path.basename(p),
        base64: b64,
        dataUrl: `data:${mime};base64,${b64}`,
      });
    } catch (err) {
      // 单个文件读取失败：跳过，不阻塞其余
    }
  }
  return { ok: true, files };
});

// ============ IPC: 获取 WPS 当前选区所在段落（Task 6 新增）============
// 调用 wps-bridge RPC `document.get_selection_paragraph`，返回 {paragraph_id, text_preview, doc_id, index}
ipcMain.handle('wps:getCurrentSelection', async () => {
  let client;
  try {
    client = await ensureWpsBridge();
  } catch (err) {
    return {
      ok: false,
      error: `未启动 WPS 桥接服务：${err.message || err}`,
    };
  }
  try {
    const resp = await client.call('document.get_selection_paragraph', {});
    if (!resp || resp.error) {
      return { ok: false, error: (resp && resp.error) || '获取选区段落返回空响应' };
    }
    return {
      ok: true,
      paragraph_id: resp.paragraph_id || '',
      text_preview: resp.text_preview || '',
      doc_id: resp.doc_id || '',
      index: resp.index,
    };
  } catch (err) {
    return { ok: false, error: String(err.message || err) };
  }
});

// ============ IPC: 视觉能力探测（Task 6 新增）============
// 调用 ai-gateway RPC `capability.can_send_image` {provider, model} -> {ok: bool}
ipcMain.handle('ai:capability', async (_evt, params) => {
  const { provider, model } = params || {};
  let client;
  try {
    client = await ensureAiGateway();
  } catch (err) {
    return {
      ok: false,
      error: `未启动 AI 网关服务：${err.message || err}`,
    };
  }
  try {
    const resp = await client.call('capability.can_send_image', {
      provider: provider || '',
      model: model || '',
    });
    let visionOk = false;
    try {
      const result = unwrapResult(resp);
      // can_send_image 返回 {ok: bool}
      visionOk = !!(result && result.ok === true);
    } catch (_) {
      visionOk = false;
    }
    return { ok: visionOk };
  } catch (err) {
    return { ok: false, error: String(err.message || err) };
  }
});

// ============ IPC: 插入截图工作流（Task 6 新增）============
// 参数：{doc_path, heading_or_paragraph_id, image_path, caption_text, template_id}
// 1. 若有 template_id，先调 template-engine RPC `template.get` 取得 FormatTemplate.caption
// 2. 调 wps-bridge RPC `workflow.insert_image_with_caption`（带 caption_template）
//    或退化到 `workflow.insert_image`
// 3. 返回 {success, doc_id, paragraph_id, caption_applied}
ipcMain.handle('workflow:insertImage', async (_evt, params) => {
  const p = params || {};
  const docPath = p.doc_path || '';
  const headingOrPid = p.heading_or_paragraph_id || '';
  const imagePath = p.image_path || '';
  const captionText = p.caption_text || '';
  const templateId = p.template_id || '';

  if (!docPath || !headingOrPid || !imagePath) {
    return {
      success: false,
      error: '缺少必要参数：doc_path / heading_or_paragraph_id / image_path',
    };
  }

  let bridgeClient;
  try {
    bridgeClient = await ensureWpsBridge();
  } catch (err) {
    return { success: false, error: `未启动 WPS 桥接服务：${err.message || err}` };
  }

  // 1. 取题注模板（可选）
  let captionTemplate = null;
  if (templateId) {
    try {
      const tplClient = await ensureTemplateEngine();
      const tplResp = await tplClient.call('template.get', { id: templateId });
      const tplResult = unwrapResult(tplResp);
      const tpl = tplResult && tplResult.template;
      if (tpl && tpl.caption) {
        captionTemplate = tpl.caption;
      }
    } catch (err) {
      // 模板查询失败不阻断主流程，仅记录
      console.error('[workflow:insertImage] 取题注模板失败：', err.message || err);
    }
  }

  // 2. 调用 wps-bridge 插入图片
  try {
    let resp;
    if (captionTemplate) {
      resp = await bridgeClient.call('workflow.insert_image_with_caption', {
        doc_path: docPath,
        heading_or_paragraph_id: headingOrPid,
        image_path: imagePath,
        caption_text: captionText,
        caption_template: captionTemplate,
      });
    } else {
      // 退化路径：不带模板，caption 仅是文字
      resp = await bridgeClient.call('workflow.insert_image', {
        doc_path: docPath,
        heading: headingOrPid,
        image_path: imagePath,
        caption: captionText || null,
      });
    }
    if (!resp || resp.error) {
      return {
        success: false,
        error: (resp && resp.error) || '插入图片返回空响应',
      };
    }
    const success = !!resp.success;
    const affected = resp.affected_paragraphs || [];
    return {
      success,
      doc_id: resp.doc_id || '',
      paragraph_id: affected[0] || '',
      caption_applied: !!(captionText || (captionTemplate && captionTemplate.label_pattern)),
      error: resp.error || null,
      extra: resp.extra || null,
    };
  } catch (err) {
    return { success: false, error: String(err.message || err) };
  }
});

// ============ IPC: 读取分屏比例（持久化到 userData/ratio.json）============
ipcMain.handle('prefs:getRatio', async () => {
  try {
    const file = getRatioFilePath();
    if (!fs.existsSync(file)) return RATIO_DEFAULT;
    const data = JSON.parse(fs.readFileSync(file, 'utf-8'));
    return clampRatio(Number(data.ratio));
  } catch (err) {
    return RATIO_DEFAULT;
  }
});

// ============ IPC: 保存分屏比例（0.2 ~ 0.8 合法）============
ipcMain.handle('prefs:setRatio', async (_evt, ratio) => {
  const r = Number(ratio);
  if (!Number.isFinite(r) || r < RATIO_MIN || r > RATIO_MAX) {
    return { ok: false, error: `非法比例，必须在 ${RATIO_MIN} ~ ${RATIO_MAX} 之间` };
  }
  try {
    const file = getRatioFilePath();
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(file, JSON.stringify({ ratio: r }, null, 2), 'utf-8');
    return { ok: true, ratio: r };
  } catch (err) {
    return { ok: false, error: String(err.message || err) };
  }
});

// 应用退出时清理 Python 子进程
app.on('before-quit', () => {
  for (const state of [wpsBridgeState, aiGatewayState, templateEngineState]) {
    if (state.child) {
      try { state.child.kill(); } catch (_) {}
      state.child = null;
      state.client = null;
      state.port = null;
    }
  }
});

app.whenReady().then(() => {
  createWindow();

  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      createWindow();
    }
  });
});

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') {
    app.quit();
  }
});
