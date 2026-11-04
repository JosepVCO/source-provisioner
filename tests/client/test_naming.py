import pytest

from provisioner.naming import MAX_LENGTH, NamingError, build_name, normalize

VALUES = {
    "account_id": "acct1042",
    "connector": "http_api",
    "dataset": "orders",
    "account_name": "X",
}


def test_default_pattern_is_connector_dataset_account():
    assert build_name("{connector}-{dataset}-{account_id}", VALUES) == "http_api-orders-acct1042"


def test_custom_pattern():
    assert build_name("{dataset}_{account_id}", VALUES) == "orders_acct1042"


def test_normalises_case_and_invalid_characters():
    assert normalize("HTTP API / Orders #1") == "http-api-orders-1"
    assert build_name("{account_id}", {**VALUES, "account_id": "ACCT 1042!"}) == "acct-1042"
    assert normalize("--_x_--") == "x"


def test_exactly_at_the_limit_is_fine_and_one_over_fails_without_truncating():
    ok = build_name("{account_id}", {**VALUES, "account_id": "a" * MAX_LENGTH})
    assert len(ok) == MAX_LENGTH
    with pytest.raises(NamingError, match=r"64 characters.*limit is 63"):
        build_name("{account_id}", {**VALUES, "account_id": "a" * (MAX_LENGTH + 1)})


@pytest.mark.parametrize("pattern", ["---", "{account_name}"])
def test_invalid_results_are_rejected(pattern):
    with pytest.raises(NamingError, match="not a valid name"):
        build_name(pattern, {**VALUES, "account_name": "!"})


def test_too_short_is_rejected():
    with pytest.raises(NamingError):
        build_name("{account_id}", {**VALUES, "account_id": "x"})


def test_unknown_variable_in_pattern():
    with pytest.raises(ValueError, match="unknown variable"):
        build_name("{connector}-{region}", VALUES)
