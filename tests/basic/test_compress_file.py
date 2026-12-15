import gzip
import lzma

import pytest

from qcp_global_utils.environment import file_handling


@pytest.mark.parametrize("codec,unpack", [("xz", lzma.decompress), ("gz", gzip.decompress)])
def test_compress_and_replace(codec, unpack, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "history with spaces"
    source.write_bytes(b"first" * 20000)
    compress = file_handling.compress_file
    archive = tmp_path / f"{source.name}.{codec}"
    assert compress(str(source), codec, 1) == str(archive)
    assert not source.exists()
    assert unpack(archive.read_bytes()) == b"first" * 20000
    source.write_bytes(b"next")
    with pytest.raises(FileExistsError):
        compress(str(source), codec)
    assert unpack(archive.read_bytes()) == b"first" * 20000
    compress(str(source), codec, keep_source=True, overwrite=True)
    assert unpack(archive.read_bytes()) == source.read_bytes() == b"next"
    assert set(tmp_path.iterdir()) == {archive, source}


def test_failed_overwrite_keeps_old_archive(tmp_path, monkeypatch):
    source = tmp_path / "history"
    archive = tmp_path / "history.xz"
    source.write_bytes(b"new")
    archive.write_bytes(b"old")

    def fail_copy(source, output):
        output.write(b"partial")
        raise OSError("write failed")

    monkeypatch.setattr(file_handling.shutil, "copyfileobj", fail_copy)
    with pytest.raises(OSError, match="write failed"):
        file_handling.compress_file(str(source), overwrite=True)
    assert archive.read_bytes() == b"old"
    assert source.read_bytes() == b"new"
    assert set(tmp_path.iterdir()) == {archive, source}
