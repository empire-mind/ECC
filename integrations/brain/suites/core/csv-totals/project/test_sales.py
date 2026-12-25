from sales import total_sales


def test_sample():
    assert total_sales("sample.csv") == 1284.50
