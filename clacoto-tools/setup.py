"""Ship the tools docs inside the wheel as `clacoto_tools/docs/`.

The package itself is declared in `pyproject.toml`; this hook adds the docs package mapped to
the member's `docs/` directory, with `pyproject.toml` package-data picking the four page
folders and their readme.
"""
from setuptools import find_namespace_packages, setup

setup(
    packages=find_namespace_packages(where='.', include=['clacoto_tools*']) + ['clacoto_tools.docs'],
    package_dir={'': '.', 'clacoto_tools.docs': 'docs'},
)
