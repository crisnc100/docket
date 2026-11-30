"""The contained parser's child: reads one uploaded PDF from stdin and writes one JSON line.

It is started as `python -I parse_child.py <memory> <cpu> <pages> <chars>` with an empty
environment, and imports nothing from Docket, so a bug in pypdf runs next to no secrets and
little code. It sets its own limits before it reads a byte of input. What it writes is
either {"pages": n, "text": "..."} or {"reason": code}, and nothing else ever leaves: no
pypdf message, which can quote the file's bytes.
"""

import ctypes
import io
import json
import os
import resource
import sys
import unicodedata

PARSE_LIMIT = "parse_limit"
TOO_MANY_PAGES = "too_many_pages"
ENCRYPTED = "encrypted"
PR_SET_PDEATHSIG = 1
SIGKILL = 9


def apply_limits(memory_bytes: int, cpu_seconds: int) -> None:
    """Raises when a limit cannot be set; the caller then refuses to parse."""
    # macOS does not enforce RLIMIT_AS, so development Macs run the child without it; the
    # Linux image is where the limit is proved (tests/test_parser_image.py).
    if sys.platform != "darwin":
        resource.setrlimit(resource.RLIMIT_AS, (memory_bytes, memory_bytes))
    # SIGXCPU at the soft limit, SIGKILL one second later if it is caught or ignored.
    resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds + 1))
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_NOFILE, (16, 16))
    os.nice(10)
    if sys.platform == "linux":
        # Dies with the worker, so a parse never outlives the activity that waits for it.
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.prctl(PR_SET_PDEATHSIG, SIGKILL, 0, 0, 0) != 0:
            raise OSError(ctypes.get_errno(), "prctl(PR_SET_PDEATHSIG) failed")
        # The kernel's OOM killer picks this process before the worker.
        with open("/proc/self/oom_score_adj", "w") as score:
            score.write("1000")


def normalize(text: str) -> str:
    """Line breaks become \\n; every other control character and every lone surrogate goes;
    the rest is NFC. After this, no character costs more than 4 bytes in the canonical JSON
    the model budget is priced on, where a control character would escape to 6."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    kept = "".join(
        char
        for char in text
        if char in "\n\t"
        or (unicodedata.category(char) != "Cc" and not 0xD800 <= ord(char) <= 0xDFFF)
    )
    return unicodedata.normalize("NFC", kept)


def cut(text: str, limit: int) -> str:
    """The first limit characters, still NFC: a cut between a base and its combining marks
    could leave a prefix that composes differently."""
    text = text[:limit]
    while not unicodedata.is_normalized("NFC", text):
        text = text[:-1]
    return text


def parse(content: bytes, max_pages: int, max_chars: int) -> dict:
    from pypdf import PdfReader
    from pypdf.errors import DependencyError

    try:
        reader = PdfReader(io.BytesIO(content))
        # pypdf has already tried the empty password, which opens a file that has only an
        # owner password.
        if reader.is_encrypted and not reader.decrypt(""):
            return {"reason": ENCRYPTED}
        pages = len(reader.pages)
        if pages > max_pages:
            return {"reason": TOO_MANY_PAGES}
        text = ""
        for index, page in enumerate(reader.pages):
            piece = normalize(page.extract_text())
            text = cut(text + ("\n" if index else "") + piece, max_chars)
            if len(text) >= max_chars:
                break
        return {"pages": pages, "text": text}
    except DependencyError:
        # AES needs the cryptography package, which Docket does not ship.
        return {"reason": ENCRYPTED}


def main(argv: list[str]) -> int:
    try:
        memory, cpu, max_pages, max_chars = (int(value) for value in argv)
        apply_limits(memory, cpu)
    except Exception:
        print(json.dumps({"reason": PARSE_LIMIT}))
        return 0
    try:
        result = parse(sys.stdin.buffer.read(), max_pages, max_chars)
    except BaseException:
        result = {"reason": PARSE_LIMIT}
    sys.stdout.write(json.dumps(result, ensure_ascii=False))
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
