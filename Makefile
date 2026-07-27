# WPS AI 论文写作助手 - 跨平台开发脚本
# 目标平台为 Windows，但命令本身跨平台可用。
# 使用 `make <target>` 调用。

PYTHON_MODULES := wps-bridge ai-gateway template-engine

.PHONY: install install-python install-desktop dev build:win clean

install: install-python install-desktop

install-python:
	@for mod in $(PYTHON_MODULES); do \
		echo "==> pip install -e ./$$mod"; \
		pip install -e ./$$mod || exit 1; \
	done

install-desktop:
	@echo "==> npm install (desktop-shell)"
	npm --prefix desktop-shell install

dev:
	npm --prefix desktop-shell run dev

build:win:
	npm --prefix desktop-shell run build:win

clean:
	rm -rf desktop-shell/node_modules desktop-shell/dist desktop-shell/build
	rm -rf */*.egg-info */src/*/*.egg-info
	find . -type d -name __pycache__ -prune -exec rm -rf {} +
