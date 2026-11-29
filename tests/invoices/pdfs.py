"""Builds small PDFs by hand, so a test controls every font and operator in them."""

from collections.abc import Sequence

HELVETICA = "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"


def build(
    pages: Sequence[tuple[str, bytes] | tuple[str, bytes, str]], objects: Sequence[bytes] = ()
) -> bytes:
    """pages holds (resources, content) pairs, or (resources, content, more page entries).
    Extra objects are numbered from 3 + 2 * pages, in order, so resources can refer to them."""
    count = len(pages)
    first_extra = 3 + 2 * count
    body: list[bytes] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids ["
        + b" ".join(f"{3 + 2 * i} 0 R".encode() for i in range(count))
        + f"] /Count {count} >>".encode(),
    ]
    for index, (resources, content, *more) in enumerate(pages):
        number = 3 + 2 * index
        entries = more[0] if more else ""
        body.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources {resources} "
            f"/Contents {number + 1} 0 R {entries} >>".encode()
        )
        body.append(stream(content))
    body.extend(objects)
    assert len(body) == first_extra - 1 + len(objects)
    out = bytearray(b"%PDF-1.7\n")
    offsets = []
    for number, item in enumerate(body, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + item + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(body) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets)
    out += f"trailer\n<< /Size {len(body) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def stream(data: bytes, entries: str = "") -> bytes:
    return f"<< {entries} /Length {len(data)} >>\nstream\n".encode() + data + b"\nendstream"


def page(
    content: bytes,
    fonts: str = f"/F1 {HELVETICA}",
    xobjects: str = "",
    patterns: str = "",
    entries: str = "",
) -> tuple[str, bytes, str]:
    resources = f"<< /Font << {fonts} >> /XObject << {xobjects} >> /Pattern << {patterns} >> >>"
    return resources, content, entries
