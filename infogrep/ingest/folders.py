"""Folders as search results: one searchable document per folder.

A folder is found by what a person knows it by: its name, its path, and the names of what
is in it (its subfolders and files, never their content). Each folder becomes one document
in the keyword index, beside the files' passages, built from the folder tree the metadata
graph uses (:func:`infogrep.ingest.graph.build_folder_tree`): so only folders holding
indexed files appear, listing only those files.

A folder's document changes only when something is added to it or removed from it, so an
incremental reindex rewrites just the folders above the files that came or went.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from pathlib import PurePosixPath

from .graph import ROOT

# The shape of a folder's document. An index whose folders were written in another one
# (or before folders were searchable) has them all written afresh on its next reindex,
# each replacing the old by its id, so folder_id must keep giving the same ids.
# 2: an indexed "kind" field, so a search can keep only folders.
FORMAT = "2"
_MAX_ENTRIES = 200  # names listed per folder: the largest hold thousands


def folder_id(folder: str) -> str:
    """A folder's passage id. A file's path never ends in "/", so it can't be one."""
    return f"{folder}/#0"


def ancestors(paths: Iterable[str]) -> set[str]:
    """Every folder above the given files: the only ones whose contents change when those
    files come or go (a new subfolder changes its parent, and so on up)."""
    out: set[str] = set()
    for rel in paths:
        parent = PurePosixPath(rel).parent
        while str(parent) != "." and str(parent) not in out:
            out.add(str(parent))
            parent = parent.parent
    return out


def folder_rows(tree: dict[str, dict], folders: Iterable[str] | None = None) -> Iterator[dict]:
    """Search documents for ``folders`` (every folder in ``tree`` by default), shaped like
    the manifest's passage rows plus ``kind`` "folder" and how many files and subfolders
    the folder holds. The indexed folder itself is left out: every search is already in
    it. A folder not in the tree (it no longer holds an indexed file) has none."""
    for folder in sorted(tree if folders is None else folders):
        node = tree.get(folder)
        if folder == ROOT or node is None:
            continue
        subfolders = sorted(PurePosixPath(sub).name for sub in node["subfolders"])
        files = sorted(node["files"])
        names = [f"{name}/" for name in subfolders] + files
        yield {
            "passage_id": folder_id(folder),
            "path": folder,
            "text": "\n".join(names[:_MAX_ENTRIES]),
            "page": None,
            "offset": 0,
            "kind": "folder",
            "n_files": len(files),
            "n_subfolders": len(subfolders),
        }
