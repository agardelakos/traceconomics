"""The parsers' format checks: `require` and `require_not_none` stop on a surprise with a clear message."""

import pytest

from traceconomics.checks import FormatError, require, require_not_none

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("value", [0, 0.0, "", "text", [], [1], False])
def test_require_not_none_returns_any_value_that_is_not_none(value):
    """PY-REQ-001: require_not_none hands back every value that isn't None, falsy ones too

    Given a value that is not None, including zero, an empty string, an empty list and False
    When require_not_none is called with it
    Then it returns the very same object
    """
    assert require_not_none(value, "missing") is value


def test_require_not_none_raises_the_format_error_with_the_message():
    """PY-REQ-002: require_not_none raises FormatError with the message given, on None

    Given None and a message
    When require_not_none is called with them
    Then it raises FormatError whose text is exactly the message
    """
    with pytest.raises(FormatError) as raised:
        require_not_none(None, "no base year in the title")
    assert str(raised.value) == "no base year in the title"


def test_require_not_none_fails_exactly_as_the_require_it_replaces():
    """PY-REQ-003: require_not_none fails where require(value is not None) fails, the same way

    Given None and a message
    When require(value is not None, message) and require_not_none(value, message) are each called
    Then both raise FormatError of the same type with the same arguments
    """
    errors = []
    for check in (lambda: require(None is not None, "gone"), lambda: require_not_none(None, "gone")):
        with pytest.raises(FormatError) as raised:
            check()
        errors.append(raised.value)
    assert type(errors[0]) is type(errors[1]) and errors[0].args == errors[1].args == ("gone",)
