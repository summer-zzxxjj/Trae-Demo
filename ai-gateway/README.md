# ai-gateway

AI 网关（Python）。提供统一 Provider 接口，默认接入 DeepSeek，
支持通过 OpenAI 兼容协议接入任意中转站模型，负责会话管理、上下文
裁剪、模型热切换与视觉能力探测/降级。

## 结构

- `src/ai_gateway/providers/base.py` Provider 抽象接口与数据模型（ChatMessage / ChatRequest / ChatResponse / ModelCapability / BaseProvider / 异常类）
- `src/ai_gateway/providers/deepseek.py` DeepSeek Provider（OpenAI 兼容）
- `src/ai_gateway/providers/relay.py` 中转站 Provider（通用 OpenAI 兼容）
- `src/ai_gateway/session.py` 会话管理、上下文裁剪、热切换
- `src/ai_gateway/router.py` 模型路由（Provider 注册 + 实例缓存）
- `src/ai_gateway/capability.py` 视觉能力探测与 UI 自适应降级
- `src/ai_gateway/rpc_server.py` RPC 暴露给桌面外壳
- `src/ai_gateway/__main__.py` 入口，解析 `--port` 启动 RPC

## 运行

```bash
python -m ai_gateway --port 0
# 启动后输出 AI_GATEWAY_PORT=<port>，桌面外壳据此连接
```

默认 providers 配置自动从 `config/defaults/models.json` 加载，
也可通过 `--defaults <path>` 或环境变量 `AI_GATEWAY_DEFAULTS` 指定。

## RPC 协议

POST 单端点，请求体 `{"method": "...", "params": {...}}`，
响应体 `{"ok": true, "result": {...}}` 或
`{"ok": false, "error": "...", "error_type": "..."}`。

支持方法：`ping` / `providers.list` / `providers.register` /
`session.create` / `session.chat` / `session.stream` /
`session.switch_model` / `session.list` / `session.delete` /
`capability.detect` / `capability.can_send_image`。

## 依赖

`openai >= 1.0`（无该包时模块仍可 import，运行时调用抛 RuntimeError 提示安装）。
