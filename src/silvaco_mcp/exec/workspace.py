"""案例工作区。

布局（Atlas 把 ``.log`` / ``.str`` 写在进程 cwd，所以 deck 与产物都放在根目录）：

```
cases/<case>/
  <deck>.in          输入 deck
  *.log / *.str      求解器产物
  logs/<job>.out     stdout + stderr
  job-<id>.json      作业记录
  results/           read_results 渲染出的 PNG
```
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from ..config import Settings

_SLUG_RE = re.compile(r"[^A-Za-z0-9._-]+")


def slugify(name: str) -> str:
    slug = _SLUG_RE.sub("-", name.strip()).strip("-._")
    return slug or "case"


@dataclass(frozen=True)
class CaseWorkspace:
    root: Path

    @property
    def logs(self) -> Path:
        return self.root / "logs"

    @property
    def results(self) -> Path:
        return self.root / "results"

    def ensure(self) -> "CaseWorkspace":
        self.root.mkdir(parents=True, exist_ok=True)
        self.logs.mkdir(exist_ok=True)
        self.results.mkdir(exist_ok=True)
        return self

    def artifacts(self) -> list[dict]:
        """列出案例目录下除日志与作业记录外的产物。"""
        if not self.root.is_dir():
            return []
        items: list[dict] = []
        for path in sorted(self.root.rglob("*")):
            if not path.is_file():
                continue
            relative = path.relative_to(self.root)
            if relative.parts[0] in {"logs"} or path.name.startswith("job-"):
                continue
            items.append(
                {
                    "path": str(relative).replace("\\", "/"),
                    "size": path.stat().st_size,
                }
            )
        return items


def prepare_case(settings: Settings, case: str) -> CaseWorkspace:
    workspace = CaseWorkspace(settings.case_dir(slugify(case)))
    return workspace.ensure()
