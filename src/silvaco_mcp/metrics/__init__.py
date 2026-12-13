"""度量层：数学原语 + 物理配方。

原语只回答数学问题；配方把原语组合成**带假设、带验证状态的物理量**，
并按 §9.2 的结果契约输出信封。
"""

from __future__ import annotations

from . import ac, primitives, transient
from .primitives import top_surface_profile
from .recipes import RECIPES, Recipe, get_recipe, run_deal_grove, run_diode_ideality, run_si_consumption

__all__ = [
    "RECIPES",
    "Recipe",
    "ac",
    "get_recipe",
    "primitives",
    "transient",
    "run_deal_grove",
    "run_diode_ideality",
    "run_si_consumption",
    "top_surface_profile",
]
