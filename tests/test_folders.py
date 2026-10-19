"""Folders as search results: one keyword-index document per folder (names, never content)."""

import pytest

from infogrep.config import Config
from infogrep.engine import SearchEngine, _few_folders
from infogrep.indexer import Indexer
from infogrep.ingest.folders import _MAX_ENTRIES, FORMAT, ancestors, folder_id, folder_rows
from infogrep.ingest.graph import build_folder_tree
from infogrep.retrieval.base import FOLDER_TYPE, Result

_PATHS = [
    "Taxes/2024/receipts.pdf",
    "Taxes/2024/w2.pdf",
    "Taxes/2023/w2.pdf",
    "Recipes/cake.md",
    "top.txt",
]


def test_a_folder_is_described_by_its_subfolders_and_files():
    rows = {row["path"]: row for row in folder_rows(build_folder_tree(_PATHS))}
    assert set(rows) == {"Taxes", "Taxes/2024", "Taxes/2023", "Recipes"}  # not the root
    assert rows["Taxes"]["text"] == "2023/\n2024/"
    assert (rows["Taxes"]["n_subfolders"], rows["Taxes"]["n_files"]) == (2, 0)
    assert rows["Taxes/2024"]["text"] == "receipts.pdf\nw2.pdf"
    assert rows["Taxes/2024"]["passage_id"] == folder_id("Taxes/2024") == "Taxes/2024/#0"
    assert rows["Recipes"]["kind"] == "folder"


def test_a_large_folder_lists_only_its_first_names_but_counts_all():
    paths = [f"big/f{i:04}.txt" for i in range(_MAX_ENTRIES + 50)]
    (row,) = folder_rows(build_folder_tree(paths))
    assert len(row["text"].split("\n")) == _MAX_ENTRIES
    assert row["n_files"] == _MAX_ENTRIES + 50


def test_only_the_folders_above_files_that_came_or_went_change():
    assert ancestors(["a/b/c.txt", "a/d.txt", "e.txt"]) == {"a/b", "a"}
    tree = build_folder_tree(_PATHS)
    # A folder no longer in the tree has no document (so it is only deleted).
    assert [row["path"] for row in folder_rows(tree, {"Taxes", "gone"})] == ["Taxes"]


def _result(path, kind="file"):
    return Result(path, f"{path}#0", path, "", 1.0, "sparse", kind=kind)


def test_only_a_few_folders_are_kept_among_the_results():
    ranked = [_result(f"d{i}", "folder") for i in range(6)] + [_result(f"f{i}.txt") for i in range(10)]
    kept = _few_folders(ranked, 10)
    assert [r.path for r in kept] == ["d0", "d1", "d2"] + [f"f{i}.txt" for i in range(7)]
    assert len(_few_folders(ranked, 40)) == 16  # room for 10 folders out of 40


def _sparse_available() -> bool:
    try:
        from infogrep import anserini

        return anserini.available()
    except Exception:
        return False


needs_sparse = pytest.mark.skipif(not _sparse_available(), reason="Anserini jar/JDK21 not available")


def _tree(root):
    for rel, text in {
        "Taxes/2024/w2.txt": "wages and withholding",
        "Taxes/2024/notes.md": "deductions to claim",
        "报销/2024年/发票.txt": "餐费 交通费",
        "Recipes/cake.md": "flour sugar eggs",
    }.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    cfg = Config.load(root)
    cfg.dense.enabled = False
    cfg.graph.enabled = False
    return cfg


def _folders(engine, query, **kwargs):
    return [r for r in engine.search("sparse", query, k=10, **kwargs).results if r.kind == "folder"]


@needs_sparse
def test_a_folder_is_found_by_its_name_and_what_it_holds(tmp_path):
    cfg = _tree(tmp_path)
    Indexer(cfg).reindex()
    engine = SearchEngine(cfg)

    top = engine.search("sparse", "Taxes", k=10).results[0]
    assert (top.kind, top.path, top.filename, top.ext, top.size) == (
        "folder", "Taxes", "Taxes", None, None)
    assert top.abs_path == str(tmp_path / "Taxes")
    assert top.snippet == "1 subfolder: 2024/"
    assert top.to_dict()["kind"] == "folder"

    assert [r.path for r in _folders(engine, "报销")][:1] == ["报销"]  # a Chinese name
    # By the names of its files: "w2" and "notes" are both in Taxes/2024.
    assert _folders(engine, "w2 notes")[0].path == "Taxes/2024"
    assert _folders(engine, "Taxes", exts=("txt", "md")) == []  # a folder is no file type
    assert not _folders(engine, "flour sugar eggs")  # never by its files' content


@needs_sparse
def test_folders_follow_files_that_come_and_go(tmp_path):
    cfg = _tree(tmp_path)
    Indexer(cfg).reindex()

    (tmp_path / "Taxes/2025").mkdir()
    (tmp_path / "Taxes/2025/w2.txt").write_text("wages")
    (tmp_path / "Recipes/cake.md").unlink()
    Indexer(cfg).reindex()

    engine = SearchEngine(cfg)
    assert "Taxes/2025" in [r.path for r in _folders(engine, "2025")]
    taxes = next(r for r in _folders(engine, "Taxes") if r.path == "Taxes")
    assert taxes.snippet == "2 subfolders: 2024/, 2025/"
    assert _folders(engine, "Recipes") == []  # nothing indexed is left in it


@needs_sparse
def test_an_index_from_before_folders_gets_them_without_a_rebuild(tmp_path, monkeypatch):
    from infogrep.manifest import Manifest
    from infogrep.retrieval.sparse import SparseIndex

    cfg = _tree(tmp_path)
    Indexer(cfg).reindex()
    sparse = SparseIndex(cfg.sparse_dir, cfg.cache_dir, language=cfg.sparse.language)
    with Manifest(cfg.manifest_path) as manifest:  # the index as an older version left it
        sparse.build(manifest.iter_passages())
    assert sparse.built_folders() is None
    assert _folders(SearchEngine(cfg), "Taxes") == []

    monkeypatch.setattr(SparseIndex, "build", lambda *a, **k: pytest.fail("rebuilt"))
    Indexer(cfg).reindex()  # nothing changed on disk
    assert [r.path for r in _folders(SearchEngine(cfg), "Taxes")][:1] == ["Taxes"]
    assert sparse.built_folders() == FORMAT

    sparse.mark_folders("1")  # folders written before they had a "kind" to filter on
    Indexer(cfg).reindex()
    assert sparse.built_folders() == FORMAT
    only = SearchEngine(cfg).search("sparse", "Taxes", k=10, exts=(FOLDER_TYPE,)).results
    assert only and all(r.kind == "folder" for r in only)


@needs_sparse
def test_the_folder_type_keeps_only_folders_and_all_of_them(tmp_path):
    from infogrep.engine import FILE_TYPES

    for name in ("Zebra", "Zebra/2024", "Zebra/2025", "Old zebra", "zebra notes"):
        (tmp_path / name).mkdir(parents=True, exist_ok=True)
        (tmp_path / name / "zebra.txt").write_text("zebra stripes")
    cfg = Config.load(tmp_path)
    cfg.dense.enabled = False
    Indexer(cfg).reindex()
    engine = SearchEngine(cfg)
    folders = FILE_TYPES["folder"][1]

    for mode in ("sparse", "hybrid"):
        only = engine.search(mode, "zebra", k=10, exts=folders).results
        assert {r.path for r in only} == {"Zebra", "Zebra/2024", "Zebra/2025", "Old zebra",
                                          "zebra notes"}  # past the room for 3
        assert all(r.kind == "folder" for r in only)
    assert len(_folders(engine, "zebra")) == 3  # unfiltered, folders are still few
    assert _folders(engine, "zebra", exts=("txt",)) == []
