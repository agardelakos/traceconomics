"""Unpacking archived files in memory, with a size limit: a damaged or hostile file is refused, never cut short.

The pipeline reads compressed files it didn't make (publishers' zip, 7z and gzip files), always in
memory. A small file can unpack to gigabytes (a "decompression bomb"), and an archive's header can
lie about a member's size. So every unpack here checks the size it is told before it starts, stops
as soon as the output passes the limit, and checks the size it got against the size it was told.
Anything else raises `FormatError`, like any other file that isn't what a parser expects.

Standard library only: the microdata readers (`local/`) and the price pipeline both use it.
"""

from __future__ import annotations

import zipfile
import zlib

from traceconomics.checks import FormatError

# The most any one file may unpack to in memory. Basis (2026-11-29): the largest member of any
# archived public use file is 104.6 MB (a labour force survey, 2022), and the in-memory 7z
# reader already held 500 MB per file; the gzip files read whole are a few MB.
MAX_IN_MEMORY = 500_000_000


def zip_member(z: zipfile.ZipFile, info: zipfile.ZipInfo, limit: int = MAX_IN_MEMORY) -> bytes:
    """A zip member's bytes, refused before reading if its stated size is over `limit`.

    zipfile itself stops at the stated size and checks the CRC, so the stated size bounds what is read.
    """
    if info.file_size > limit:
        raise FormatError(f"{info.filename}: unpacks to {info.file_size:,} bytes, over the limit of {limit:,}")
    return z.read(info)


def gunzip(data: bytes, what: str, limit: int = MAX_IN_MEMORY) -> bytes:
    """The bytes a gzip file unpacks to, stopping with `FormatError` once they pass `limit`.

    Handles files made of several gzip members one after another, as `gzip.decompress` does.
    """
    out = bytearray()
    rest = data
    while rest:
        d = zlib.decompressobj(wbits=31)  # 31: a gzip header and trailer, not raw zlib
        try:
            out += d.decompress(rest, limit + 1 - len(out))
        except zlib.error as exc:
            raise FormatError(f"{what}: not a valid gzip file ({exc})") from exc
        if len(out) > limit or d.unconsumed_tail:
            raise FormatError(f"{what}: unpacks to more than the limit of {limit:,} bytes")
        if not d.eof:
            raise FormatError(f"{what}: the gzip file ends early")
        rest = d.unused_data.lstrip(b"\0")  # some writers pad between members
    return bytes(out)


def sevenzip_members(z, targets: list[str], limit: int = MAX_IN_MEMORY) -> dict[str, bytes]:
    """{name: bytes} for `targets` in an open `py7zr.SevenZipFile`, each checked against `limit`.

    py7zr's in-memory writer silently drops what goes past its limit, and the CRC is checked before
    that, so a member over the limit would come back cut short with no error. Hence the two checks
    here: the stated size before extracting, and the bytes received against the stated size after.
    """
    import py7zr.io  # needs the `local` extra; imported here so the module stays standard library

    stated = {i.filename: i.uncompressed for i in z.list() if i.filename in targets}
    missing = sorted(set(targets) - set(stated))
    if missing:
        raise FormatError(f"not in the archive: {missing}")
    for name, size in stated.items():
        if size > limit:
            raise FormatError(f"{name}: unpacks to {size:,} bytes, over the limit of {limit:,}")
    # One byte over the limit, so a member that unpacks to more than it states is seen, not cut to fit.
    factory = py7zr.io.BytesIOFactory(limit=limit + 1)
    z.extract(targets=targets, factory=factory)
    out = {}
    for name in targets:
        buf = factory.products[name]
        buf.seek(0)
        data = buf.read()
        if len(data) != stated[name]:
            raise FormatError(f"{name}: unpacked to {len(data):,} bytes, but the archive states {stated[name]:,}")
        out[name] = data
    return out
