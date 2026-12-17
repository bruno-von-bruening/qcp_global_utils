import pytest
from pydantic import TypeAdapter

from qcp_global_utils.pydantic.pydantic import pdtc_dump_file


@pytest.mark.parametrize("filename", ["data.YML", "data.yaml.XZ", "data.JSN.gz", "data.json"])
def test_dump_file_accepts_supported_filename(tmp_path, filename):
    path = tmp_path / filename
    path.touch()
    assert TypeAdapter(pdtc_dump_file).validate_python(str(path)) == str(path)


def test_dump_file_checks_path_and_extension(tmp_path):
    validator = TypeAdapter(pdtc_dump_file)
    with pytest.raises(ValueError, match="Not a valid file"):
        validator.validate_python(str(tmp_path / "missing.json"))

    path = tmp_path / "data.txt.gz"
    path.touch()
    with pytest.raises(ValueError, match="Expected a JSON or YAML filename"):
        validator.validate_python(str(path))
