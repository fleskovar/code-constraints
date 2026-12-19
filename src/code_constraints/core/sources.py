"""The source folders of one codebase.

`source:` in `rules.yaml` names one folder or a list of folders. Every engine
reads the files through `SourceTree.files`, so "which files, and what is each
one called" has one answer:

* only the listed folders are read, so a folder that is not listed is out;
* when two listed folders nest, a file belongs to the innermost one, and it is
  read once;
* a package name is relative to the listed folder (`SourceFile.module`);
* a location is relative to `root` (`SourceFile.rel`).

With one folder, `root` is that folder, so both paths are the same.
"""

from __future__ import annotations

import os
from collections.abc import Iterable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import NamedTuple


class SourceFile(NamedTuple):
    path: Path
    #: relative to the root of the tree: the location that the model shows
    rel: Path
    #: relative to the listed folder: the package name comes from it
    module: Path


@dataclass(frozen=True)
class SourceTree:
    root: Path
    folders: tuple[Path, ...]
    #: the folder of the `rules.yaml` that governs this code. None: the engines
    #: look for a `.cdec/` folder above `root`.
    config_dir: Path | None = None

    @classmethod
    def of(cls, source: Path | str | SourceTree) -> SourceTree:
        """A tree from a tree, or from the path of one folder."""
        if isinstance(source, SourceTree):
            return source
        folder = Path(source).resolve()
        return cls(folder, (folder,))

    @classmethod
    def at(
        cls, folders: Iterable[Path], project_root: Path, config_dir: Path | None = None
    ) -> SourceTree:
        """The tree of the listed folders. With two or more, locations are
        relative to the project folder, or to the folder above it that holds
        them all. Raises `ValueError` when the folders are on two drives."""
        listed = tuple(dict.fromkeys(f.resolve() for f in folders))
        if len(listed) == 1:
            return cls(listed[0], listed, config_dir)
        root = Path(os.path.commonpath([project_root.resolve(), *listed]))
        return cls(root, listed, config_dir)

    def __str__(self) -> str:
        return ", ".join(str(f) for f in self.folders)

    def require(self) -> SourceTree:
        """This tree, or a `ValueError` that names the folder that is missing."""
        for folder in self.folders:
            if not folder.is_dir():
                raise ValueError(f"not a directory: {folder}")
        return self

    def files(self, *suffixes: str) -> list[SourceFile]:
        """Every file with one of the suffixes, sorted by path."""
        found: dict[Path, SourceFile] = {}
        # The longest path comes last, so the innermost folder wins.
        for folder in sorted(self.folders, key=lambda f: len(f.parts)):
            for suffix in suffixes:
                for path in folder.rglob(f"*{suffix}"):
                    found[path] = SourceFile(
                        path, path.relative_to(self.root), path.relative_to(folder)
                    )
        return [found[path] for path in sorted(found)]

    def module_of(self, path: Path) -> Path | None:
        """The path that gives the package name of `path`. None: the file is not
        in a listed folder."""
        inside = [f for f in self.folders if path.is_relative_to(f)]
        return path.relative_to(max(inside, key=lambda f: len(f.parts))) if inside else None

    def rebase(self, old: Path, new: Path) -> SourceTree:
        """The same folders in a copy of `old` at `new` (a git checkout). A
        folder that the copy does not have is left out. Raises `ValueError`
        when a folder is not inside `old`."""

        def moved(path: Path) -> Path:
            return new / path.resolve().relative_to(old.resolve())

        folders = tuple(f for f in map(moved, self.folders) if f.is_dir())
        config = moved(self.config_dir) if self.config_dir is not None else None
        return replace(
            self,
            root=moved(self.root),
            folders=folders,
            config_dir=config if config is not None and config.is_dir() else None,
        )


#: What an engine accepts as its source: the path of one folder, or a tree.
Source = Path | SourceTree
