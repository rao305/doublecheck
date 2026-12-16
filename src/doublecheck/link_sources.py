"""Bounded HTTPS reads of operator-approved manufacturer compatibility pages."""

import http.client
import ipaddress
import re
import socket
import ssl
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from html.parser import HTMLParser
from pathlib import Path
from threading import BoundedSemaphore
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, model_validator

from .checker import Strict, norm
from .link_check import (
    Document,
    Product,
    ReplacementClaim,
    Research,
    public_url,
    registered_source_url,
    retrieved_now,
)

BYTE_LIMIT = 512_000
POOL = ThreadPoolExecutor(max_workers=2)
CAPACITY = BoundedSemaphore(2)
SKIP_TAGS = {"script", "style", "template", "noscript", "nav", "header", "footer"}
HEADINGS = {f"h{level}" for level in range(1, 7)}
BLOCKS = HEADINGS | {"p", "li"}
VOID_TAGS = {
    "area",
    "base",
    "br",
    "col",
    "embed",
    "hr",
    "img",
    "input",
    "link",
    "meta",
    "param",
    "source",
    "track",
    "wbr",
}


class LookupUnavailable(Exception):
    pass


class RegisteredReplacement(ReplacementClaim):
    row_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    def evidence(self) -> ReplacementClaim:
        return ReplacementClaim.model_validate(self.model_dump(exclude={"row_sha256"}))


class SourceEntry(Strict):
    id: str = Field(min_length=1, max_length=80)
    label: str = Field(min_length=1, max_length=200)
    source_url: str = Field(max_length=2048)
    expected_title: str = Field(min_length=1, max_length=200)
    compatibility_heading: str = Field(
        default="Compatibility", min_length=1, max_length=100
    )
    requirements_heading: str | None = Field(
        default="System Requirements", min_length=1, max_length=100
    )
    model_group: str | None = Field(default=None, min_length=1, max_length=100)
    source_query_key: str | None = Field(default=None, max_length=32)
    replacements: list[RegisteredReplacement] = Field(
        default_factory=list, max_length=8
    )

    @model_validator(mode="after")
    def check_replacement_scope(self) -> "SourceEntry":
        if self.replacements and (
            self.model_group is not None
            or self.requirements_heading is not None
            or any(
                claim.replacement_part.casefold() != self.id.casefold()
                for claim in self.replacements
            )
        ):
            raise ValueError(
                "Register replacement evidence for the exact part with per-claim conditions."
            )
        return self


class Listing(Strict):
    listing_url: str = Field(max_length=2048)
    manufacturer_domain: str = Field(max_length=253)
    variants: list[SourceEntry] = Field(min_length=1, max_length=4)


class Manifest(Strict):
    version: Literal[1]
    listings: list[Listing] = Field(min_length=1, max_length=32)

    @model_validator(mode="after")
    def trust_origins(self) -> "Manifest":
        if len({item.listing_url for item in self.listings}) != len(self.listings):
            raise ValueError("Duplicate listing URL.")
        for item in self.listings:
            domain = item.manufacturer_domain
            if public_url("https://" + domain) != "https://" + domain + "/":
                raise ValueError("Invalid manufacturer domain.")
            if len({variant.id for variant in item.variants}) != len(item.variants):
                raise ValueError("Duplicate variant ID.")
            if public_url(item.listing_url) != item.listing_url:
                raise ValueError("Noncanonical listing URL in manifest.")
            for entry in item.variants:
                if (
                    registered_source_url(entry.source_url, entry.source_query_key)
                    != entry.source_url
                ):
                    raise ValueError("Noncanonical source URL in manifest.")
            for url in [
                item.listing_url,
                *(entry.source_url for entry in item.variants),
            ]:
                host = urlsplit(url).hostname or ""
                if host != domain and not host.endswith("." + domain):
                    raise ValueError(
                        "The listing and source must belong to the configured manufacturer."
                    )
        return self


def read_manifest(path: Path) -> Manifest:
    with path.open("rb") as stream:
        body = stream.read(64_001)
    if len(body) > 64_000:
        raise ValueError("Manifest too large.")
    return Manifest.model_validate_json(body)


class PinnedHTTPS(http.client.HTTPSConnection):
    """Connect to the validated address while still checking TLS for the original hostname."""

    def __init__(self, host: str, address: str):
        self.tls_context = ssl.create_default_context()
        super().__init__(host, timeout=3, context=self.tls_context)
        self.address = address

    def connect(self) -> None:
        raw = socket.create_connection((self.address, 443), timeout=self.timeout)
        try:
            self.sock = self.tls_context.wrap_socket(raw, server_hostname=self.host)
        except BaseException:
            raw.close()
            raise


def resolve(host: str) -> list[str]:
    return list(
        dict.fromkeys(
            str(row[4][0])
            for row in socket.getaddrinfo(
                host, 443, family=socket.AF_INET, type=socket.SOCK_STREAM
            )
        )
    )


def fetch_html(
    url: str,
    resolver: Callable[[str], list[str]] = resolve,
    connector: Callable[[str, str], http.client.HTTPSConnection] = PinnedHTTPS,
    *,
    byte_limit: int = BYTE_LIMIT,
    decode_errors: Literal["strict", "replace"] = "strict",
    source_query_key: str | None = None,
) -> str:
    if registered_source_url(url, source_query_key) != url:
        raise LookupUnavailable("Noncanonical source URL.")
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    addresses = resolver(host)
    ips = [ipaddress.IPv4Address(address) for address in addresses]
    if not ips or any(
        not ip.is_global or ip.is_reserved or ip.is_multicast for ip in ips
    ):
        raise LookupUnavailable(
            "Source DNS does not resolve exclusively to public unicast addresses."
        )
    conn = connector(host, str(ips[0]))
    try:
        conn.request(
            "GET",
            parsed.path + ("?" + parsed.query if parsed.query else ""),
            headers={
                "Accept": "text/html",
                "Accept-Encoding": "identity",
                "User-Agent": "DoubleCheck (read-only compatibility lookup)",
            },
        )
        response = conn.getresponse()
        media_type = response.getheader("Content-Type", "").split(";", 1)[0].lower()
        encoding = response.getheader("Content-Encoding", "identity").lower()
        if (
            response.status != 200
            or media_type != "text/html"
            or encoding != "identity"
        ):
            raise LookupUnavailable(
                "Source returned a redirect, an error, or an unsupported response."
            )
        data = response.read(byte_limit + 1)
        if len(data) > byte_limit:
            raise LookupUnavailable("Source exceeded the response limit.")
        return data.decode("utf-8", errors=decode_errors)
    finally:
        conn.close()


class Blocks(HTMLParser):
    """Read rendered heading, paragraph, and list text; discard page chrome and scripts."""

    def __init__(self) -> None:
        super().__init__()
        self.items: list[tuple[str, str]] = []
        self.ignored: list[str] = []
        self.block: str | None = None
        self.parts: list[str] = []

    def flush(self) -> None:
        value = re.sub(r"[ \t\r\n\f]+", " ", "".join(self.parts)).strip(" \t\r\n\f")
        if self.block and value:
            self.items.append((self.block, value))
        self.block = None
        self.parts.clear()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        hidden = any(
            key == "hidden" or (key == "aria-hidden" and value == "true")
            for key, value in attrs
        )
        if self.ignored or tag in SKIP_TAGS or hidden:
            if tag not in VOID_TAGS:
                self.ignored.append(tag)
            return
        # A paragraph inside a list item belongs to that item. Keeping the
        # outer tag distinguishes model entries from adjacent group labels.
        if self.block == "li" and tag == "p":
            return
        if tag in BLOCKS or (tag in {"b", "strong"} and self.block is None):
            self.flush()
            self.block = tag
        elif tag == "br":
            self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if self.ignored:
            if self.ignored[-1] == tag:
                self.ignored.pop()
        elif tag == self.block:
            self.flush()

    def handle_data(self, data: str) -> None:
        if self.block and not self.ignored:
            self.parts.append(data)


def section(items: list[tuple[str, str]], title: str) -> list[tuple[str, str]]:
    hits = [
        i
        for i, (tag, value) in enumerate(items)
        if tag in HEADINGS and norm(value) == norm(title)
    ]
    if len(hits) != 1:
        return []
    idx = hits[0]
    heading = items[idx][0]
    stop = next(
        (
            i
            for i in range(idx + 1, len(items))
            if items[i][0] in HEADINGS and items[i][0] <= heading
        ),
        len(items),
    )
    return items[idx + 1 : stop]


def parse_document(entry: SourceEntry, html: str) -> Document:
    page = Blocks()
    page.feed(html)
    page.close()
    page.flush()
    titles = {norm(value) for tag, value in page.items if tag == "h1"}
    if titles != {norm(entry.expected_title)}:
        raise LookupUnavailable(
            "Manufacturer page title no longer matches the registered product."
        )
    rows = section(page.items, entry.compatibility_heading)
    if entry.replacements:
        scoped = [value for tag, value in rows if tag in {"p", "li"}]
        for claim in entry.replacements:
            if (
                sum(
                    sha256(row.encode()).hexdigest() == claim.row_sha256
                    and row.count(claim.quote) == 1
                    for row in scoped
                )
                != 1
            ):
                raise LookupUnavailable(
                    "Registered manufacturer replacement statement changed or was ambiguous."
                )
        return Document(
            source_url=entry.source_url,
            source_query_key=entry.source_query_key,
            fetched_at=retrieved_now(),
            compatibility="\n".join(claim.quote for claim in entry.replacements),
            replacements=[claim.evidence() for claim in entry.replacements],
        )
    if entry.model_group:
        hits = [
            i
            for i, (_, value) in enumerate(rows)
            if norm(value) == norm(entry.model_group or "")
        ]
        if len(hits) != 1:
            raise LookupUnavailable("Configured model group was not unique.")
        start = hits[0] + 1
        stop = next(
            (i for i in range(start, len(rows)) if rows[i][0] != "li"), len(rows)
        )
        rows = rows[start:stop]
    models = [value for tag, value in rows if tag == "li"]
    if not models:
        raise LookupUnavailable("No bounded compatibility list was found.")
    requirements = (
        [
            value
            for tag, value in section(page.items, entry.requirements_heading)
            if tag in {"p", "li"}
        ]
        if entry.requirements_heading
        else []
    )
    if entry.requirements_heading and not requirements:
        raise LookupUnavailable("The required system conditions were not found.")
    return Document(
        source_url=entry.source_url,
        fetched_at=retrieved_now(),
        source_query_key=entry.source_query_key,
        compatibility="\n".join(models),
        conditions=requirements,
    )


class PublicResearchProvider:
    """Only registered listing URLs can select configured manufacturer URLs."""

    def __init__(self, manifest: Manifest, fetch: Callable[[str], str] | None = None):
        self.listings = {listing.listing_url: listing for listing in manifest.listings}
        self.fetch = fetch

    def _lookup(self, item: Listing) -> Research:
        return Research(
            variants=[
                Product(
                    id=entry.id,
                    label=entry.label,
                    documents=[
                        parse_document(
                            entry,
                            self.fetch(entry.source_url)
                            if self.fetch
                            else fetch_html(
                                entry.source_url,
                                source_query_key=entry.source_query_key,
                            ),
                        )
                    ],
                )
                for entry in item.variants
            ]
        )

    def lookup(self, listing_url: str) -> Research:
        item = self.listings.get(listing_url)
        if not item:
            return Research(variants=[])
        if not CAPACITY.acquire(blocking=False):
            raise LookupUnavailable("Public lookup capacity is busy.")
        try:
            future = POOL.submit(self._lookup, item)
        except RuntimeError:
            CAPACITY.release()
            raise LookupUnavailable("Public lookup is unavailable.") from None
        future.add_done_callback(lambda _: CAPACITY.release())
        try:
            return future.result(timeout=10)
        except (OSError, ValueError, http.client.HTTPException):
            raise LookupUnavailable(
                "Manufacturer document could not be verified."
            ) from None
