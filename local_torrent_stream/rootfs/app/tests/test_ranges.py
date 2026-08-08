import pytest
from tstreamer.ranges import RangeNotSatisfiable, parse_range


def test_explicit_range():
    result = parse_range("bytes=10-19", 100)
    assert (result.start, result.end, result.length) == (10, 19, 10)
    assert result.content_range == "bytes 10-19/100"


def test_open_and_suffix_ranges():
    assert parse_range("bytes=95-", 100).end == 99
    suffix = parse_range("bytes=-10", 100)
    assert (suffix.start, suffix.end) == (90, 99)


@pytest.mark.parametrize("value", ["items=0-1", "bytes=100-101", "bytes=9-2", "bytes=0-1,4-5"])
def test_invalid_ranges(value):
    with pytest.raises(RangeNotSatisfiable):
        parse_range(value, 100)
