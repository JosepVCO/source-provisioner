import pytest

from provisioner import (
    ApiError,
    ConfigError,
    ProvisioningError,
    build_pipeline,
    discover_accounts,
    load_sources,
    parse_sources,
    resolve,
    sync,
)
from provisioner.generate import generate_sources, stagger_sources
from provisioner.schema import KEY_LABEL, SourceAccount

BLOCK = """
  - connector: http_api
    dataset: orders
    template:
      config: {url: "https://x.test/{account_id}", authorization_id: "{authorization_id}"}
      labels: {account_name: "{account_name}"}
    schedule: {start: "02:00", timezone: Europe/Prague}
"""
HEADER = "version: 1\ndiscovery: {parent_account: parent-demo}\ngenerate:\n"


def accounts(n):
    return [
        SourceAccount(
            account_id=f"acct{1001 + i}",
            display_name=f"Company {i}",
            authorization_id=f"auth-{i:03d}",
        )
        for i in range(n)
    ]


def counts(report):
    return {k: v for k, v in report.counts().items() if v}


# --- schema -----------------------------------------------------------------


def test_example_with_generation_loads_and_old_example_still_does():
    assert len(load_sources("sources/sources.generated.example.yaml").generate) == 2
    assert len(load_sources("sources/sources.example.yaml").sources) == 4


@pytest.mark.parametrize(
    "text, expected",
    [
        (HEADER + BLOCK.replace("{account_id}", "{acount_id}"), "unknown variable 'acount_id'"),
        (HEADER + BLOCK.replace("{account_name}", "{account_name.x}"), "attribute access"),
        (HEADER + BLOCK + "    name_pattern: '{nope}'\n", "name_pattern"),
        ("version: 1\ngenerate:\n" + BLOCK, "needs a 'discovery'"),
        (HEADER + BLOCK + BLOCK, "duplicate generate block"),
        (HEADER + BLOCK.replace("Europe/Prague", "Mars/Olympus"), "unknown time zone"),
        (HEADER + BLOCK.replace('"02:00"', '"25:00"'), "HH:MM"),
        (HEADER + BLOCK.replace("labels: {", f"labels: {{{KEY_LABEL}: x, "), "reserved"),
        (HEADER + BLOCK + "    surprise: 1\n", "surprise"),
        (
            HEADER + BLOCK.replace("timezone: Europe/Prague", "interval_minutes: 0"),
            "interval_minutes",
        ),
    ],
)
def test_invalid_generation_config_is_reported_before_any_api_call(text, expected):
    with pytest.raises(ConfigError, match=expected):
        parse_sources(text)


# --- generation: steps 2 and 3 ---------------------------------------------


def test_every_account_gets_a_named_tagged_source():
    blocks = parse_sources(HEADER + BLOCK).generate
    [first, second] = generate_sources(blocks, accounts(2))
    assert first.name == "http_api-orders-acct1001" and second.name == "http_api-orders-acct1002"
    assert first.type == "http_api"
    assert first.config == {"url": "https://x.test/acct1001", "authorization_id": "auth-000"}
    assert first.labels == {"account_name": "Company 0", KEY_LABEL: "http_api/orders/acct1001"}


def test_the_authorization_is_only_an_id():
    [src] = generate_sources(parse_sources(HEADER + BLOCK).generate, accounts(1))
    assert src.config["authorization_id"].startswith("auth-")
    assert not any(k in src.config for k in ("password", "secret", "token"))


# --- stagger as a transform: step 4 -----------------------------------------


def two_datasets(a_tz="Europe/Prague", b_tz="Asia/Kolkata"):
    return parse_sources(
        HEADER
        + BLOCK.replace("Europe/Prague", a_tz)
        + BLOCK.replace("orders", "invoices")
        .replace("02:00", "05:30")
        .replace("Europe/Prague", b_tz)
        + "    # second dataset\n"
    ).generate


def test_each_dataset_has_its_own_window_and_start():
    blocks = two_datasets()
    staggered = stagger_sources(blocks)(generate_sources(blocks, accounts(3)))
    by_name = {s.name: s.config["schedule"] for s in staggered}
    assert by_name["http_api-orders-acct1001"] == {
        "start_time": "02:00",
        "timezone": "Europe/Prague",
    }
    assert by_name["http_api-orders-acct1003"]["start_time"] == "02:02"
    assert by_name["http_api-invoices-acct1001"] == {
        "start_time": "05:30",
        "timezone": "Asia/Kolkata",
    }
    assert by_name["http_api-invoices-acct1003"]["start_time"] == "05:32"


def test_each_dataset_counts_its_own_ceiling():
    def block(dataset, ceiling):
        return (
            f"  - connector: http_api\n    dataset: {dataset}\n"
            "    template: {config: {url: 'https://x.test/{account_id}'}}\n"
            f"    schedule: {{start: '02:00', max_per_window: {ceiling}}}\n"
        )

    blocks = parse_sources(HEADER + block("orders", 3) + block("invoices", 5)).generate
    assert [b.schedule.max_per_window for b in blocks] == [3, 5]
    with pytest.raises(ProvisioningError, match=r"dataset 'orders'.*4 accounts.*at most 3"):
        stagger_sources(blocks)(generate_sources(blocks, accounts(4)))
    only_invoices = blocks[1:]  # the same four accounts fit under the other dataset's ceiling of 5
    assert len(stagger_sources(only_invoices)(generate_sources(only_invoices, accounts(4)))) == 4


@pytest.mark.parametrize(
    "zone", ["UTC", "Europe/Prague", "America/New_York", "Asia/Kolkata", "Pacific/Auckland"]
)
def test_time_zone_is_carried_not_converted(zone):
    blocks = parse_sources(HEADER + BLOCK.replace("Europe/Prague", zone)).generate
    [src] = stagger_sources(blocks)(generate_sources(blocks, accounts(1)))
    assert src.config["schedule"] == {"start_time": "02:00", "timezone": zone}


def test_default_time_zone_is_utc_and_defaults_apply():
    blocks = parse_sources(HEADER + BLOCK.replace(", timezone: Europe/Prague", "")).generate
    assert blocks[0].schedule.timezone == "UTC"
    assert blocks[0].schedule.interval_minutes == 1 and blocks[0].schedule.max_per_window == 100


def test_hand_written_and_unscheduled_sources_are_left_alone():
    text = (
        HEADER
        + BLOCK
        + "  - connector: csv\n    dataset: files\n    template: {config: {path: /x.csv}}\n"
    )
    text = text.replace(
        "generate:\n", "sources:\n  - {name: manual-one, type: csv}\ngenerate:\n", 1
    )
    file = parse_sources(text)
    out = stagger_sources(file.generate)(
        file.sources + generate_sources(file.generate, accounts(2))
    )
    schedules = {s.name: s.config.get("schedule") for s in out}
    assert schedules["manual-one"] is None
    assert schedules["csv-files-acct1001"] is None  # its block has no schedule
    assert schedules["http_api-orders-acct1002"]["start_time"] == "02:01"


def test_result_does_not_depend_on_discovery_order():
    blocks = parse_sources(HEADER + BLOCK).generate
    a = stagger_sources(blocks)(generate_sources(blocks, accounts(5)))
    b = stagger_sources(blocks)(generate_sources(blocks, list(reversed(accounts(5)))))
    assert {s.name: s.config for s in a} == {s.name: s.config for s in b}


def test_resolve_catches_duplicate_names_before_anything_is_applied():
    file = parse_sources(HEADER + BLOCK + "    name_pattern: '{dataset}'\n")
    with pytest.raises(ValueError, match="duplicate source name"):
        resolve([], discoverers=[lambda: generate_sources(file.generate, accounts(2))])


# --- end to end against the real API ---------------------------------------


def test_full_pipeline_creates_then_changes_nothing(make_platform):
    client, http = make_platform(discovery_accounts=8)
    file = load_sources("sources/sources.generated.example.yaml")
    discoverers, transforms = build_pipeline(client, file)
    kwargs = dict(discoverers=discoverers, transforms=transforms)

    preview = sync(client, file, dry_run=True, **kwargs)
    assert counts(preview) == {"created": 16} and client.list_sources() == []
    assert any("starts 02:00 Europe/Prague" in r.detail for r in preview.results)

    assert counts(sync(client, file, **kwargs)) == {"created": 16}
    assert counts(sync(client, file, **kwargs)) == {"unchanged": 16}
    stored = {s.name: s for s in client.list_sources()}
    assert stored["http_api-orders-acct1008"].config["schedule"]["start_time"] == "02:07"
    assert stored["http_api-invoices-acct1008"].config["schedule"]["start_time"] == "04:44"


def test_seventy_accounts_make_seventy_sources(make_platform):
    client, _ = make_platform(discovery_accounts=70)
    file = parse_sources(HEADER + BLOCK)
    d, t = build_pipeline(client, file)
    assert counts(sync(client, file, discoverers=d, transforms=t)) == {"created": 70}
    times = sorted(s.config["schedule"]["start_time"] for s in client.list_sources())
    assert times[0] == "02:00" and times[-1] == "03:09"


def test_exactly_one_hundred_fits_and_one_hundred_and_one_writes_nothing(make_platform):
    client, _ = make_platform(discovery_accounts=100)
    file = parse_sources(HEADER + BLOCK)
    d, t = build_pipeline(client, file)
    assert counts(sync(client, file, discoverers=d, transforms=t)) == {"created": 100}

    over, _ = make_platform(discovery_accounts=101)
    d, t = build_pipeline(over, file)
    with pytest.raises(ProvisioningError, match="101 accounts.*separate run"):
        sync(over, file, discoverers=d, transforms=t)
    assert over.list_sources() == []


def test_discovery_walks_every_page(make_platform):
    client, _ = make_platform(discovery_accounts=450)
    found = discover_accounts(client, "parent-demo")
    assert len(found) == 450 and len({a.account_id for a in found}) == 450


def test_unknown_parent_account_fails_clearly(make_platform):
    client, _ = make_platform()
    file = parse_sources(HEADER.replace("parent-demo", "parent-nope") + BLOCK)
    d, t = build_pipeline(client, file)
    with pytest.raises(ApiError, match="404.*parent-nope"):
        sync(client, file, discoverers=d, transforms=t)


def test_a_file_without_generate_needs_no_pipeline(make_platform):
    client, _ = make_platform()
    assert build_pipeline(client, parse_sources("version: 1\nsources: []")) == ([], [])


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_converges_under_rate_limits_and_failures(make_platform, seed):
    client, _ = make_platform(
        max_attempts=15,
        discovery_accounts=12,
        rate_limit_per_minute=600,
        rate_limit_burst=5,
        chaos_rate=0.3,
        chaos_seed=seed,
        fake_clock=True,
    )
    file = load_sources("sources/sources.generated.example.yaml")
    d, t = build_pipeline(client, file)
    first = sync(client, file, discoverers=d, transforms=t)
    assert first.ok, first.to_dataframe()
    assert len(client.list_sources()) == 24  # no duplicates despite retried writes
    second = sync(client, file, discoverers=d, transforms=t)
    assert second.ok and counts(second) == {"unchanged": 24}
