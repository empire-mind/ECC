from slug import slugify


def test_no_double_dash():
    assert slugify("Hello,  World!") == "hello-world"
