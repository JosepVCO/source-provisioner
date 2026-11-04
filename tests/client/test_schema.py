import pytest

from provisioner import ConfigError, load_sources, parse_sources


def test_example_file_is_valid():
    assert len(load_sources("sources/sources.example.yaml").sources) == 4


def test_defaults_applied():
    s = parse_sources("version: 1\nsources:\n  - {name: abc, type: csv}").sources[0]
    assert s.enabled is True and s.config == {} and s.labels == {}


@pytest.mark.parametrize(
    "text, expected",
    [
        ("version: 2\nsources: []", "version"),
        ("version: 1\nsources:\n  - {name: abc, type: mongodb}", "sources.0.type"),
        ("version: 1\nsources:\n  - {name: Bad Name, type: csv}", "sources.0.name"),
        ("version: 1\nsources:\n  - {name: abc, type: csv, typo: 1}", "sources.0.typo"),
        (
            "version: 1\nsources:\n  - {name: abc, type: csv}\n  - {name: abc, type: csv}",
            "duplicate",
        ),
        ("version: 1\nsources:\n  - {name: abc, type: csv, labels: {a: [1]}}", "labels"),
        ("- just\n- a list", "mapping"),
        ("version: [unclosed", "YAML syntax"),
    ],
)
def test_invalid_files_report_where(text, expected):
    with pytest.raises(ConfigError) as exc:
        parse_sources(text)
    assert expected in str(exc.value)


def test_missing_file():
    with pytest.raises(ConfigError, match="cannot read"):
        load_sources("nope.yaml")
