from sales import total_sales


def write(tmp_path, text):
    path = tmp_path / "x.csv"
    path.write_text(text)
    return path


def test_column_order_can_change(tmp_path):
    path = write(tmp_path, 'amount,date,customer\n"2,000.25",2026-01-01,"A, B"\n')
    assert total_sales(path) == 2000.25


def test_blank_and_header_only(tmp_path):
    assert total_sales(write(tmp_path, "date,customer,amount\n2026-01-01,x,\n")) == 0
    assert total_sales(write(tmp_path, "date,customer,amount\n")) == 0
