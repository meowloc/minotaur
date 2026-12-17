"""Настройки Sphinx для документации «Минотавра».

Сборка из корня проекта:

    pip install -r requirements-dev.txt
    sphinx-build -b html docs docs/_build/html
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

project = "Minotaur"
author = "The Minotaur Contributors"
copyright = f"2026, {author}"
language = "ru"
smartquotes = False

extensions = [
    "sphinx.ext.autodoc",
    "sphinx.ext.napoleon",
    "sphinx.ext.viewcode",
]

exclude_patterns = ["_build"]

autodoc_default_options = {
    "members": True,
    "show-inheritance": True,
}
autodoc_member_order = "bysource"
autodoc_typehints = "description"
napoleon_numpy_docstring = False
napoleon_use_ivar = False

html_theme = "furo"
html_title = project
html_logo = "icons/monsters.svg"
html_favicon = "icons/monsters.svg"
html_static_path = ["_static"]
html_css_files = ["custom.css"]
html_theme_options = {
    "light_css_variables": {
        "color-brand-primary": "#7b3fd1",
        "color-brand-content": "#7b3fd1",
    },
    "dark_css_variables": {
        "color-brand-primary": "#b56bff",
        "color-brand-content": "#b56bff",
    },
}
