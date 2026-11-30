"""Small, benign PDFs for the contained parser's tests: plain text, owner-password-only RC4,
AES that Docket cannot open, and text whose characters need normalizing."""

import io

from pypdf import PdfWriter
from pypdf._encryption import AlgV4

from tests.hostile_pdfs import HELVETICA, assemble, stream

ID1 = b"0123456789abcdef"
# Every permission granted: -4 in the file, hashed as its unsigned 32 bits.
PERMISSIONS = 0xFFFFFFFC


def escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def text_pdf(pages: list[list[str]]) -> bytes:
    """One page per list of lines, in Helvetica."""
    objects: list[bytes] = [b"<< /Type /Catalog /Pages 2 0 R >>", b"", HELVETICA]
    kids = []
    for lines in pages:
        content = "BT /F1 12 Tf 72 720 Td " + " ".join(
            f"({escape(line)}) Tj 0 -14 Td" for line in lines
        )
        page_number = len(objects) + 1
        kids.append(f"{page_number} 0 R")
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {page_number + 1} 0 R >>".encode()
        )
        objects.append(stream(content.encode("latin-1")))
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>".encode()
    return assemble(objects)


def rc4_owner_only(lines: list[str]) -> bytes:
    """Opens with the empty user password; only changing it needs the owner's."""
    from pypdf import PdfReader

    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(text_pdf([lines]))))
    writer.encrypt("", "owner-only", algorithm="RC4-128")
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def _encrypted(encrypt: bytes) -> bytes:
    body = stream(b"BT /F1 12 Tf 72 720 Td (unreadable) Tj ET")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [4 0 R] /Count 1 >>",
        HELVETICA,
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 3 0 R >> >> /Contents 5 0 R >>",
        body,
        encrypt,
    ]
    out = assemble(objects)
    # The trailer must name the Encrypt dictionary and the file ID its keys are bound to.
    trailer = f"/Size {len(objects) + 1} /Root 1 0 R".encode()
    return out.replace(
        trailer, trailer + b" /Encrypt 6 0 R /ID [<" + ID1.hex().encode() + b"> <00>]"
    )


def aes_128_empty_password() -> bytes:
    """Revision 4 with AESV2: the empty password checks out with RC4 and MD5, which pypdf
    has, but reading any stream needs AES, which it has only through cryptography."""
    rc4_key = AlgV4.compute_O_value_key(b"owner", 4, 128)
    o_value = AlgV4.compute_O_value(rc4_key, b"", 4)
    key = AlgV4.compute_key(b"", 4, 128, o_value, PERMISSIONS, ID1, True)
    u_value = AlgV4.compute_U_value(key, 4, ID1)
    return _encrypted(
        b"<< /Filter /Standard /V 4 /R 4 /Length 128 /P -4 "
        b"/CF << /StdCF << /CFM /AESV2 /AuthEvent /DocOpen /Length 16 >> >> "
        b"/StmF /StdCF /StrF /StdCF /O <" + o_value.hex().encode() + b"> /U <"
        b"" + u_value.hex().encode() + b"> >>"
    )


def aes_256() -> bytes:
    """Revision 6: even checking a password needs AES."""
    filler = (b"\x11" * 48).hex().encode()
    return _encrypted(
        b"<< /Filter /Standard /V 5 /R 6 /Length 256 /P -4 "
        b"/CF << /StdCF << /CFM /AESV3 /AuthEvent /DocOpen /Length 32 >> >> "
        b"/StmF /StdCF /StrF /StdCF /O <" + filler + b"> /U <" + filler + b"> "
        b"/OE <" + (b"\x22" * 32).hex().encode() + b"> /UE <"
        b""
        + (b"\x33" * 32).hex().encode()
        + b"> /Perms <"
        + (b"\x44" * 16).hex().encode()
        + b"> >>"
    )


def unnormalized_text_pdf() -> bytes:
    """A font whose ToUnicode map turns its four codes into U+0001, a CR LF pair, U+1D160 and
    a lone surrogate, all of which the parser must normalize away or recompose."""
    cmap = (
        b"/CIDInit /ProcSet findresource begin 12 dict begin begincmap "
        b"/CMapName /Unnormal def 1 begincodespacerange <00> <FF> endcodespacerange "
        b"5 beginbfchar <41> <0041> <42> <0001> <43> <000D000A> <44> <D834DD60> <45> <D800> "
        b"endbfchar endcmap CMapName currentdict /CMap defineresource pop end end"
    )
    font = (
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /FirstChar 65 /LastChar 69 "
        b"/Widths [600 600 600 600 600] /ToUnicode 6 0 R >>"
    )
    return assemble(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [4 0 R] /Count 1 >>",
            font,
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 3 0 R >> >> /Contents 5 0 R >>",
            stream(b"BT /F1 12 Tf 72 720 Td (ABACADAEA) Tj ET"),
            stream(cmap),
        ]
    )
