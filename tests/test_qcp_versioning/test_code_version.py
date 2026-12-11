import pytest
from packaging.version import Version
from pydantic import ValidationError

from qcp_global_utils.code_version import Code_Version


@pytest.mark.parametrize(
    ("reported", "public", "local"),
    [
        ("0.2.1", "0.2.1", None),
        ("123", "123", None),
        ("0.2.1.dev18+gd538672fe", "0.2.1.dev18", "gd538672fe"),
        ("0.2.1.dev18+gd538672fe.d20261203", "0.2.1.dev18", "gd538672fe.d20261203"),
        ("0.2.1+d20261203", "0.2.1", "d20261203"),
        (" v0.2.1+Site-Build ", "0.2.1", "site.build"),
        ("1!2.0rc1.post2+site.build", "1!2.0rc1.post2", "site.build"),
        ("gD538672FE", None, None),
        ("sha256-" + "aB" * 32, None, None),
        ("custom build ID", None, None),
    ],
)
def test_code_version_preserves_reported_identifier(reported, public, local):
    source = {"code": "run_psi4", "reported_version": reported}
    result = Code_Version(**source)

    assert result.model_dump() == source
    assert Code_Version.model_validate_json(result.model_dump_json()) == result
    assert result.version == public
    assert result.local_label == local

    if public is None:
        assert result.package_version is None
    else:
        parsed = result.package_version
        assert isinstance(parsed, Version)
        assert parsed.public == public
        assert parsed.local == local


@pytest.mark.parametrize("reported", ["", " \t\n"])
def test_code_version_rejects_blank_identifier(reported):
    with pytest.raises(ValidationError, match="reported_version"):
        Code_Version(code="run_psi4", reported_version=reported)
