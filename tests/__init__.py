"""tests 包入口：在导入任何测试模块之前，把数据目录默认隔离到临时目录。

工程规范（docs/AGENTS.md §7）规定单模块用 `python -m unittest tests.<模块>` 运行，
Python 会先导入 `tests` 包再导入测试模块，因此这里的钩子一定跑在测试模块 import
`app.core.*` 之前。生产进程从不导入 tests，对正常运行零影响。

逃生口见 :mod:`tests.data_isolation`。
"""

from __future__ import annotations

from tests.data_isolation import install as _install

_install()
