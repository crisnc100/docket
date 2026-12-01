"""Builds hostile PDFs that are small on disk but costly to parse.

They exist to measure the PDF reader and, later, to prove the contained parser stops them.
Parse them only inside a memory- and CPU-limited container: on a laptop several of them use
gigabytes of memory or minutes of CPU.

    uv run python -m tests.hostile_pdfs <out-dir>
"""

import sys
import zlib
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path

HELVETICA = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
GIB = 1024**3
MIB = 1024**2


def assemble(objects: Sequence[bytes]) -> bytes:
    """Numbers objects from 1 in order and writes a valid xref. Object 1 must be the catalog."""
    out = bytearray(b"%PDF-1.7\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets)
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    ).encode()
    return bytes(out)


def stream(data: bytes, filters: Sequence[str] = ()) -> bytes:
    names = " ".join(f"/{name}" for name in filters)
    filter_entry = f" /Filter [{names}]" if filters else ""
    return f"<< /Length {len(data)}{filter_entry} >>\nstream\n".encode() + data + b"\nendstream"


def deflate_repeated(chunk: bytes, total: int) -> bytes:
    """Deflates chunk repeated up to total bytes without holding the expanded bytes."""
    compressor = zlib.compressobj(9)
    parts = []
    block = chunk * max(1, MIB // len(chunk))
    written = 0
    while written < total:
        piece = block[: total - written]
        parts.append(compressor.compress(piece))
        written += len(piece)
    parts.append(compressor.flush())
    return b"".join(parts)


def page(parent: int, contents: str) -> bytes:
    return (
        f"<< /Type /Page /Parent {parent} 0 R /MediaBox [0 0 612 792] "
        f"/Resources << /Font << /F1 3 0 R >> >> /Contents {contents} >>"
    ).encode()


def one_page(content_objects: Iterable[bytes], contents: str) -> bytes:
    """Catalog 1, pages 2, font 3, page 4, then the given objects from 5."""
    return assemble(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [4 0 R] /Count 1 >>",
            HELVETICA,
            page(2, contents),
            *content_objects,
        ]
    )


def flate_bomb(size: int = 2 * GIB) -> bytes:
    """One content stream of spaces that inflates to size bytes. Spaces keep it a valid
    content stream, so all the cost is decompression and scanning."""
    return one_page([stream(deflate_repeated(b" ", size), ["FlateDecode"])], "5 0 R")


def flate_bomb_chained(size: int = 2 * GIB) -> bytes:
    """The same bomb deflated twice, so the file is a few kilobytes."""
    inner = deflate_repeated(b" ", size)
    outer = zlib.compress(inner, 9)
    return one_page([stream(outer, ["FlateDecode", "FlateDecode"])], "5 0 R")


def flate_bomb_split(piece: int = 70 * MIB, repeats: int = 30) -> bytes:
    """One stream just under a per-stream output cap, listed many times in /Contents.
    pypdf caps each stream at 75 MB by default; this asks it to inflate the same one again."""
    refs = " ".join(["5 0 R"] * repeats)
    return one_page([stream(deflate_repeated(b" ", piece), ["FlateDecode"])], f"[{refs}]")


def show_text(count: int) -> bytes:
    """A content stream that shows one character count times, deflated."""
    content = b"BT /F1 12 Tf 72 720 Td " + b"(a) Tj " * count + b"ET"
    return stream(zlib.compress(content, 9), ["FlateDecode"])


def text_operators(count: int) -> bytes:
    """One page whose content shows one character count times. pypdf stops a single content
    stream after 2,000,000 tokens, and each show costs two."""
    return one_page([show_text(count)], "5 0 R")


def text_operators_pages(count: int, pages: int = 20) -> bytes:
    """pages pages, all drawing the same stream. The token budget is per stream, so each
    page gets a fresh one."""
    first_page = 5
    kids = " ".join(f"{first_page + i} 0 R" for i in range(pages))
    return assemble(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            f"<< /Type /Pages /Kids [{kids}] /Count {pages} >>".encode(),
            HELVETICA,
            show_text(count),
            *[page(2, "4 0 R") for _ in range(pages)],
        ]
    )


def text_operators_contents_array(count: int, repeats: int = 20) -> bytes:
    """One page whose /Contents lists the same stream repeats times."""
    refs = " ".join(["5 0 R"] * repeats)
    return one_page([show_text(count)], f"[{refs}]")


def form_fanout(invocations: int = 4000, shows: int = 1000) -> bytes:
    """One page that draws a form XObject invocations times; the form shows shows characters.
    pypdf allows 5,000 form invocations per page."""
    form = (
        b"<< /Type /XObject /Subtype /Form /BBox [0 0 612 792] "
        b"/Resources << /Font << /F1 3 0 R >> >> /Length "
    )
    body = b"BT /F1 12 Tf 72 720 Td " + b"(a) Tj " * shows + b"ET"
    form += f"{len(body)} >>\nstream\n".encode() + body + b"\nendstream"
    content = b"/X1 Do " * invocations
    return assemble(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [4 0 R] /Count 1 >>",
            HELVETICA,
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 3 0 R >> /XObject << /X1 6 0 R >> >> "
            b"/Contents 5 0 R >>",
            stream(zlib.compress(content, 9), ["FlateDecode"]),
            form,
        ]
    )


def text_operators_with_moves(count: int) -> bytes:
    """Each character on its own line, so extraction also builds a newline per operator."""
    content = b"BT /F1 12 Tf 72 720 Td " + b"(a) Tj 0 -1 Td " * count + b"ET"
    return one_page([stream(zlib.compress(content, 9), ["FlateDecode"])], "5 0 R")


def looping_page_tree() -> bytes:
    """The page tree lists itself as its own kid."""
    return assemble(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [2 0 R] /Count 1 >>",
        ]
    )


def looping_page_tree_pair() -> bytes:
    """Two page-tree nodes that list each other, with a real page beside the loop."""
    return assemble(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R 5 0 R] /Count 2 >>",
            b"<< /Type /Pages /Parent 2 0 R /Kids [2 0 R] /Count 1 >>",
            HELVETICA,
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 6 0 R >>",
            stream(b"BT /F1 12 Tf 72 720 Td (loop) Tj ET"),
        ]
    )


def claimed_pages(claimed: int = 1_000_000) -> bytes:
    """/Count claims many pages but the tree holds one."""
    return assemble(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            f"<< /Type /Pages /Kids [4 0 R] /Count {claimed} >>".encode(),
            HELVETICA,
            page(2, "5 0 R"),
            stream(b"BT /F1 12 Tf 72 720 Td (one real page) Tj ET"),
        ]
    )


def many_pages(count: int = 5000) -> bytes:
    """count real pages sharing one small content stream."""
    first_page = 5
    kids = " ".join(f"{first_page + i} 0 R" for i in range(count))
    return assemble(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            f"<< /Type /Pages /Kids [{kids}] /Count {count} >>".encode(),
            HELVETICA,
            stream(b"BT /F1 12 Tf 72 720 Td (a page of text) Tj ET"),
            *[page(2, "4 0 R") for _ in range(count)],
        ]
    )


CASES: dict[str, Callable[[], bytes]] = {
    "flate-bomb-2gib": flate_bomb,
    "flate-bomb-chained-2gib": flate_bomb_chained,
    "flate-bomb-split-30x70mib": flate_bomb_split,
    "text-ops-1m": lambda: text_operators(1_000_000),
    "text-ops-990k": lambda: text_operators(990_000),
    "text-ops-990k-x20-pages": lambda: text_operators_pages(990_000),
    "text-ops-990k-x20-contents": lambda: text_operators_contents_array(990_000),
    "text-ops-moves-390k": lambda: text_operators_with_moves(390_000),
    "form-fanout-4000x1000": form_fanout,
    "page-tree-self-loop": looping_page_tree,
    "page-tree-pair-loop": looping_page_tree_pair,
    "claimed-pages-1m": claimed_pages,
    "real-pages-5000": many_pages,
}


def main(argv: Sequence[str]) -> None:
    if len(argv) != 1:
        raise SystemExit("usage: python -m tests.hostile_pdfs <out-dir>")
    out = Path(argv[0])
    out.mkdir(parents=True, exist_ok=True)
    for name, build in CASES.items():
        path = out / f"{name}.pdf"
        path.write_bytes(build())
        print(f"{path} {path.stat().st_size}")


if __name__ == "__main__":
    main(sys.argv[1:])
