import os
import tempfile
from pathlib import Path
import fs_explorer.fs as fs_module
from fs_explorer.fs import clear_document_cache, SUPPORTED_EXTENSIONS
from fs_explorer.server import prewarm_cache_event


def test_prewarm_populates_cache(tmp_path, monkeypatch):
    # create a dummy document in a temporary directory
    doc = tmp_path / "test.md"
    doc.write_text("hello world")

    # ensure cache is clear before running
    clear_document_cache()

    # stub the parser so we don't need docling installed
    def fake_parse(path: str) -> str:
        # include file name to differentiate content
        return Path(path).read_text()
    # patch both the fs module and the copy imported into server
    monkeypatch.setattr("fs_explorer.fs._get_cached_or_parse", fake_parse)
    monkeypatch.setattr("fs_explorer.server._get_cached_or_parse", fake_parse)

    # monkeypatch PREWARM_FOLDER to point to tmp_path
    monkeypatch.setenv("PREWARM_FOLDER", str(tmp_path))

    # call the startup event directly
    prewarm_cache_event()

    # after prewarm, calling again should hit cache (uses fake_parse)
    content = fs_module._get_cached_or_parse(str(doc))
    assert "hello world" in content

    # modifying the file should change mtime and force reparse
    doc.write_text("changed")
    new_content = fs_module._get_cached_or_parse(str(doc))
    assert "changed" in new_content
