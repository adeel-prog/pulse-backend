import csv
import tempfile
import unittest
import unittest.mock
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request

from linkedin_data_appender.appender import append_linkedin_data
from linkedin_data_appender.fetcher import (
    DEFAULT_USER_AGENT,
    FetchError,
    ProfileFetcher,
    StayOnLinkedInRedirect,
    is_auth_wall_html,
    load_robots_parser,
)


FIXTURES = Path(__file__).parent / "fixtures"
PROFILE_URL = "https://www.linkedin.com/in/jane-doe/"


class FakeHeaders:
    def get_content_charset(self) -> str:
        return "utf-8"


class FakeResponse:
    def __init__(self, body: bytes, url: str) -> None:
        self._body = body
        self._url = url
        self.headers = FakeHeaders()

    def geturl(self) -> str:
        return self._url

    def read(self, size: int = -1) -> bytes:
        if size is None or size < 0:
            return self._body
        return self._body[:size]

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, *args: object) -> bool:
        return False


class FakeOpener:
    def __init__(self, response: FakeResponse | Exception) -> None:
        self.response = response
        self.requests: list[Request] = []

    def open(self, request: Request, timeout: float | None = None) -> FakeResponse:
        self.requests.append(request)
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


class FetcherTests(unittest.TestCase):
    def test_robots_disallow_does_not_block_every_file(self) -> None:
        blocked = load_robots_parser("User-agent: *\nDisallow: /\n")
        allowed = load_robots_parser("User-agent: *\nAllow: /\n")

        self.assertFalse(blocked.can_fetch(DEFAULT_USER_AGENT, PROFILE_URL))
        self.assertTrue(allowed.can_fetch(DEFAULT_USER_AGENT, PROFILE_URL))

    def test_robots_disallow_skips_the_profile_request(self) -> None:
        def fail_open(*_args: object, **_kwargs: object) -> FakeOpener:
            raise AssertionError("profile URL should not be requested")

        fetcher = ProfileFetcher(robots_checker=lambda _url, _agent: False)
        with unittest.mock.patch("linkedin_data_appender.fetcher.build_opener", fail_open):
            with self.assertRaises(FetchError) as caught:
                fetcher.fetch(PROFILE_URL)

        self.assertIn("robots.txt", str(caught.exception))

    def test_auth_wall_html_is_an_error_and_profile_fixture_is_not(self) -> None:
        sign_in = "<html><head><title>Sign In | LinkedIn</title></head><body>Join now</body></html>"
        self.assertTrue(is_auth_wall_html(sign_in))
        self.assertFalse(is_auth_wall_html((FIXTURES / "jane_doe.html").read_text(encoding="utf-8")))
        self.assertFalse(
            is_auth_wall_html((FIXTURES / "jane_candidate.html").read_text(encoding="utf-8"))
        )

        opener = FakeOpener(FakeResponse(sign_in.encode(), PROFILE_URL))
        fetcher = ProfileFetcher(robots_checker=lambda _url, _agent: True)
        with unittest.mock.patch("linkedin_data_appender.fetcher.build_opener", return_value=opener):
            with self.assertRaises(FetchError) as caught:
                fetcher.fetch(PROFILE_URL)

        self.assertIn("login wall", str(caught.exception))
        self.assertEqual(len(opener.requests), 1)
        self.assertFalse(opener.requests[0].has_header("Cookie"))

    def test_http_profile_appends_candidate_fields_without_cookies(self) -> None:
        html = (FIXTURES / "jane_doe.html").read_text(encoding="utf-8")
        opener = FakeOpener(FakeResponse(html.encode(), PROFILE_URL))
        fetcher = ProfileFetcher(robots_checker=lambda _url, _agent: True)

        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)
            input_path = temp_path / "input.csv"
            output_path = temp_path / "output.csv"
            input_path.write_text(f"linkedin_url\n{PROFILE_URL}\n", encoding="utf-8")

            with unittest.mock.patch(
                "linkedin_data_appender.fetcher.build_opener",
                return_value=opener,
            ):
                append_linkedin_data(input_path, output_path, fetcher=fetcher)

            with output_path.open(newline="", encoding="utf-8") as handle:
                [row] = list(csv.DictReader(handle))

        self.assertEqual(row["linkedin_full_name"], "Jane Doe")
        self.assertEqual(row["linkedin_current_job_title"], "Designer")
        self.assertEqual(row["linkedin_company_name"], "Studio")
        self.assertEqual(row["linkedin_source"], "http")
        self.assertTrue(row["linkedin_total_experience"])
        self.assertTrue(row["linkedin_present_experience_in_current_company"])
        self.assertFalse(opener.requests[0].has_header("Cookie"))
        self.assertIn("LinkedInDataAppender/0.4.0", opener.requests[0].get_header("User-agent"))

    def test_blocked_http_status_stays_an_error(self) -> None:
        opener = FakeOpener(HTTPError(PROFILE_URL, 999, "Request denied", hdrs=None, fp=None))
        fetcher = ProfileFetcher(robots_checker=lambda _url, _agent: True)
        with unittest.mock.patch("linkedin_data_appender.fetcher.build_opener", return_value=opener):
            with self.assertRaises(FetchError) as caught:
                fetcher.fetch(PROFILE_URL)

        self.assertIn("HTTP 999", str(caught.exception))
        self.assertIn("does not log in", str(caught.exception))

    def test_redirects_must_stay_on_linkedin_profiles(self) -> None:
        handler = StayOnLinkedInRedirect()
        request = Request(PROFILE_URL)

        with self.assertRaises(FetchError) as off_site:
            handler.redirect_request(
                request,
                None,
                302,
                "Found",
                {},
                "https://evil.example/in/jane-doe/",
            )
        self.assertIn("leaves LinkedIn", str(off_site.exception))

        with self.assertRaises(FetchError) as auth_wall:
            handler.redirect_request(
                request,
                None,
                302,
                "Found",
                {},
                "/authwall?trk=bf",
            )
        self.assertIn("login wall", str(auth_wall.exception))

        with self.assertRaises(FetchError) as checkpoint:
            handler.redirect_request(
                request,
                None,
                302,
                "Found",
                {},
                "https://www.linkedin.com/checkpoint/challenge/",
            )
        self.assertIn("login wall", str(checkpoint.exception))


if __name__ == "__main__":
    unittest.main()
