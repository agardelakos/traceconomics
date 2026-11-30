"""Unpacking archived files in memory with a size limit: refused, never cut short.

Every archive here is made in the test from a few bytes; no publisher's file is involved."""

import gzip
import io
import zipfile
from dataclasses import replace

import pytest

from traceconomics import unpack
from traceconomics.checks import FormatError

pytestmark = pytest.mark.unit


def _zip(name: str, data: bytes) -> zipfile.ZipFile:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(name, data)
    return zipfile.ZipFile(io.BytesIO(buf.getvalue()))


def test_a_zip_member_over_the_limit_is_refused_before_reading():
    """PY-UNPACK-001: a zip member over the limit is refused before it is read

    Given a zip file whose one member unpacks to 1,000 bytes of zeros
    When the member is read with a limit of 1,000 bytes, and with a limit of 999
    Then the first read returns the 1,000 bytes
    And the second raises a FormatError naming the member, its size and the limit
    """
    z = _zip("data.csv", b"0" * 1000)
    info = z.getinfo("data.csv")
    assert unpack.zip_member(z, info, limit=1000) == b"0" * 1000
    with pytest.raises(FormatError, match=r"data\.csv: unpacks to 1,000 bytes, over the limit of 999"):
        unpack.zip_member(z, info, limit=999)


def test_gunzip_unpacks_one_or_several_members_within_the_limit():
    """PY-UNPACK-002: gunzip unpacks a gzip file of one member, or of several one after another

    Given a gzip file of "abc", and one made of the members "abc" and "def" one after the other
    When each is unpacked with a limit of 6 bytes
    Then they give "abc" and "abcdef", as gzip.decompress does
    """
    one = gzip.compress(b"abc")
    two = gzip.compress(b"abc") + gzip.compress(b"def")
    assert unpack.gunzip(one, "one", limit=6) == b"abc" == gzip.decompress(one)
    assert unpack.gunzip(two, "two", limit=6) == b"abcdef" == gzip.decompress(two)


@pytest.mark.parametrize(
    "data, message",
    [
        (gzip.compress(b"0" * 1_000_000), "unpacks to more than the limit of 1,000 bytes"),
        (gzip.compress(b"0" * 600) + gzip.compress(b"0" * 600), "unpacks to more than the limit of 1,000 bytes"),
        (gzip.compress(b"0" * 500)[:-12], "ends early"),
        (b"not gzip at all", "not a valid gzip file"),
    ],
    ids=["one-big-member", "members-adding-up", "cut-short", "not-gzip"],
)
def test_gunzip_refuses_a_bomb_a_truncated_file_and_a_non_gzip_file(data, message):
    """PY-UNPACK-003: gunzip refuses what passes the limit, a file cut short, and a file that isn't gzip

    Given a limit of 1,000 bytes
    And a 1 MB run of zeros compressed to about 1 KB, two members of 600 bytes each, a file cut short, and bytes that aren't gzip
    When each is unpacked
    Then each raises a FormatError naming the file and why: over the limit, ending early, or not gzip
    And the bomb stops at the limit instead of unpacking in full
    """
    with pytest.raises(FormatError, match=rf"^sample: .*{message}"):
        unpack.gunzip(data, "sample", limit=1000)


def _seven_zip(files: dict[str, bytes]):
    py7zr = pytest.importorskip("py7zr")
    buf = io.BytesIO()
    with py7zr.SevenZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr(data, name)
    buf.seek(0)
    return py7zr.SevenZipFile(buf)


def test_sevenzip_members_are_read_whole_within_the_limit():
    """PY-UNPACK-004: 7z members are returned whole when they are within the limit

    Given a 7z archive holding a.csv (100 bytes) and b.csv (50 bytes)
    When both are read with a limit of 100 bytes
    Then each comes back whole, byte for byte
    """
    files = {"a.csv": b"a" * 100, "b.csv": b"b" * 50}
    with _seven_zip(files) as z:
        assert unpack.sevenzip_members(z, ["a.csv", "b.csv"], limit=100) == files


def test_a_sevenzip_member_over_the_limit_or_missing_is_refused():
    """PY-UNPACK-005: a 7z member stated over the limit, or not in the archive, is refused before extracting

    Given a 7z archive holding a.csv (100 bytes)
    When a.csv is read with a limit of 99 bytes
    And a name the archive doesn't hold is asked for
    Then the first raises a FormatError naming a.csv, its size and the limit
    And the second raises a FormatError naming the missing member
    """
    with (
        _seven_zip({"a.csv": b"a" * 100}) as z,
        pytest.raises(FormatError, match=r"a\.csv: unpacks to 100 bytes, over the limit of 99"),
    ):
        unpack.sevenzip_members(z, ["a.csv"], limit=99)
    with (
        _seven_zip({"a.csv": b"a" * 100}) as z,
        pytest.raises(FormatError, match=r"not in the archive: \['nope\.csv'\]"),
    ):
        unpack.sevenzip_members(z, ["nope.csv"])


class _Understated:
    """An open 7z archive whose listing states every member 10 bytes smaller than it really is."""

    def __init__(self, z):
        self._z = z

    def list(self):
        return [replace(i, uncompressed=i.uncompressed - 10) for i in self._z.list()]

    def extract(self, **kwargs):
        return self._z.extract(**kwargs)


def test_a_sevenzip_member_larger_than_stated_is_refused_not_cut_short():
    """PY-UNPACK-006: a 7z member that unpacks to more than its header states is refused, not cut to fit

    Given a 7z archive holding a.csv (100 bytes) whose listing states 90 bytes
    And a limit of 95 bytes, above the stated size but below the real one
    When a.csv is read
    Then it raises a FormatError giving the bytes received and the size stated
    And no shortened copy of the member is returned
    """
    with (
        _seven_zip({"a.csv": b"a" * 100}) as z,
        pytest.raises(FormatError, match=r"a\.csv: unpacked to 100 bytes, but the archive states 90"),
    ):
        unpack.sevenzip_members(_Understated(z), ["a.csv"], limit=95)
