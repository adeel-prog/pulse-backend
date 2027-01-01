from __future__ import annotations

import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urljoin, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener
from urllib.robotparser import RobotFileParser


DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (compatible; LinkedInDataAppender/0.5.0; "
    "+https://github.com/adeel-prog/pulse-backend)"
)

_PROFILE_PATH_RE = re.compile(r"^/(?:mwlite/)?in/[^/?#]+", re.I)
_PUB_PROFILE_PATH_RE = re.compile(r"^/pub/[^/?#]+", re.I)

MAX_RESPONSE_BYTES = 2_000_000

LOGIN_WALL_MESSAGE = (
    "LinkedIn returned a login wall instead of a public profile. "
    "Save the profile HTML you are allowed to use and pass --html-file or --html-dir."
)

ROBOTS_BLOCKED_MESSAGE = (
    "robots.txt does not allow fetching this LinkedIn profile. "
    "Save the profile HTML you are allowed to use and pass --html-file or --html-dir."
)

_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
_OG_TITLE_RE = re.compile(
    r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\'](.*?)["\']',
    re.I | re.S,
)
_OG_TITLE_CONTENT_FIRST_RE = re.compile(
    r'<meta[^>]+content=["\'](.*?)["\'][^>]+property=["\']og:title["\']',
    re.I | re.S,
)
_AUTH_WALL_HEADINGS = {
    "sign in",
    "sign up",
    "login",
    "log in",
    "join linkedin",
    "linkedin login, sign in",
    "linkedin: log in or sign up",
}
_AUTH_WALL_PATH_MARKERS = (
    "/authwall",
    "/login",
    "/signup",
    "/uas/",
    "/checkpoint/",
)


@dataclass(slots=True)
class FetchResult:
    content: str
    source: str


class FetchError(RuntimeError):
    """Raised when profile HTML cannot be fetched."""


class StayOnLinkedInRedirect(HTTPRedirectHandler):
    """Follow redirects only while they stay on LinkedIn profile pages."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        absolute = urljoin(req.full_url, newurl)
        if not host_is_linkedin(urlparse(absolute).netloc):
            raise FetchError("Refusing redirect that leaves LinkedIn")
        if is_auth_wall_url(absolute):
            raise FetchError(LOGIN_WALL_MESSAGE)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class ProfileFetcher:
    """Fetch profile HTML from local snapshots or public HTTP responses.

    This client does not send cookies, session tokens, or login credentials,
    and it does not attempt to bypass authentication, robots.txt, or anti-bot
    controls. HTTP fetches are limited to linkedin.com profile URLs.
    """

    def __init__(
        self,
        timeout: float = 20.0,
        user_agent: str | None = None,
        robots_checker: Callable[[str, str], bool] | None = None,
    ) -> None:
        self.timeout = timeout
        self.user_agent = user_agent or DEFAULT_USER_AGENT
        self._robots_checker = robots_checker
        self._robots_cache: dict[tuple[str, str], RobotFileParser] = {}

    def fetch(self, url: str) -> FetchResult:
        if url.startswith(("http://", "https://")):
            return self._fetch_http(url)
        return self._fetch_file(url)

    def _fetch_http(self, url: str) -> FetchResult:
        parsed = urlparse(url)
        if parsed.username or parsed.password:
            raise FetchError("Refusing LinkedIn URL that contains credentials")
        if not is_linkedin_profile_url(url):
            raise FetchError("URL is not a LinkedIn profile (/in/...) link")
        if not self._allowed_by_robots(url):
            raise FetchError(ROBOTS_BLOCKED_MESSAGE)

        request = Request(
            url,
            headers={
                "User-Agent": self.user_agent,
                "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9",
            },
        )
        opener = build_opener(StayOnLinkedInRedirect)
        try:
            with opener.open(request, timeout=self.timeout) as response:
                final_url = response.geturl()
                if not host_is_linkedin(urlparse(final_url).netloc):
                    raise FetchError("Refusing content served from outside LinkedIn")
                if is_auth_wall_url(final_url):
                    raise FetchError(LOGIN_WALL_MESSAGE)
                charset = response.headers.get_content_charset() or "utf-8"
                raw = response.read(MAX_RESPONSE_BYTES + 1)
                if len(raw) > MAX_RESPONSE_BYTES:
                    raise FetchError("Profile response exceeded 2MB")
                content = raw.decode(charset, errors="replace")
        except HTTPError as exc:
            if exc.code in {401, 403, 429, 999}:
                raise FetchError(
                    f"HTTP {exc.code} while fetching profile. "
                    "This tool does not log in or bypass access controls. "
                    "Use --html-file or --html-dir with HTML you are allowed to store."
                ) from exc
            raise FetchError(f"HTTP {exc.code} while fetching profile") from exc
        except URLError as exc:
            raise FetchError(f"Network error while fetching profile: {exc.reason}") from exc

        if is_auth_wall_html(content):
            raise FetchError(LOGIN_WALL_MESSAGE)
        return FetchResult(content=content, source="http")

    def _allowed_by_robots(self, url: str) -> bool:
        if self._robots_checker is not None:
            return self._robots_checker(url, self.user_agent)
        parsed = urlparse(url)
        key = (parsed.scheme.lower(), parsed.netloc.lower())
        parser = self._robots_cache.get(key)
        if parser is None:
            parser = self._load_robots(parsed.scheme, parsed.netloc)
            self._robots_cache[key] = parser
        return parser.can_fetch(self.user_agent, url)

    def _load_robots(self, scheme: str, netloc: str) -> RobotFileParser:
        robots_url = f"{scheme}://{netloc}/robots.txt"
        request = Request(robots_url, headers={"User-Agent": self.user_agent})
        opener = build_opener(StayOnLinkedInRedirect)
        try:
            with opener.open(request, timeout=self.timeout) as response:
                raw = response.read(MAX_RESPONSE_BYTES + 1)
        except HTTPError as exc:
            raise FetchError(f"Could not read robots.txt: HTTP {exc.code}") from exc
        except URLError as exc:
            raise FetchError(f"Could not read robots.txt: {exc.reason}") from exc
        if len(raw) > MAX_RESPONSE_BYTES:
            raise FetchError("robots.txt response exceeded 2MB")
        return load_robots_parser(raw.decode("utf-8", errors="replace"))

    @staticmethod
    def _fetch_file(path_value: str) -> FetchResult:
        parsed = urlparse(path_value)
        path = Path(unquote(parsed.path)) if parsed.scheme == "file" else Path(path_value)
        if not path.exists():
            raise FetchError(f"Profile snapshot not found: {path}")
        return FetchResult(content=path.read_text(encoding="utf-8"), source="file")


def fetch_url(
    url: str,
    *,
    timeout_seconds: float = 20.0,
    user_agent: str | None = None,
) -> str:
    fetcher = ProfileFetcher(timeout=timeout_seconds, user_agent=user_agent)
    return fetcher.fetch(url).content


def load_robots_parser(content: str) -> RobotFileParser:
    """Parse robots.txt text into a parser whose can_fetch results are usable.

    urllib's RobotFileParser.can_fetch returns False until last_checked is set.
    parse() alone does not set it, so a freshly parsed file would look like a
    total block even when it allows the URL.
    """
    parser = RobotFileParser()
    parser.parse(content.splitlines())
    parser.last_checked = time.time()
    return parser


def host_is_linkedin(host: str) -> bool:
    hostname = host.lower().split("@")[-1].split(":")[0]
    if hostname.startswith("www."):
        hostname = hostname[4:]
    return hostname == "linkedin.com" or hostname.endswith(".linkedin.com")


def is_linkedin_profile_url(url: str) -> bool:
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"}:
        return False
    if parsed.username or parsed.password:
        return False
    path = parsed.path
    if not host_is_linkedin(parsed.netloc):
        return False
    return bool(_PROFILE_PATH_RE.match(path) or _PUB_PROFILE_PATH_RE.match(path))


def is_auth_wall_url(url: str) -> bool:
    path = urlparse(url).path.lower()
    return any(marker in path for marker in _AUTH_WALL_PATH_MARKERS)


def is_auth_wall_html(html: str) -> bool:
    titles: list[str] = []
    for pattern in (_TITLE_RE, _OG_TITLE_RE, _OG_TITLE_CONTENT_FIRST_RE):
        match = pattern.search(html)
        if match:
            titles.append(re.sub(r"\s+", " ", match.group(1)).strip().lower())
    return any(_is_auth_wall_title(title) for title in titles)


def _is_auth_wall_title(title: str) -> bool:
    heading = title.split("|", 1)[0].strip()
    return heading in _AUTH_WALL_HEADINGS
