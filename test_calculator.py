from calculator import add, multiply


def test_add_positive_numbers():
    assert add(2, 3) == 5


def test_add_opposite_numbers():
    assert add(-1, 1) == 0


def test_multiply_positive_numbers():
    assert multiply(3, 4) == 12


def test_multiply_by_zero():
    assert multiply(2, 0) == 0
