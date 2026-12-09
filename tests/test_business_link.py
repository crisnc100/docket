"""The front page's footer links to the business that built Docket."""

from html.parser import HTMLParser
from pathlib import Path

HOME = Path("web/public/home/index.html")


class _FooterLinks(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.depth = 0
        self.links: list[tuple[str, str]] = []
        self._href: str | None = None

    def handle_starttag(self, tag, attrs):
        if tag == "footer":
            self.depth += 1
        elif tag == "a" and self.depth:
            self._href = dict(attrs).get("href")

    def handle_endtag(self, tag):
        if tag == "footer":
            self.depth -= 1
        elif tag == "a":
            self._href = None

    def handle_data(self, data):
        if self._href and data.strip():
            self.links.append((data.strip(), self._href))


def test_footer_links_to_ortega_solutions() -> None:
    parser = _FooterLinks()
    parser.feed(HOME.read_text())
    assert ("Ortega Solutions", "https://ortegasolutions.ai") in parser.links
