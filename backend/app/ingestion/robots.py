"""Robots.txt policy fetching and caching per domain."""

from collections.abc import Callable
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser


class RobotsPolicyCache:
    """Per-crawl cache evaluating robots.txt rules with safe HTTP fetching."""

    def __init__(
        self,
        *,
        user_agent: str,
        fetch_text: Callable[[str], str | None],
        respect_robots: bool = True,
    ) -> None:
        self.user_agent = user_agent
        self.fetch_text = fetch_text
        self.respect_robots = respect_robots
        self._parsers: dict[str, RobotFileParser | None] = {}

    def _get_parser(self, origin: str) -> RobotFileParser | None:
        if origin in self._parsers:
            return self._parsers[origin]

        robots_url = f"{origin}/robots.txt"
        content = self.fetch_text(robots_url)
        if content is None:
            self._parsers[origin] = None
            return None

        parser = RobotFileParser()
        parser.set_url(robots_url)
        parser.parse(content.splitlines())
        self._parsers[origin] = parser
        return parser

    def is_allowed(self, url: str) -> bool:
        """Return True if crawling url is permitted under robots.txt."""
        if not self.respect_robots:
            return True
        parsed = urlparse(url)
        origin = f"{parsed.scheme}://{parsed.netloc}"
        parser = self._get_parser(origin)
        if parser is None:
            return True
        return bool(parser.can_fetch(self.user_agent, url))
