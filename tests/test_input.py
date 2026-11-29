"""Raw input: copied wrappers are cleaned, broken addresses are refused with suggestions, never searched as handles."""
import pytest

from panoptes.detect import InputError, parse_all, parse_target


@pytest.mark.parametrize("raw", ["jane@janedoe.com", " Jane@JaneDoe.com ", "mailto:jane@janedoe.com", "<jane@janedoe.com>",
                                 "jane @ janedoe.com", "jane [at] janedoe [dot] com", "jane(at)janedoe.com"])
def test_copied_addresses_are_cleaned(raw):
    e = parse_target(raw)
    assert e.kind == "email" and e.value.lower() == "jane@janedoe.com"


def test_broken_addresses_are_refused_with_suggestions():
    with pytest.raises(InputError) as two:
        parse_target("jane@janedoe@gmail.com")
    assert "jane@gmail.com" in two.value.suggestions and "jane@janedoe.com" in two.value.suggestions
    with pytest.raises(InputError) as no_tld:
        parse_target("jane@janedoe")
    assert "jane@janedoe.com" in no_tld.value.suggestions
    with pytest.raises(InputError):
        parse_all("jane@janedoe@gmail.com")
    assert parse_target("@janedoe").kind == "username"         # a handle is still a handle


def test_all_readings_of_a_personal_domain_address():
    kinds = {(e.kind, e.value) for e in parse_all("jane@janedoe.com")}
    assert ("username", "janedoe") in kinds and ("username", "jane") not in kinds
    assert ("domain", "janedoe.com") in kinds
    assert ("domain", "gmail.com") not in {(e.kind, e.value) for e in parse_all("jane.doe@gmail.com")}
