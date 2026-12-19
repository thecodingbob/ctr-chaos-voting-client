import pytest

from scripts.release_version import version_from_tags


@pytest.mark.parametrize("part, expected", [
    (None, "1.10.9"),
    ("patch", "1.10.10"),
    ("minor", "1.11.0"),
    ("major", "2.0.0"),
])
def test_version_uses_highest_stable_numeric_tag(part, expected):
    tags = ["v1.10.9", "v1.9.20", "v2.0.0-rc1", "v03.0.0", "v4.0", "5.0.0"]
    assert version_from_tags(tags, part) == expected


def test_no_stable_tags():
    assert version_from_tags([]) == "0.0.0"
    assert version_from_tags(["v1.0.0-beta"], "minor") == "0.1.0"


@pytest.mark.parametrize("tag, part", [("v1.2.65535", "patch"), ("v65536.0.0", None)])
def test_windows_version_limit(tag, part):
    with pytest.raises(ValueError, match="16 bits"):
        version_from_tags([tag], part)
