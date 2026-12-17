import gzip
import lzma

import pytest

from qcp_global_utils.environment import file_handling


@pytest.mark.parametrize("extension", ["JSON", "JSN", "yaml", "YML"])
@pytest.mark.parametrize("suffix,compress", [("", bytes), (".XZ", lzma.compress), (".gz", gzip.compress)])
def test_load_json_or_yaml(tmp_path, extension, suffix, compress):
    path = tmp_path / f"sample.data.{extension}{suffix}"
    is_json = extension in ("JSON", "JSN")
    data = b'{"items": [1, 2]}' if is_json else b"items: [1, 2]"
    path.write_bytes(compress(data))

    assert file_handling.is_json_or_yaml(path)
    assert file_handling.is_json_file(path) == is_json
    assert file_handling.is_yaml_file(path) != is_json
    assert file_handling.load_json_or_yaml(str(path)) == {"items": [1, 2]}
    assert list(tmp_path.iterdir()) == [path]


def test_invalid_inputs(tmp_path):
    unknown = tmp_path / "wrong.json.gz.xz"
    assert not file_handling.is_json_or_yaml(unknown)
    with pytest.raises(Exception, match="Unknown file extension"):
        file_handling.load_json_or_yaml(unknown)

    corrupt = tmp_path / "broken.json.xz"
    corrupt.write_bytes(b"invalid")
    with pytest.raises(Exception, match="broken.json.xz"):
        file_handling.load_json_or_yaml(corrupt)
