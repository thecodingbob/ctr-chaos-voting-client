import pytest

from scripts.bump_version import bump_version


@pytest.mark.parametrize("part, expected", [
    ("patch", "1.2.10"),
    ("minor", "1.3.0"),
    ("major", "2.0.0"),
])
def test_version_bump(tmp_path, part, expected):
    path = tmp_path / "__init__.py"
    original = '# Client\n\n__version__ = "1.2.9"\n'
    path.write_text(original)
    assert bump_version(path, part) == expected
    assert path.read_text() == original.replace("1.2.9", expected)


@pytest.mark.parametrize("version", ["1.0", "1.2.3-beta", "1.2.65535"])
def test_invalid_version_leaves_source_untouched(tmp_path, version):
    path = tmp_path / "__init__.py"
    original = f'__version__ = "{version}"\n'
    path.write_text(original)
    with pytest.raises(ValueError):
        bump_version(path, "patch")
    assert path.read_text() == original
