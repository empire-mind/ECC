from pages import page_count


def test_part_page_counts():
    assert page_count(11, 5) == 3
