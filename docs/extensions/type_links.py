"""Link unqualified class names in annotations to the right class.

Annotations are mostly names imported under ``TYPE_CHECKING``, so all Sphinx has is e.g. ``User``, which exists in
``steam`` and in some of the extensions. Prefer the one from the module being documented, then the one from ``steam``.
"""

from __future__ import annotations

import builtins
from typing import TYPE_CHECKING, Any

from sphinx import addnodes
from sphinx.transforms.post_transforms import SphinxPostTransform

if TYPE_CHECKING:
    from sphinx.application import Sphinx


class QualifyClassNames(SphinxPostTransform):
    default_priority = 5  # before ReferencesResolver

    def run(self, **kwargs: Any) -> None:
        objects = self.env.domains.python_domain.objects
        for node in self.document.findall(addnodes.pending_xref):
            if node.get("refdomain") != "py" or node.get("reftype") != "class":
                continue
            name = node["reftarget"]
            if "." in name:
                continue
            if hasattr(builtins, name):
                node.attributes.pop("refspecific", None)  # otherwise "type" also matches every attribute called type
                continue
            for module in (node.get("py:module"), "steam"):
                if f"{module}.{name}" in objects:
                    node["reftarget"] = f"{module}.{name}"
                    break


def setup(app: Sphinx) -> dict[str, bool]:
    app.add_post_transform(QualifyClassNames)
    return {"parallel_read_safe": True}
