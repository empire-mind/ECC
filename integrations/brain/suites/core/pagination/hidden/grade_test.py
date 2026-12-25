from pages import page, page_count


def test_counts():
    assert [page_count(n, 5) for n in (0, 1, 5, 6, 10)] == [0, 1, 1, 2, 2]


def test_pages_count_from_one():
    items = list(range(11))
    assert page(items, 1, 5) == [0, 1, 2, 3, 4]
    assert page(items, 3, 5) == [10]


def test_outside_is_empty():
    assert page([1, 2, 3], 9, 2) == [] and page([1, 2, 3], 0, 2) == []
