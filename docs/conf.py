"""Configuration file for the Sphinx documentation builder."""

from __future__ import annotations

import builtins
import sys
from pathlib import Path

import sphinx.util.inspect

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.append(str(ROOT / "docs" / "extensions"))

builtins.__sphinx__ = True  # type: ignore
from steam import Enum, __version__

# -- Project information

project = "steam.py (fork)"
author = "Gobot1234"
copyright = "2020, Gobot1234"
release = version = __version__
language = "en"

# -- General configuration

extensions = [
    "sphinx.ext.autodoc",
    "sphinx.ext.extlinks",
    "sphinx.ext.intersphinx",
    "sphinx.ext.napoleon",
    "sphinx_copybutton",
    "sphinx_iconify",
    "myst_parser",
    # local ones from docs/extensions
    "attributetable",
    "resourcelinks",
    "source",
    "type_links",
]

exclude_patterns = ["_build"]

toc_object_entries_show_parents = "hide"
autodoc_member_order = "bysource"
autodoc_typehints = "description"
autodoc_typehints_description_target = "documented_params"

intersphinx_mapping = {
    "py": ("https://docs.python.org/3", None),
    "aio": ("https://docs.aiohttp.org/en/stable", None),
}
# without a timeout a stalled inventory download hangs the whole build
intersphinx_timeout = 15

rst_prolog = """
.. |coro| replace:: This function is a |coroutine_link|_.
.. |maybecoro| replace:: This function *could be a* |coroutine_link|_.
.. |coroutine_link| replace:: *coroutine*
.. _coroutine_link: https://docs.python.org/3/library/asyncio-task.html#coroutine
.. |maybecallabledeco| replace:: A decorator that *could be called*.
"""

REPOSITORY = "https://github.com/Aluerie/steam.py"
DISCORD = "https://discord.gg/MQ68WUS"

extlinks = {
    "issue": ("https://github.com/Gobot1234/steam.py/issues/%s", "GH-%s"),
    "works": ("https://partner.steamgames.com/doc/%s", None),
}

resource_links = {
    "discord": DISCORD,
    "examples": f"{REPOSITORY}/tree/main/examples",
}

# -- Options for HTML output

html_theme = "shibuya"
html_title = project
html_favicon = "images/favicon.ico"
html_static_path = ["_static"]
templates_path = ["_templates"]
# the theme's default without edit-this-page.html, which _templates/partials/page-bottom.html shows instead
html_sidebars = {
    "**": [
        "sidebars/localtoc.html",
        "sidebars/repo-stats.html",
        "sidebars/carbon-ads.html",
        "sidebars/ethical-ads.html",
    ]
}
html_css_files = ["custom.css"]

html_theme_options = {
    "accent_color": "blue",
    "github_url": REPOSITORY,
    "show_ai_links": False,
    "nav_links": [
        {"title": "🚀 Quickstart", "url": "quickstart"},
        {"title": "📚 API", "url": "api"},
        {
            "title": "🧩 Extensions",
            "children": [
                {"title": "⌨️ steam.ext.commands", "url": "ext/commands/index", "summary": "Bot commands framework"},
                {
                    "title": '<iconify-icon icon="simple-icons:counterstrike"></iconify-icon> steam.ext.csgo',
                    "url": "ext/csgo/index",
                    "summary": "CS:GO Game Coordinator client",
                },
                {
                    "title": '<iconify-icon icon="thesvg-color:dota-2"></iconify-icon> steam.ext.dota2',
                    "url": "ext/dota2/index",
                    "summary": "Dota 2 Game Coordinator client",
                },
                {"title": "🎩 steam.ext.tf2", "url": "ext/tf2/index", "summary": "TF2 Game Coordinator client"},
            ],
        },
        {"title": "❓ F.A.Q", "url": "faq"},
    ],
}

html_context = {
    "source_type": "github",
    "source_user": "Aluerie",
    "source_repo": "steam.py",
    "source_version": "main",
    "source_docs_path": "/docs/",
    "source_edit_template": f"{REPOSITORY}/edit/main/docs/{{}}",
}


# steam.Enum isn't an enum.Enum subclass, so teach autodoc to recognise it
sphinx.util.inspect.isenumclass = lambda x: isinstance(x, type) and issubclass(x, Enum)
sphinx.util.inspect.isenumattribute = lambda x: isinstance(x, Enum)
