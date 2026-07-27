"""模型路由：根据 provider_name 取得对应 Provider 实例（缓存）。

注册时保存 (provider_cls, config)，首次取用时实例化并缓存；
重新注册同名 Provider 会失效旧缓存。线程安全。
"""
from __future__ import annotations

import threading
from typing import Dict, List, Optional, Tuple, Type

from .providers.base import BaseProvider


class ModelRouter:
    """Provider 注册表与实例缓存。"""

    def __init__(self) -> None:
        self._registry: Dict[str, Tuple[Type[BaseProvider], dict]] = {}
        self._instances: Dict[str, BaseProvider] = {}
        self._lock = threading.Lock()

    def register_provider(
        self, name: str, provider_cls: Type[BaseProvider], config: dict
    ) -> None:
        """注册一个 Provider 工厂（类 + 配置），失效旧实例缓存。"""
        if not name:
            raise ValueError("provider name must not be empty")
        if not isinstance(name, str) or not issubclass(provider_cls, BaseProvider):
            raise ValueError("provider_cls must be a BaseProvider subclass")
        with self._lock:
            self._registry[name] = (provider_cls, config or {})
            # 重新注册时失效旧缓存，下次取用重建实例以应用新配置
            self._instances.pop(name, None)

    def get_provider(self, name: str) -> BaseProvider:
        """按名取 Provider 实例，首次取用时实例化并缓存。"""
        with self._lock:
            if name in self._instances:
                return self._instances[name]
            if name not in self._registry:
                raise KeyError(f"Provider not registered: {name}")
            provider_cls, config = self._registry[name]
            instance = provider_cls(config)
            self._instances[name] = instance
            return instance

    def list_providers(self) -> List[str]:
        with self._lock:
            return list(self._registry.keys())

    def is_registered(self, name: str) -> bool:
        with self._lock:
            return name in self._registry
