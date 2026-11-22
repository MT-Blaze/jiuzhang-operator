"""插件公共异常：录题拒绝与后端不可用。"""

from __future__ import annotations


class EntryRejected(ValueError):
    """录题表单不合格；``errors`` 是逐条可读原因，不写半截数据。"""

    def __init__(self, errors: list[str] | str) -> None:
        self.errors = [errors] if isinstance(errors, str) else list(errors)
        super().__init__("；".join(self.errors))


class BackendUnavailable(RuntimeError):
    """请求的插件能力没有 provider：未安装、未启用、加载失败或启动失败。"""
