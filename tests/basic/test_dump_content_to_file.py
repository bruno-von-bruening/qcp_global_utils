import gzip
import json
import lzma

import pytest
import yaml

from qcp_global_utils.environment.file_handling import dump_content_to_file


@pytest.mark.parametrize("extension", ["json", "jsn", "YAML", "yml"])
@pytest.mark.parametrize("suffix,unpack", [("", bytes), (".GZ", gzip.decompress), (".xz", lzma.decompress)])
def test_dump_replaces_file(tmp_path, extension, suffix, unpack):
    path = tmp_path / f"result.{extension}{suffix}"
    path.write_bytes(b"previous")
    content = {"label": "café", "items": [1, 2]}
    assert dump_content_to_file(content, str(path)) == str(path)
    expected = json.dumps(content) if extension in ("json", "jsn") else yaml.safe_dump(content)
    assert unpack(path.read_bytes()).decode() == expected
    assert list(tmp_path.iterdir()) == [path]


@pytest.mark.parametrize("suffix,unpack", [("", bytes), (".gz", gzip.decompress), (".xz", lzma.decompress)])
def test_compact_json_rejects_nonfinite_without_overwrite(tmp_path, suffix, unpack):
    path = tmp_path / f"mesh.json{suffix}"
    dump_content_to_file({"values": [2, 3]}, str(path), compact_json=True)
    previous = path.read_bytes()
    assert unpack(previous) == b'{"values":[2,3]}'
    with pytest.raises(ValueError):
        dump_content_to_file({"values": [2, float("inf")]}, str(path), compact_json=True)
    assert path.read_bytes() == previous
    assert list(tmp_path.iterdir()) == [path]
