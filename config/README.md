# config

配置中心与模板库（共享 schema 与默认配置）。

- `schemas/` JSON Schema 占位：模型配置、模板格式规则、快捷指令等
- `defaults/` 默认配置 JSON：
  - `models.json` AI 网关默认 providers（DeepSeek + 中转站占位），由 `ai-gateway` 启动时自动加载（API Key 留空，运行时由配置中心覆盖）
  - 后续：默认模板、快捷指令等

各模块按需引用本目录的 schema 与默认值，保证 wps-bridge /
ai-gateway / template-engine / desktop-shell 配置形态一致。
