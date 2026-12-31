"""Bounded cold lookup in publisher-operated public product/review directories.

No article URL/product mappings, remote search APIs, login flows or guessed links.
Directory matches are candidates, never measurements; the article collector separately
requires an exact tested specimen and physical test conditions.
"""
import re
from html.parser import HTMLParser
from http.client import HTTPException
from urllib.parse import urlencode, urljoin, urlsplit

from .discovery import Discovery
from .identification import identify
from .source_transport import public_page_bytes
from .source_types import SourceFailure

CAMERAS = "https://www.cined.com/camera-database/"
REVIEWS = "https://www.notebookcheck.net/Reviews.55.0.html"
APPLE_MODEL = re.compile(r"(MacBook (?:Air|Pro)|iPad (?:Air|Pro)) (\d{1,2}(?:\.\d+)?) (M\d+(?: (?:Pro|Max|Ultra))?)", re.I)
SONY_SUBJECT = re.compile(r"Sony (?:Alpha )?[aα](?:6\d{3}|\d+[rs]?\s+(?:IV|III|II|V))", re.I)


class DirectoryCards(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.active = None
        self.cards = []
        self.field = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = (a.get("class") or "").split()
        if tag == "a":
            self.field = None
            self.active = {"href": a.get("href") or "", "classes": set(cls),
                           "camera": a.get("data-camera") or "", "label": [], "title": [], "specs": []}
        elif self.active:
            if tag == "h2" and "introa_title" in cls:
                self.field = ("h2", "title")
            elif tag == "span" and "introa_review_specs" in cls:
                self.field = ("span", "specs")

    def handle_endtag(self, tag):
        if self.field and self.field[0] == tag:
            self.field = None
        if tag == "a" and self.active:
            self.cards.append(self.active)
            self.active = self.field = None

    def handle_data(self, data):
        if self.active:
            for field in (["label", self.field[1]] if self.field else ["label"]):
                if len(self.active[field]) < 100:
                    self.active[field].append(data[:600])

    def parse(self, raw):
        self.feed(public_page_bytes(raw).decode("utf-8", errors="replace"))
        self.close()
        return self.cards


def value(card, field):
    return " ".join("".join(card[field]).split())


def safe_link(base, href, path_pattern, query_pattern=""):
    if not href or len(href) > 1500 or re.search(r"[\s\\\x00-\x1f]", href):
        return None
    url = urljoin(base, href)
    parts = urlsplit(url)
    if (parts.scheme != "https" or parts.netloc != urlsplit(base).netloc or parts.fragment
            or not re.fullmatch(path_pattern, parts.path, re.I) or not re.fullmatch(query_pattern, parts.query)):
        return None
    return url


def exact_sony(text, identity):
    if not SONY_SUBJECT.fullmatch(text):
        return False
    return identify(text, source_kind="media").model_key == identity.model_key


def apple_match(card, model):
    """Require the primary review heading AND the first (tested processor) spec field."""
    if "introa_review" not in card["classes"]:
        return False
    heading = value(card, "title")
    cpu = value(card, "specs").split(",", 1)[0]
    chip = re.fullmatch(r"Apple (M\d+(?: (?:Pro|Max|Ultra))?)(?: \d{1,2}[- ]Core)?", cpu, re.I)
    if not chip or chip[1].casefold() != model[3].casefold():
        return False
    family = re.escape(f"Apple {model[1]} {model[2]}")
    # The publisher's introductory phrase is before " - ". Do not treat a rival in a subtitle as the subject.
    title = re.sub(r"^\d{1,3}%\s*", "", heading)
    # Prefix ending in an alternative/competitor comparison is not sufficient on its own.
    # Once the named subject is reached, accept only its own year/chip/variant -> "review" portion.
    match = re.search(r"(?:^| [-–—] )"+family+r"\s+(.{0,80}?)\breview\b", title, re.I)
    if not match or re.search(r"\b(?:review|vs|versus)\b", title[:match.start()], re.I):
        return False
    variant = match[1].strip().replace("(", "").replace(")", "").replace(",", " ")
    tokens = re.sub(r"\s+", " ", variant).strip()
    if not re.fullmatch(r"(?:(?:20\d{2}|M\d+(?: (?:Pro|Max|Ultra))?|base model|entry|tablet|laptop|notebook)\s*)*", tokens, re.I):
        return False
    named_chip = re.search(r"\bM\d+(?: (?:Pro|Max|Ultra))?\b", tokens, re.I)
    return not named_chip or named_chip[0].casefold() == chip[1].casefold()


class IndependentLabDiscovery:
    def __init__(self, fetch_index):
        self.fetch_index = fetch_index

    def discover(self, identity, force=False):
        camera = identity.category == "camera" and identity.brand == "Sony"
        apple = APPLE_MODEL.fullmatch(identity.model or "") if identity.brand == "Apple" and identity.category in ("laptop", "tablet") else None
        if identity.status != "identified" or not (camera or apple):
            return Discovery("unsupported_family", "尚无可核验的公开实验室目录，可补充原文链接。", identity.model_key, provider="independent_labs")
        provider = "cined" if camera else "notebookcheck"
        index = CAMERAS if camera else REVIEWS+"?"+urlencode({"introa_search_title": apple[1]+" "+apple[2]})
        steps = []
        def fetch(url):
            raw, sha, storage = self.fetch_index(url, force=force)
            steps.append(dict(url=url, snapshot_sha256=sha, storage_key=storage))
            return DirectoryCards().parse(raw)
        def report(status, note, urls=()):
            first = steps[0] if steps else {}
            return Discovery(status, note, identity.model_key, index, list(urls), first.get("snapshot_sha256"),
                             first.get("storage_key"), provider=provider, steps=steps)
        try:
            directory = fetch(index)
            urls = set()
            if camera:
                items = set()
                for card in directory:
                    if not {"camera-item", "flowbtn-lab"} <= card["classes"] or not exact_sony(card["camera"], identity):
                        continue
                    url = safe_link(CAMERAS, card["href"], r"/camera-database/", r"camera=[A-Za-z0-9-]+")
                    if url and exact_sony("Sony "+urlsplit(url).query.partition("=")[2].replace("-", " "), identity):
                        items.add(url)
                if len(items) != 1:
                    return report("not_found", "CineD 目录未列出唯一同型号受测机身。")
                camera_page = items.pop()
                for card in fetch(camera_page):
                    url = safe_link(camera_page, card["href"], r"/sony-[a-z0-9-]+-lab-test-[a-z0-9-]+/")
                    if not url:
                        continue
                    subject = urlsplit(url).path.strip("/").partition("-lab-test-")[0].replace("-", " ")
                    if not exact_sony(subject, identity):
                        continue
                    label = value(card, "label")
                    if label != "Read Lab Test Article":
                        title = re.fullmatch(r"(.{3,40}) Lab Test\s*[-–—:]\s*Rolling Shutter, Dynamic Range and Latitude", label, re.I)
                        if not title or not exact_sony(title[1], identity):
                            continue
                    urls.add(url)
            else:
                for card in directory:
                    url = safe_link(REVIEWS, card["href"], r"/[A-Za-z0-9-]+\.\d+\.0\.html")
                    if url and apple_match(card, apple):
                        urls.add(url)
            if len(urls) != 1:
                return report("not_found", "目录没有唯一符合测试型号与系列的原文，未按相似标题猜选。")
            return report("found", "从发布者公开目录找到唯一候选，数值仍须核对原文机型和条件。", sorted(urls))
        except SourceFailure as exc:
            return report("unavailable", "公开目录本次未能核验：" + exc.message)
        except (OSError, ValueError, RuntimeError, KeyError, HTTPException):
            return report("unavailable", "公开测评目录暂不可复核，未将其当成已测。")
