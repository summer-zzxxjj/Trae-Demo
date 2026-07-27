// 渲染进程：分屏工作台交互与状态管理 + 配置中心（Task 7）。
// - 纯原生 JS（不引入框架），状态以闭包对象 state 管理
// - 消息收发、附件、模型切换、视觉能力自适应、拖拽分隔条、WPS 按钮事件
// - 配置中心：模型配置 CRUD + 测试连接、模板库 CRUD + 导入导出、快捷指令 CRUD + 主面板下拉

(function () {
  'use strict';

  // ============ 全局状态 ============
  const state = {
    messages: [],          // { role: 'user'|'assistant', text: string, images?: string[] }
    currentModel: 'deepseek',
    attachments: [],       // { id, name, dataUrl }
    visionEnabled: false,
  };

  // 配置中心状态
  const cfg = {
    models: { active_provider: '', providers: [] }, // {active_provider, providers:[{name,type,config}]}
    templates: [],   // [{id,name,source_type,category,is_default,created_at,headings,body,...}]
    shortcuts: [],   // [{id,name,prompt,shortcut_key,enabled}]
  };

  // 模型视觉能力映射（启动后从配置中心写回）
  const MODEL_VISION = {
    deepseek: false,
    relay1: true,
    relay2: true,
  };
  const MODEL_LABEL = {
    deepseek: 'DeepSeek',
    relay1: '中转站1',
    relay2: '中转站2',
  };

  // ============ DOM 引用 ============
  const $ = (id) => document.getElementById(id);
  const modelSelect = $('model-select');
  const modelName = $('model-name');
  const visionDot = $('vision-dot');
  const attachBtn = $('attach-btn');
  const attachInput = $('attach-input');
  const attachChips = $('attachment-chips');
  const msgList = $('message-list');
  const msgInput = $('msg-input');
  const sendBtn = $('send-btn');
  const paneLeft = $('pane-left');
  const paneRight = $('pane-right');
  const divider = $('divider');
  const splitContainer = $('split-container');
  const launchBtn = $('wps-launch-btn');
  const embedBtn = $('wps-embed-btn');
  const shotBtn = $('wps-shot-btn');
  const wpsStatus = $('wps-status');
  const settingsBtn = $('settings-btn');
  const configModal = $('config-modal');
  const configCloseBtn = $('config-close');
  const configToast = $('config-toast');
  const configBusy = $('config-busy');
  const configBusyText = $('config-busy-text');
  const modelsTableBody = document.querySelector('#models-table tbody');
  const templatesTableBody = document.querySelector('#templates-table tbody');
  const shortcutsTableBody = document.querySelector('#shortcuts-table tbody');
  const formModal = $('form-modal');
  const formModalTitle = $('form-modal-title');
  const formModalForm = $('form-modal-form');
  const formCloseBtn = $('form-close');
  const formCancelBtn = $('form-cancel');
  const formSaveBtn = $('form-save');
  const shortcutTrigger = $('shortcut-trigger');
  const shortcutMenu = $('shortcut-menu');

  const RATIO_MIN = 0.2;
  const RATIO_MAX = 0.8;

  // ============ 视觉能力自适应 ============
  function applyVisionState() {
    const enabled = !!MODEL_VISION[state.currentModel];
    state.visionEnabled = enabled;
    if (enabled) {
      visionDot.classList.remove('off');
      visionDot.title = '视觉能力可用';
      attachBtn.disabled = false;
      attachBtn.title = '上传图片附件';
    } else {
      visionDot.classList.add('off');
      visionDot.title = '视觉能力不可用';
      attachBtn.disabled = true;
      attachBtn.title = '当前模型不支持图片输入';
      if (state.attachments.length > 0) {
        state.attachments = [];
        renderAttachmentChips();
      }
    }
  }

  function rebuildModelSelect() {
    // 从 cfg.models 重构顶部下拉，并保留选中状态
    const previous = state.currentModel;
    modelSelect.innerHTML = '';
    const providers = (cfg.models && cfg.models.providers) || [];
    if (providers.length === 0) {
      const opt = document.createElement('option');
      opt.value = '';
      opt.textContent = '（未配置模型，请打开设置）';
      modelSelect.appendChild(opt);
      state.currentModel = '';
      modelName.textContent = '未配置';
      applyVisionState();
      return;
    }
    providers.forEach((p) => {
      const opt = document.createElement('option');
      opt.value = p.name;
      opt.textContent = p.name;
      modelSelect.appendChild(opt);
    });
    const active = cfg.models.active_provider || providers[0].name;
    state.currentModel = previous && providers.some((p) => p.name === previous) ? previous : active;
    modelSelect.value = state.currentModel;
    modelName.textContent = state.currentModel;
    // 同步视觉能力
    const activeProvider = providers.find((p) => p.name === state.currentModel);
    const visionFlag = !!(activeProvider && activeProvider.config && activeProvider.config.supports_vision);
    MODEL_VISION[state.currentModel] = visionFlag;
    applyVisionState();
  }

  modelSelect.addEventListener('change', () => {
    state.currentModel = modelSelect.value;
    modelName.textContent = state.currentModel;
    const p = (cfg.models.providers || []).find((x) => x.name === state.currentModel);
    if (p) MODEL_VISION[state.currentModel] = !!(p.config && p.config.supports_vision);
    applyVisionState();
  });

  // ============ 附件上传 ============
  attachBtn.addEventListener('click', () => {
    if (!state.visionEnabled) return;
    attachInput.click();
  });

  attachInput.addEventListener('change', () => {
    const files = Array.from(attachInput.files || []);
    files.forEach((file) => {
      const reader = new FileReader();
      reader.onload = () => {
        state.attachments.push({
          id: 'a' + Date.now().toString(36) + Math.random().toString(36).slice(2, 6),
          name: file.name,
          dataUrl: reader.result,
        });
        renderAttachmentChips();
      };
      reader.onerror = () => { /* 静默 */ };
      reader.readAsDataURL(file);
    });
    attachInput.value = '';
  });

  function renderAttachmentChips() {
    attachChips.innerHTML = '';
    state.attachments.forEach((att) => {
      const chip = document.createElement('span');
      chip.className = 'chip';
      const img = document.createElement('img');
      img.src = att.dataUrl;
      img.alt = '';
      const name = document.createElement('span');
      name.className = 'chip-name';
      name.textContent = att.name;
      name.title = att.name;
      const rm = document.createElement('span');
      rm.className = 'chip-remove';
      rm.textContent = '×';
      rm.title = '移除';
      rm.addEventListener('click', () => {
        state.attachments = state.attachments.filter((a) => a.id !== att.id);
        renderAttachmentChips();
      });
      chip.appendChild(img);
      chip.appendChild(name);
      chip.appendChild(rm);
      attachChips.appendChild(chip);
    });
  }

  // ============ 消息渲染 ============
  function renderMessages() {
    msgList.innerHTML = '';
    state.messages.forEach((m) => {
      const row = document.createElement('div');
      row.className = 'msg-row ' + m.role;
      const bubble = document.createElement('div');
      bubble.className = 'bubble';
      if (m.text) {
        const text = document.createElement('div');
        text.textContent = m.text;
        bubble.appendChild(text);
      }
      (m.images || []).forEach((url) => {
        const im = document.createElement('img');
        im.className = 'thumb';
        im.src = url;
        im.alt = '附件图片';
        bubble.appendChild(im);
      });
      row.appendChild(bubble);
      msgList.appendChild(row);
    });
    msgList.scrollTop = msgList.scrollHeight;
  }

  // ============ 发送消息 ============
  function sendMessage() {
    const text = msgInput.value.trim();
    const images = state.attachments.map((a) => a.dataUrl);
    if (!text && images.length === 0) return;

    state.messages.push({ role: 'user', text, images });
    msgInput.value = '';
    msgInput.style.height = 'auto';
    state.attachments = [];
    renderAttachmentChips();
    renderMessages();

    const modelTag = state.currentModel || 'mock';
    setTimeout(() => {
      state.messages.push({
        role: 'assistant',
        text: '（mock 回复）收到，已处理。当前模型：' + modelTag,
      });
      renderMessages();
    }, 200);
  }

  sendBtn.addEventListener('click', sendMessage);

  msgInput.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      sendMessage();
    }
  });

  msgInput.addEventListener('input', () => {
    msgInput.style.height = 'auto';
    msgInput.style.height = Math.min(msgInput.scrollHeight, 120) + 'px';
  });

  // ============ 分隔条拖拽 + 比例持久化 ============
  let dragging = false;
  let saveTimer = null;

  function setRatio(ratio) {
    const r = Math.max(RATIO_MIN, Math.min(RATIO_MAX, ratio));
    paneLeft.style.flexBasis = (r * 100) + '%';
    paneRight.style.flexBasis = ((1 - r) * 100) + '%';
    return r;
  }

  divider.addEventListener('mousedown', (e) => {
    dragging = true;
    divider.classList.add('dragging');
    document.body.style.cursor = 'col-resize';
    document.body.style.userSelect = 'none';
    e.preventDefault();
  });

  document.addEventListener('mousemove', (e) => {
    if (!dragging) return;
    const rect = splitContainer.getBoundingClientRect();
    if (rect.width <= 0) return;
    const ratio = (e.clientX - rect.left) / rect.width;
    setRatio(ratio);
    if (saveTimer) clearTimeout(saveTimer);
    saveTimer = setTimeout(() => {
      const leftBasis = parseFloat(paneLeft.style.flexBasis) / 100;
      if (Number.isFinite(leftBasis)) {
        window.appApi.setRatio(leftBasis).catch(() => {});
      }
    }, 200);
  });

  document.addEventListener('mouseup', () => {
    if (!dragging) return;
    dragging = false;
    divider.classList.remove('dragging');
    document.body.style.cursor = '';
    document.body.style.userSelect = '';
    if (saveTimer) {
      clearTimeout(saveTimer);
      saveTimer = null;
    }
    const leftBasis = parseFloat(paneLeft.style.flexBasis) / 100;
    if (Number.isFinite(leftBasis)) {
      window.appApi.setRatio(leftBasis).catch(() => {});
    }
  });

  // ============ WPS 按钮事件 ============
  function setWpsStatus(text, kind) {
    wpsStatus.className = 'wps-status' + (kind ? ' ' + kind : '');
    wpsStatus.textContent = text;
  }

  launchBtn.addEventListener('click', async () => {
    setWpsStatus('正在启动 WPS…', '');
    try {
      const res = await window.appApi.wpsLaunch();
      if (res && res.ok) {
        setWpsStatus('已启动 WPS（PID ' + res.pid + '）', 'success');
      } else {
        setWpsStatus((res && res.error) || '启动失败', 'error');
      }
    } catch (err) {
      setWpsStatus(String(err), 'error');
    }
  });

  embedBtn.addEventListener('click', async () => {
    setWpsStatus('正在请求嵌入模式…', '');
    try {
      const res = await window.appApi.wpsEmbed();
      setWpsStatus((res && res.message) || JSON.stringify(res), res && res.ok ? 'success' : '');
    } catch (err) {
      setWpsStatus(String(err), 'error');
    }
  });

  shotBtn.addEventListener('click', async () => {
    setWpsStatus('正在截图…', '');
    try {
      const res = await window.appApi.wpsScreenshot();
      setWpsStatus((res && res.message) || JSON.stringify(res), res && res.ok ? 'success' : '');
    } catch (err) {
      setWpsStatus(String(err), 'error');
    }
  });

  // ============ 配置中心：打开/关闭/Tab 切换 ============
  settingsBtn.addEventListener('click', () => openConfigModal());
  configCloseBtn.addEventListener('click', () => closeConfigModal());
  configModal.querySelector('.modal-backdrop').addEventListener('click', () => closeConfigModal());

  async function openConfigModal() {
    configModal.classList.remove('hidden');
    showBusy('加载配置…');
    try {
      await Promise.all([loadModels(), loadTemplates(), loadShortcuts()]);
    } finally {
      hideBusy();
    }
  }

  function closeConfigModal() {
    configModal.classList.add('hidden');
    hideToast();
    hideBusy();
    closeFormModal();
  }

  document.querySelectorAll('.tab-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      const tab = btn.getAttribute('data-tab');
      document.querySelectorAll('.tab-btn').forEach((b) => b.classList.toggle('active', b === btn));
      document.querySelectorAll('.tab-panel').forEach((p) => {
        p.classList.toggle('active', p.getAttribute('data-tab-panel') === tab);
      });
    });
  });

  // ============ 配置中心：Toast / Busy ============
  let toastTimer = null;
  function showToast(msg, kind) {
    configToast.textContent = msg;
    configToast.className = 'config-toast' + (kind ? ' ' + kind : '');
    configToast.hidden = false;
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { configToast.hidden = true; }, 3000);
  }
  function hideToast() {
    configToast.hidden = true;
    if (toastTimer) { clearTimeout(toastTimer); toastTimer = null; }
  }
  function showBusy(text) {
    configBusyText.textContent = text || '处理中…';
    configBusy.hidden = false;
  }
  function hideBusy() { configBusy.hidden = true; }

  // ============ 二级表单：通用 ============
  let formSaveHandler = null;
  function openFormModal(title, fieldsHtml, onSave) {
    formModalTitle.textContent = title;
    formModalForm.innerHTML = fieldsHtml;
    formModal.classList.remove('hidden');
    formSaveHandler = onSave;
  }
  function closeFormModal() {
    formModal.classList.add('hidden');
    formModalForm.innerHTML = '';
    formSaveHandler = null;
  }
  formCloseBtn.addEventListener('click', closeFormModal);
  formCancelBtn.addEventListener('click', closeFormModal);
  formModal.querySelector('.modal-backdrop').addEventListener('click', closeFormModal);
  formSaveBtn.addEventListener('click', () => {
    if (typeof formSaveHandler === 'function') {
      const result = formSaveHandler(collectFormValues());
      if (result === false) return; // 校验失败，保持打开
    }
    closeFormModal();
  });

  function collectFormValues() {
    const data = {};
    const elements = formModalForm.elements;
    for (let i = 0; i < elements.length; i++) {
      const el = elements[i];
      if (!el.name) continue;
      if (el.type === 'checkbox') {
        data[el.name] = !!el.checked;
      } else if (el.type === 'number') {
        data[el.name] = el.value === '' ? null : Number(el.value);
      } else {
        data[el.name] = el.value;
      }
    }
    return data;
  }

  function makeField(label, name, options) {
    options = options || {};
    const type = options.type || 'text';
    const value = options.value != null ? String(options.value) : '';
    const placeholder = options.placeholder || '';
    const help = options.help || '';
    let inputHtml = '';
    if (type === 'textarea') {
      inputHtml = `<textarea name="${name}" placeholder="${escapeHtml(placeholder)}">${escapeHtml(value)}</textarea>`;
    } else if (type === 'select') {
      const opts = (options.options || []).map((o) => {
        const sel = String(o.value) === String(value) ? ' selected' : '';
        return `<option value="${escapeHtml(o.value)}"${sel}>${escapeHtml(o.label)}</option>`;
      }).join('');
      inputHtml = `<select name="${name}">${opts}</select>`;
    } else if (type === 'checkbox') {
      const checked = options.value ? ' checked' : '';
      inputHtml = `<label class="form-checkbox"><input type="checkbox" name="${name}"${checked} /> ${escapeHtml(label)}</label>`;
      return `<div class="form-row">${inputHtml}${help ? `<span class="form-help">${escapeHtml(help)}</span>` : ''}</div>`;
    } else {
      inputHtml = `<input type="${type}" name="${name}" value="${escapeHtml(value)}" placeholder="${escapeHtml(placeholder)}" />`;
    }
    return `<div class="form-row"><label>${escapeHtml(label)}</label>${inputHtml}${help ? `<span class="form-help">${escapeHtml(help)}</span>` : ''}</div>`;
  }

  function escapeHtml(s) {
    if (s == null) return '';
    return String(s).replace(/[&<>"']/g, (c) => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    })[c]);
  }

  // ============ 模型配置 CRUD ============
  async function loadModels() {
    try {
      const data = await window.appApi.configLoadModels();
      cfg.models = data || { active_provider: '', providers: [] };
      if (!Array.isArray(cfg.models.providers)) cfg.models.providers = [];
      // 同步顶部下拉
      // 清空旧的 MODEL_VISION / MODEL_LABEL 项（保留默认占位）
      Object.keys(MODEL_VISION).forEach((k) => delete MODEL_VISION[k]);
      Object.keys(MODEL_LABEL).forEach((k) => delete MODEL_LABEL[k]);
      (cfg.models.providers || []).forEach((p) => {
        MODEL_LABEL[p.name] = p.name;
        MODEL_VISION[p.name] = !!(p.config && p.config.supports_vision);
      });
      rebuildModelSelect();
      renderModelsTable();
    } catch (err) {
      showToast('加载模型配置失败：' + err.message, 'error');
    }
  }

  function renderModelsTable() {
    modelsTableBody.innerHTML = '';
    const providers = cfg.models.providers || [];
    const active = cfg.models.active_provider;
    if (providers.length === 0) {
      const tr = document.createElement('tr');
      tr.innerHTML = '<td colspan="7" style="color:#8c8c8c;text-align:center;">暂无模型配置，点击"新增模型配置"添加</td>';
      modelsTableBody.appendChild(tr);
      return;
    }
    providers.forEach((p) => {
      const isActive = p.name === active;
      const visionOn = !!(p.config && p.config.supports_vision);
      const tr = document.createElement('tr');
      tr.innerHTML = `
        <td>${escapeHtml(p.name)}${isActive ? ' <span class="badge on">默认</span>' : ''}</td>
        <td>${escapeHtml(p.type || '')}</td>
        <td>${escapeHtml((p.config && p.config.base_url) || '')}</td>
        <td>${escapeHtml((p.config && p.config.model_id) || '')}</td>
        <td>${visionOn ? '<span class="badge on">是</span>' : '<span class="badge off">否</span>'}</td>
        <td>${isActive ? '<span class="badge dot on"></span>' : '<span class="badge dot"></span>'}</td>
        <td class="col-actions"></td>
      `;
      const actions = tr.querySelector('.col-actions');
      actions.appendChild(makeRowBtn('设为默认', 'primary', () => setActiveModel(p.name)));
      actions.appendChild(makeRowBtn('测试', () => testConnection(p)));
      actions.appendChild(makeRowBtn('编辑', () => editModel(p)));
      actions.appendChild(makeRowBtn('删除', 'danger', () => deleteModel(p.name)));
      modelsTableBody.appendChild(tr);
    });
  }

  function makeRowBtn(label, kind, handler) {
    const btn = document.createElement('button');
    btn.className = 'row-action' + (kind === 'danger' ? ' danger' : kind === 'primary' ? ' primary' : '');
    btn.type = 'button';
    btn.textContent = label;
    btn.addEventListener('click', handler);
    return btn;
  }

  async function saveModels() {
    const res = await window.appApi.configSaveModels(cfg.models);
    if (!res || !res.ok) {
      showToast((res && res.error) || '保存失败', 'error');
      return false;
    }
    return true;
  }

  document.querySelector('[data-action="model-add"]').addEventListener('click', () => {
    openModelForm(null);
  });

  function openModelForm(existing) {
    const isEdit = !!existing;
    const cfg0 = (existing && existing.config) || {};
    const fields = [
      makeField('名称', 'name', { value: existing ? existing.name : '', placeholder: '如 deepseek / my-relay' }),
      makeField('类型', 'type', {
        type: 'select',
        value: existing ? existing.type : 'deepseek',
        options: [
          { value: 'deepseek', label: 'deepseek（DeepSeek 官方）' },
          { value: 'relay', label: 'relay（中转站 / OpenAI 兼容）' },
        ],
      }),
      makeField('API Key', 'api_key', { type: 'password', value: cfg0.api_key || '', placeholder: 'sk-...' }),
      makeField('Base URL', 'base_url', { value: cfg0.base_url || '', placeholder: 'https://api.deepseek.com/v1' }),
      makeField('Model ID', 'model_id', { value: cfg0.model_id || '', placeholder: 'deepseek-chat' }),
      makeField('支持视觉', 'supports_vision', { type: 'checkbox', value: !!cfg0.supports_vision }),
      makeField('超时（秒）', 'timeout', { type: 'number', value: cfg0.timeout || 30 }),
    ].join('');
    openFormModal(isEdit ? '编辑模型配置' : '新增模型配置', fields, (vals) => {
      if (!vals.name) { showToast('名称不能为空', 'error'); return false; }
      const providers = cfg.models.providers || [];
      const conflict = providers.find((p) => p.name === vals.name && (!isEdit || p !== existing));
      if (conflict) { showToast('已存在同名模型：' + vals.name, 'error'); return false; }
      const newProvider = {
        name: vals.name,
        type: vals.type === 'deepseek' ? 'deepseek' : 'relay',
        config: {
          api_key: vals.api_key || '',
          base_url: vals.base_url || '',
        },
      };
      if (vals.model_id) newProvider.config.model_id = vals.model_id;
      if (typeof vals.supports_vision === 'boolean') newProvider.config.supports_vision = vals.supports_vision;
      if (Number.isFinite(vals.timeout)) newProvider.config.timeout = Number(vals.timeout);
      if (isEdit) {
        const idx = providers.indexOf(existing);
        if (idx >= 0) providers[idx] = newProvider;
      } else {
        providers.push(newProvider);
      }
      cfg.models.providers = providers;
      // 如果当前没有 active_provider，则把第一个设为默认
      if (!cfg.models.active_provider && providers.length > 0) {
        cfg.models.active_provider = providers[0].name;
      }
      saveModels().then((ok) => {
        if (ok) {
          // 同步顶部下拉
          MODEL_LABEL[newProvider.name] = newProvider.name;
          MODEL_VISION[newProvider.name] = !!newProvider.config.supports_vision;
          if (isEdit && existing && existing.name !== newProvider.name) {
            delete MODEL_LABEL[existing.name];
            delete MODEL_VISION[existing.name];
          }
          rebuildModelSelect();
          renderModelsTable();
          showToast(isEdit ? '已更新' : '已新增', 'success');
        }
      });
    });
  }

  function editModel(p) { openModelForm(p); }

  async function deleteModel(name) {
    if (!confirm('确定删除模型配置 "' + name + '"？')) return;
    cfg.models.providers = (cfg.models.providers || []).filter((p) => p.name !== name);
    if (cfg.models.active_provider === name) {
      cfg.models.active_provider = (cfg.models.providers[0] && cfg.models.providers[0].name) || '';
    }
    delete MODEL_LABEL[name];
    delete MODEL_VISION[name];
    const ok = await saveModels();
    if (ok) {
      if (cfg.models.active_provider) {
        await window.appApi.configSetActive(cfg.models.active_provider);
      }
      rebuildModelSelect();
      renderModelsTable();
      showToast('已删除', 'success');
    }
  }

  async function setActiveModel(name) {
    cfg.models.active_provider = name;
    const ok = await saveModels();
    if (!ok) return;
    const res = await window.appApi.configSetActive(name);
    if (!res || !res.ok) {
      showToast((res && res.error) || '设置默认失败', 'error');
      return;
    }
    state.currentModel = name;
    rebuildModelSelect();
    renderModelsTable();
    showToast('已设为默认：' + name, 'success');
  }

  async function testConnection(p) {
    showBusy('测试连接中…');
    try {
      // 构造 provider_config（form 形式）
      const providerConfig = {
        name: p.name,
        type: p.type,
        api_key: (p.config && p.config.api_key) || '',
        base_url: (p.config && p.config.base_url) || '',
        model_id: (p.config && p.config.model_id) || '',
        supports_vision: !!(p.config && p.config.supports_vision),
        timeout: (p.config && p.config.timeout) || 30,
      };
      const res = await window.appApi.aiTestConnection(providerConfig);
      if (res && res.ok) {
        const vision = res.supports_vision ? '支持视觉' : '不支持视觉';
        showToast(`连接成功（${res.latency_ms}ms，${vision}）`, 'success');
      } else {
        showToast('连接失败：' + ((res && res.error) || '未知错误') + (res && res.latency_ms ? ` (${res.latency_ms}ms)` : ''), 'error');
      }
    } catch (err) {
      showToast('连接异常：' + err.message, 'error');
    } finally {
      hideBusy();
    }
  }

  // ============ 模板库 CRUD ============
  async function loadTemplates() {
    try {
      const list = await window.appApi.configLoadTemplates();
      cfg.templates = Array.isArray(list) ? list : [];
      renderTemplatesTable();
    } catch (err) {
      showToast('加载模板失败：' + err.message, 'error');
    }
  }

  async function saveTemplates() {
    const res = await window.appApi.configSaveTemplates(cfg.templates);
    if (!res || !res.ok) {
      showToast((res && res.error) || '保存模板失败', 'error');
      return false;
    }
    return true;
  }

  function renderTemplatesTable() {
    templatesTableBody.innerHTML = '';
    if (cfg.templates.length === 0) {
      const tr = document.createElement('tr');
      tr.innerHTML = '<td colspan="6" style="color:#8c8c8c;text-align:center;">暂无模板，可从图片识别 / docx 解析 / 导入 JSON</td>';
      templatesTableBody.appendChild(tr);
      return;
    }
    cfg.templates.forEach((t) => {
      const tr = document.createElement('tr');
      const isDefault = !!t.is_default;
      tr.innerHTML = `
        <td>${escapeHtml(t.name || t.id)}${isDefault ? ' <span class="badge on">默认</span>' : ''}</td>
        <td>${escapeHtml(t.source_type || '')}</td>
        <td>${escapeHtml(t.category || '')}</td>
        <td>${isDefault ? '<span class="badge dot on"></span>' : '<span class="badge dot"></span>'}</td>
        <td>${escapeHtml(formatDate(t.created_at))}</td>
        <td class="col-actions"></td>
      `;
      const actions = tr.querySelector('.col-actions');
      actions.appendChild(makeRowBtn('设为默认', 'primary', () => setDefaultTemplate(t.id)));
      actions.appendChild(makeRowBtn('编辑', () => editTemplateMeta(t)));
      actions.appendChild(makeRowBtn('导出', () => exportTemplate(t)));
      actions.appendChild(makeRowBtn('删除', 'danger', () => deleteTemplate(t.id)));
      templatesTableBody.appendChild(tr);
    });
  }

  function formatDate(s) {
    if (!s) return '';
    try {
      const d = new Date(s);
      if (isNaN(d.getTime())) return String(s);
      return d.toLocaleString();
    } catch (e) { return String(s); }
  }

  async function setDefaultTemplate(id) {
    const res = await window.appApi.templateUpdateMeta({ id, is_default: true });
    if (!res || !res.ok) {
      showToast((res && res.error) || '设置默认失败', 'error');
      return;
    }
    cfg.templates = res.templates || [];
    renderTemplatesTable();
    showToast('已设为默认', 'success');
  }

  function editTemplateMeta(t) {
    const fields = [
      makeField('名称', 'name', { value: t.name || '' }),
      makeField('分类', 'category', { value: t.category || '', placeholder: '如：本科论文' }),
      makeField('设为默认', 'is_default', { type: 'checkbox', value: !!t.is_default }),
    ].join('');
    openFormModal('编辑模板元数据', fields, (vals) => {
      if (!vals.name) { showToast('名称不能为空', 'error'); return false; }
      window.appApi.templateUpdateMeta({
        id: t.id,
        name: vals.name,
        category: vals.category,
        is_default: !!vals.is_default,
      }).then((res) => {
        if (!res || !res.ok) {
          showToast((res && res.error) || '保存失败', 'error');
          return;
        }
        cfg.templates = res.templates || [];
        renderTemplatesTable();
        showToast('已更新', 'success');
      });
    });
  }

  async function deleteTemplate(id) {
    if (!confirm('确定删除该模板？')) return;
    cfg.templates = cfg.templates.filter((t) => t.id !== id);
    const ok = await saveTemplates();
    if (ok) {
      renderTemplatesTable();
      showToast('已删除', 'success');
    }
  }

  async function exportTemplate(t) {
    const res = await window.appApi.templateExport(t);
    if (res && res.ok) {
      showToast('已导出：' + res.path, 'success');
    } else if (res && res.canceled) {
      // 用户取消，静默
    } else {
      showToast((res && res.error) || '导出失败', 'error');
    }
  }

  // 从图片识别
  document.querySelector('[data-action="tpl-from-image"]').addEventListener('click', async () => {
    // 选图
    const imgRes = await window.appApi.dialogOpenImage();
    if (!imgRes || !imgRes.ok) return;
    // 必须先有支持视觉的 provider
    const visionProvider = (cfg.models.providers || []).find(
      (p) => p.config && p.config.supports_vision && p.config.api_key
    );
    if (!visionProvider) {
      showToast('请先在模型配置中添加一个支持视觉且填了 API Key 的模型', 'error');
      return;
    }
    const modelId = visionProvider.config.model_id || prompt('请输入该模型的 Model ID（用于视觉识别）：', 'deepseek-vision');
    if (!modelId) return;
    showBusy('正在识别图片格式（可能耗时数十秒）…');
    try {
      const tplName = prompt('为模板命名（可留空）：', '') || undefined;
      const res = await window.appApi.templateFromImage({
        image_path: imgRes.path,
        provider_name: visionProvider.name,
        model_id: modelId,
        name: tplName,
      });
      if (res && res.ok && res.template) {
        addTemplateToLocal(res.template);
      } else {
        showToast('识别失败：' + ((res && res.error) || '未知错误'), 'error');
      }
    } catch (err) {
      showToast('识别异常：' + err.message, 'error');
    } finally {
      hideBusy();
    }
  });

  // 从 docx 解析
  document.querySelector('[data-action="tpl-from-docx"]').addEventListener('click', async () => {
    const docRes = await window.appApi.dialogOpenDocx();
    if (!docRes || !docRes.ok) return;
    const tplName = prompt('为模板命名（可留空）：', '') || undefined;
    showBusy('正在解析 docx…');
    try {
      const res = await window.appApi.templateFromDocx({ docx_path: docRes.path, name: tplName });
      if (res && res.ok && res.template) {
        addTemplateToLocal(res.template);
      } else {
        showToast('解析失败：' + ((res && res.error) || '未知错误'), 'error');
      }
    } catch (err) {
      showToast('解析异常：' + err.message, 'error');
    } finally {
      hideBusy();
    }
  });

  // 合并两个已有模板
  document.querySelector('[data-action="tpl-merge"]').addEventListener('click', async () => {
    if (cfg.templates.length < 2) {
      showToast('至少需要两个本地模板才能合并', 'error');
      return;
    }
    const options = cfg.templates.map((t, i) => `${i + 1}. ${t.name || t.id} [${t.source_type}]`).join('\n');
    const imgIdx = parseInt(prompt('选择图片模板序号：\n' + options, '1'), 10) - 1;
    if (isNaN(imgIdx) || imgIdx < 0 || imgIdx >= cfg.templates.length) {
      showToast('序号无效', 'error');
      return;
    }
    const docxIdx = parseInt(prompt('选择 docx 模板序号：\n' + options, '1'), 10) - 1;
    if (isNaN(docxIdx) || docxIdx < 0 || docxIdx >= cfg.templates.length || docxIdx === imgIdx) {
      showToast('序号无效或与图片模板相同', 'error');
      return;
    }
    const imgTpl = cfg.templates[imgIdx];
    const docxTpl = cfg.templates[docxIdx];
    const tplName = prompt('为合并后模板命名（可留空）：', '') || undefined;
    showBusy('正在合并模板…');
    try {
      // 先把两个模板注册到 template-engine 内存
      const regImg = await window.appApi.templateRegister(imgTpl);
      if (!regImg || !regImg.ok) {
        showToast('注册图片模板失败：' + ((regImg && regImg.error) || ''), 'error');
        return;
      }
      const regDocx = await window.appApi.templateRegister(docxTpl);
      if (!regDocx || !regDocx.ok) {
        showToast('注册 docx 模板失败：' + ((regDocx && regDocx.error) || ''), 'error');
        return;
      }
      const res = await window.appApi.templateMerge({
        image_template_id: regImg.template_id,
        docx_template_id: regDocx.template_id,
        name: tplName,
      });
      if (res && res.ok && res.template) {
        addTemplateToLocal(res.template);
      } else {
        showToast('合并失败：' + ((res && res.error) || '未知错误'), 'error');
      }
    } catch (err) {
      showToast('合并异常：' + err.message, 'error');
    } finally {
      hideBusy();
    }
  });

  // 导入 JSON
  document.querySelector('[data-action="tpl-import"]').addEventListener('click', async () => {
    const jsonRes = await window.appApi.dialogOpenJson();
    if (!jsonRes || !jsonRes.ok) return;
    showBusy('正在校验并导入…');
    try {
      const res = await window.appApi.templateImportJson(jsonRes.path);
      if (res && res.ok && res.template) {
        addTemplateToLocal(res.template);
      } else {
        showToast('导入失败：' + ((res && res.error) || '未知错误'), 'error');
      }
    } catch (err) {
      showToast('导入异常：' + err.message, 'error');
    } finally {
      hideBusy();
    }
  });

  async function addTemplateToLocal(template) {
    if (!template || !template.id) {
      showToast('模板数据无效', 'error');
      return;
    }
    // 补本地元数据字段（不覆盖已有）
    if (!template.category) template.category = '';
    if (typeof template.is_default !== 'boolean') template.is_default = cfg.templates.length === 0;
    // 同 ID 替换
    cfg.templates = cfg.templates.filter((t) => t.id !== template.id);
    cfg.templates.push(template);
    if (template.is_default) {
      cfg.templates.forEach((t) => { if (t.id !== template.id) t.is_default = false; });
    }
    const ok = await saveTemplates();
    if (ok) {
      renderTemplatesTable();
      showToast('模板已添加：' + (template.name || template.id), 'success');
    }
  }

  // ============ 快捷指令 CRUD ============
  async function loadShortcuts() {
    try {
      const list = await window.appApi.configLoadShortcuts();
      cfg.shortcuts = Array.isArray(list) ? list : [];
      // 若为空，写入一条示例（仅第一次）
      if (cfg.shortcuts.length === 0) {
        cfg.shortcuts.push({
          id: 'sc_' + Date.now().toString(36),
          name: '格式化选区为正文',
          prompt: '请将当前选区格式化为辽宁大学正文样式（宋体小四、1.5 倍行距、首行缩进 2 字符）',
          shortcut_key: 'Ctrl+Shift+F',
          enabled: true,
        });
        await window.appApi.configSaveShortcuts(cfg.shortcuts);
      }
      renderShortcutsTable();
      renderShortcutMenu();
    } catch (err) {
      showToast('加载快捷指令失败：' + err.message, 'error');
    }
  }

  async function saveShortcuts() {
    const res = await window.appApi.configSaveShortcuts(cfg.shortcuts);
    if (!res || !res.ok) {
      showToast((res && res.error) || '保存快捷指令失败', 'error');
      return false;
    }
    return true;
  }

  function renderShortcutsTable() {
    shortcutsTableBody.innerHTML = '';
    if (cfg.shortcuts.length === 0) {
      const tr = document.createElement('tr');
      tr.innerHTML = '<td colspan="5" style="color:#8c8c8c;text-align:center;">暂无快捷指令，点击"新增快捷指令"添加</td>';
      shortcutsTableBody.appendChild(tr);
      return;
    }
    cfg.shortcuts.forEach((s) => {
      const tr = document.createElement('tr');
      tr.innerHTML = `
        <td>${escapeHtml(s.name || '')}</td>
        <td>${escapeHtml((s.prompt || '').slice(0, 80))}${(s.prompt || '').length > 80 ? '…' : ''}</td>
        <td>${escapeHtml(s.shortcut_key || '')}</td>
        <td>${s.enabled ? '<span class="badge on">启用</span>' : '<span class="badge off">禁用</span>'}</td>
        <td class="col-actions"></td>
      `;
      const actions = tr.querySelector('.col-actions');
      actions.appendChild(makeRowBtn('编辑', () => editShortcut(s)));
      actions.appendChild(makeRowBtn(s.enabled ? '禁用' : '启用', () => toggleShortcut(s)));
      actions.appendChild(makeRowBtn('删除', 'danger', () => deleteShortcut(s.id)));
      shortcutsTableBody.appendChild(tr);
    });
  }

  document.querySelector('[data-action="sc-add"]').addEventListener('click', () => {
    openShortcutForm(null);
  });

  function openShortcutForm(existing) {
    const isEdit = !!existing;
    const fields = [
      makeField('名称', 'name', { value: existing ? existing.name : '', placeholder: '如 格式化选区为正文' }),
      makeField('Prompt', 'prompt', {
        type: 'textarea',
        value: existing ? existing.prompt : '',
        placeholder: '如 请将当前选区格式化为辽宁大学正文样式…',
      }),
      makeField('快捷键', 'shortcut_key', {
        value: existing ? existing.shortcut_key : '',
        placeholder: '如 Ctrl+Shift+F',
        help: '格式：Ctrl+Shift+F / Ctrl+Alt+1 等；与浏览器/系统快捷键冲突时不会触发',
      }),
      makeField('启用', 'enabled', { type: 'checkbox', value: existing ? existing.enabled : true }),
    ].join('');
    openFormModal(isEdit ? '编辑快捷指令' : '新增快捷指令', fields, (vals) => {
      if (!vals.name) { showToast('名称不能为空', 'error'); return false; }
      if (!vals.prompt) { showToast('Prompt 不能为空', 'error'); return false; }
      const newShortcut = {
        id: existing ? existing.id : ('sc_' + Date.now().toString(36) + Math.random().toString(36).slice(2, 5)),
        name: vals.name,
        prompt: vals.prompt,
        shortcut_key: vals.shortcut_key || '',
        enabled: !!vals.enabled,
      };
      if (isEdit) {
        const idx = cfg.shortcuts.findIndex((x) => x.id === existing.id);
        if (idx >= 0) cfg.shortcuts[idx] = newShortcut;
      } else {
        cfg.shortcuts.push(newShortcut);
      }
      saveShortcuts().then((ok) => {
        if (ok) {
          renderShortcutsTable();
          renderShortcutMenu();
          showToast(isEdit ? '已更新' : '已新增', 'success');
        }
      });
    });
  }

  function editShortcut(s) { openShortcutForm(s); }

  async function toggleShortcut(s) {
    s.enabled = !s.enabled;
    const ok = await saveShortcuts();
    if (ok) {
      renderShortcutsTable();
      renderShortcutMenu();
      showToast(s.enabled ? '已启用' : '已禁用', 'success');
    }
  }

  async function deleteShortcut(id) {
    if (!confirm('确定删除该快捷指令？')) return;
    cfg.shortcuts = cfg.shortcuts.filter((s) => s.id !== id);
    const ok = await saveShortcuts();
    if (ok) {
      renderShortcutsTable();
      renderShortcutMenu();
      showToast('已删除', 'success');
    }
  }

  // ============ 主对话面板：快捷指令下拉 + 快捷键监听 ============
  function renderShortcutMenu() {
    shortcutMenu.innerHTML = '';
    const enabled = cfg.shortcuts.filter((s) => s.enabled);
    if (enabled.length === 0) {
      shortcutMenu.hidden = true;
      shortcutTrigger.title = '快捷指令（暂无）';
      return;
    }
    shortcutTrigger.title = '快捷指令（' + enabled.length + '）';
    enabled.forEach((s) => {
      const li = document.createElement('li');
      li.setAttribute('role', 'option');
      li.textContent = s.name;
      li.title = s.prompt;
      if (s.shortcut_key) {
        const key = document.createElement('span');
        key.className = 'sc-key';
        key.textContent = s.shortcut_key;
        li.appendChild(key);
      }
      li.addEventListener('click', () => {
        applyShortcutToInput(s);
        closeShortcutMenu();
      });
      shortcutMenu.appendChild(li);
    });
  }

  function applyShortcutToInput(s) {
    msgInput.value = s.prompt || '';
    msgInput.focus();
    msgInput.style.height = 'auto';
    msgInput.style.height = Math.min(msgInput.scrollHeight, 120) + 'px';
  }

  function openShortcutMenu() {
    shortcutMenu.hidden = false;
    shortcutTrigger.setAttribute('aria-expanded', 'true');
  }
  function closeShortcutMenu() {
    shortcutMenu.hidden = true;
    shortcutTrigger.setAttribute('aria-expanded', 'false');
  }

  shortcutTrigger.addEventListener('click', (e) => {
    e.stopPropagation();
    if (shortcutMenu.hidden) openShortcutMenu();
    else closeShortcutMenu();
  });

  document.addEventListener('click', (e) => {
    if (!shortcutMenu.hidden && !shortcutTrigger.contains(e.target) && !shortcutMenu.contains(e.target)) {
      closeShortcutMenu();
    }
  });

  // 快捷键监听：解析 "Ctrl+Shift+F" 形式
  document.addEventListener('keydown', (e) => {
    // 不在输入框聚焦时也允许触发；但若弹出了模态则跳过
    if (!configModal.classList.contains('hidden')) return;
    if (e.isComposing) return;
    const parts = parseShortcutEvent(e);
    if (!parts) return;
    const match = cfg.shortcuts.find((s) => s.enabled && sameShortcut(s.shortcut_key, parts));
    if (match) {
      e.preventDefault();
      applyShortcutToInput(match);
    }
  });

  function parseShortcutEvent(e) {
    if (!e.ctrlKey && !e.metaKey && !e.altKey) return null;
    const mods = [];
    if (e.ctrlKey) mods.push('ctrl');
    if (e.metaKey) mods.push('meta');
    if (e.altKey) mods.push('alt');
    if (e.shiftKey) mods.push('shift');
    let key = e.key;
    if (key === ' ') key = 'Space';
    if (key.length === 1) key = key.toUpperCase();
    return { mods: mods.slice().sort(), key: key };
  }

  function sameShortcut(shortcutStr, parsed) {
    if (!shortcutStr) return false;
    const tokens = shortcutStr.split('+').map((t) => t.trim().toLowerCase()).filter(Boolean);
    const mods = tokens.filter((t) => ['ctrl', 'control', 'meta', 'cmd', 'command', 'alt', 'shift'].includes(t));
    const keyTokens = tokens.filter((t) => !['ctrl', 'control', 'meta', 'cmd', 'command', 'alt', 'shift'].includes(t));
    if (keyTokens.length !== 1) return false;
    const wantMods = mods.map((m) => {
      if (m === 'control') return 'ctrl';
      if (m === 'cmd' || m === 'command') return 'meta';
      return m;
    }).slice().sort();
    if (wantMods.join(',') !== parsed.mods.join(',')) return false;
    const wantKey = keyTokens[0].length === 1 ? keyTokens[0].toUpperCase() : keyTokens[0];
    return wantKey === parsed.key;
  }

  // ============ 初始化 ============
  async function init() {
    applyVisionState();
    renderMessages();
    renderAttachmentChips();

    // 恢复上次的分屏比例
    try {
      const ratio = await window.appApi.getRatio();
      const r = Number.isFinite(ratio) ? ratio : 0.5;
      setRatio(r);
    } catch (err) {
      setRatio(0.5);
    }

    // 预加载模型配置（不动 UI）
    try {
      await loadModels();
    } catch (err) {
      // 静默：loadModels 内部已 showToast
    }
  }

  init();
})();
