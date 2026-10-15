"""Which modules a question is about, from the topic phrases each manifest declares.

Used to offer the AI planner only the relevant modules' tools (a smaller, clearer request) and to keep the no-AI
router to the relevant modules. Conservative by design: when in doubt every module stays in, so this can make a
question cheaper to plan but never unanswerable.

Each manifest lists `topics` as (regular expression, weight): 3 for phrases that clearly belong to the module
("invoice", "product"), 1 for words modules share ("customers", "sales"). A module is SURE when it scores 3 or more.

* No module sure (only shared words, or nothing): None, meaning every module.
* Some modules sure: just those. A shared word ("customers") in the question is explained by the sure module, so a
  module that only matched shared words is left out (a question about one module's customers no longer pulls in
  another module).
* A module that declares no topics cannot be scored, so it is always kept.
* A bridge comes with the modules it depends on: included when all of them are, or when the bridge itself is sure
  (its dependencies are then added).
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from .contracts import ModuleKind, ModuleManifest

SURE = 3


def module_scores(question: str, modules: Sequence[ModuleManifest]) -> dict[str, int]:
    text = f" {question.lower()} "
    return {m.id: sum(weight for pattern, weight in m.topics if re.search(pattern, text)) for m in modules}


def select_modules(question: str, modules: Sequence[ModuleManifest]) -> set[str] | None:
    """The ids of the modules this question is about, or None when unsure (use every module)."""
    scores = module_scores(question, modules)
    plain = [m for m in modules if m.kind is not ModuleKind.BRIDGE]
    bridges = [m for m in modules if m.kind is ModuleKind.BRIDGE]
    sure = {m.id for m in plain if scores[m.id] >= SURE}
    sure_bridges = [b for b in bridges if scores[b.id] >= SURE]
    if not sure and not sure_bridges:
        return None
    selected = set(sure)
    for bridge in sure_bridges:
        selected |= {_module_of(dep) for dep in bridge.depends_on}
    selected |= {m.id for m in plain if not m.topics}  # a module that declares no topics cannot be ruled out
    selected |= {b.id for b in bridges if {_module_of(dep) for dep in b.depends_on} <= selected}
    if {m.id for m in plain} <= selected:
        return None  # everything is in anyway
    return selected


def _module_of(tool: str) -> str:
    return tool.split(".", 1)[0]


__all__ = ["SURE", "module_scores", "select_modules"]
