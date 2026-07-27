// preload: 通过 contextBridge 向渲染进程暴露受控的 IPC API。
// Task 2: WPS 启动/嵌入/截图 与 分屏比例持久化 接口。
// Task 6: 新增 dialog:openImage / wps:captureScreenshot / wps:getCurrentSelection /
//         workflow:insertImage / ai:capability，接入真实 Python RPC 子进程。

const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('appApi', {
  // 应用版本
  getVersion: () => ipcRenderer.invoke('app:version'),

  // WPS 工作区
  wpsLaunch: () => ipcRenderer.invoke('wps:launch'),
  wpsEmbed: () => ipcRenderer.invoke('wps:embed'),
  // 旧 API（保留兼容，Task 6 重写为真实 RPC 调用）
  wpsScreenshot: () => ipcRenderer.invoke('wps:screenshot'),
  // 新 API：截图当前 WPS，返回 {ok, dataUrl, image_base64, width, height, name}
  wpsCaptureScreenshot: () => ipcRenderer.invoke('wps:captureScreenshot'),
  // 获取 WPS 当前选区所在段落，返回 {ok, paragraph_id, text_preview, doc_id, index}
  wpsGetCurrentSelection: () => ipcRenderer.invoke('wps:getCurrentSelection'),

  // 文件对话框：选择图片（png/jpg），返回 {ok, files:[{path, name, base64, dataUrl}]}
  dialogOpenImage: () => ipcRenderer.invoke('dialog:openImage'),

  // 视觉能力探测：{ok: bool, error?}
  aiCapability: (provider, model) =>
    ipcRenderer.invoke('ai:capability', { provider: provider || '', model: model || '' }),

  // 插入截图工作流：
  // {doc_path, heading_or_paragraph_id, image_path, caption_text, template_id}
  // -> {success, doc_id, paragraph_id, caption_applied, error?}
  workflowInsertImage: (params) => ipcRenderer.invoke('workflow:insertImage', params),

  // 分屏比例持久化
  getRatio: () => ipcRenderer.invoke('prefs:getRatio'),
  setRatio: (ratio) => ipcRenderer.invoke('prefs:setRatio', ratio),
});
