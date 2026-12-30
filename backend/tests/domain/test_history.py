from where_to_eat.domain.history import error_name


def test_an_error_is_named_without_its_message():
    error = ValueError("what a user typed")
    assert error_name(error) == "ValueError"
    error.__cause__ = KeyError("soup")
    assert error_name(error) == "ValueError: KeyError"
