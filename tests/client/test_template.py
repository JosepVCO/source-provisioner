import pytest

from provisioner.errors import ProvisioningError
from provisioner.template import TemplateError, check, check_all, render, render_all

VALUES = {
    "account_id": "acct1042",
    "account_name": "Acme Co",
    "authorization_id": "auth-abc",
    "connector": "http_api",
    "dataset": "orders",
}


def test_substitutes_variables():
    assert render("{connector}/{dataset}/{account_id}", VALUES) == "http_api/orders/acct1042"
    assert render("no placeholders", VALUES) == "no placeholders"


def test_escaped_braces_are_literal():
    assert render("{{account_id}} is {account_id}", VALUES) == "{account_id} is acct1042"


def test_unknown_variable_names_it_and_lists_the_allowed_ones():
    with pytest.raises(TemplateError, match=r"unknown variable 'acount_id'.*allowed: account_id"):
        check("https://x.test/{acount_id}")


@pytest.mark.parametrize(
    "text",
    [
        "{account_id.__class__}",  # attribute access
        "{account_id[0]}",  # indexing
        "{account_id!r}",  # conversion
        "{account_id:>20}",  # format spec
        "{0}",  # positional
        "{}",  # auto-numbered
        "{__import__}",  # not a variable
        "{account_id",  # malformed
    ],
)
def test_nothing_but_plain_variables_is_accepted(text):
    with pytest.raises(TemplateError):
        check(text)
    with pytest.raises(TemplateError):
        render(text, VALUES)


def test_attribute_access_is_explained():
    with pytest.raises(TemplateError, match="attribute access and indexing are not allowed"):
        check("{account_id.upper}")


def test_nested_structures_and_non_strings():
    value = {
        "url": "https://x.test/{account_id}",
        "list": ["{dataset}", 5, True, None],
        "n": {"port": 5432, "who": "{account_name}"},
    }
    assert render_all(value, VALUES) == {
        "url": "https://x.test/acct1042",
        "list": ["orders", 5, True, None],
        "n": {"port": 5432, "who": "Acme Co"},
    }
    assert value["url"] == "https://x.test/{account_id}"  # input untouched


def test_check_all_finds_errors_deep_inside():
    with pytest.raises(TemplateError, match="nope"):
        check_all({"a": [{"b": "{nope}"}]})


def test_values_are_not_themselves_interpreted():
    tricky = {**VALUES, "account_name": "{account_id}"}
    assert render("{account_name}", tricky) == "{account_id}"


def test_is_a_provisioning_error():
    assert issubclass(TemplateError, ProvisioningError)
