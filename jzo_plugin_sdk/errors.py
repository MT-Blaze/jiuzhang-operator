"""插件公共异常：录题拒绝与后端不可用。"""

from __future__ import annotations


class EntryRejected(ValueError):
    """录题表单不合格；``errors`` 是逐条可读原因，不写半截数据。"""

    def __init__(self, errors: list[str] | str) -> None:
        self.errors = [errors] if isinstance(errors, str) else list(errors)
        super().__init__("；".join(self.errors))


class BackendUnavailable(RuntimeError):
    """请求的插件能力没有 provider：未安装、未启用、加载失败或启动失败。"""


class BankError(Exception):
    """题库操作的业务错误：调用方能落到 400，且不带半截写入。"""


class BankNotFound(BankError):
    """题目或大纲节点不存在（映射 404）。"""


class BankConflict(BankError):
    """同一身份重复写入（映射 409）。"""


class BankImportError(BankError):
    """批量导入被拒：逐题校验没过。``errors`` 逐题给出序号、ID 与报错。"""

    def __init__(self, errors: list[dict]) -> None:
        self.errors = errors
        super().__init__(f"{len(errors)} 道题不符合 Schema，导入已整体回滚")
