import unittest
from datetime import date
from pathlib import Path

from linkedin_data_appender.extractor import parse_profile_html
from linkedin_data_appender.models import (
    Experience,
    company_tenure_months,
    format_months,
    merge_experience_months,
)


FIXTURES = Path(__file__).parent / "fixtures"


class ParseProfileHtmlTest(unittest.TestCase):
    def test_extracts_headline_and_experience(self) -> None:
        html = """
        <html>
          <head>
            <title>Jane Candidate - Senior Engineer at Example Labs | LinkedIn</title>
            <meta property="og:title" content="Jane Candidate - Senior Engineer at Example Labs | LinkedIn">
            <script type="application/ld+json">
            {
              "@type": "Person",
              "name": "Jane Candidate",
              "jobTitle": "Senior Engineer",
              "worksFor": {"name": "Example Labs"}
            }
            </script>
          </head>
          <body>
            Senior Engineer at Example Labs Jan 2022 - Present
            Software Engineer at Earlier Co Jun 2019 - Dec 2021
          </body>
        </html>
        """

        profile = parse_profile_html(
            html,
            url="https://www.linkedin.com/in/jane-candidate/",
            fetched_at=date(2026, 5, 1),
        )

        self.assertEqual(profile.full_name, "Jane Candidate")
        self.assertEqual(profile.current_job_title, "Senior Engineer")
        self.assertEqual(profile.company_name, "Example Labs")
        self.assertEqual(profile.present_experience_months, 52)
        self.assertEqual(profile.as_dict()["present_experience_in_current_company"], "4 years 4 months")
        self.assertEqual(profile.total_experience_months, 82)
        self.assertEqual(profile.as_dict()["total_experience"], "6 years 10 months")

    def test_falls_back_to_title(self) -> None:
        html = """
        <html>
          <head>
            <title>Sam Person - Product Manager at Acme Inc | LinkedIn</title>
          </head>
        </html>
        """

        profile = parse_profile_html(html, url="https://www.linkedin.com/in/sam-person/")

        self.assertEqual(profile.full_name, "Sam Person")
        self.assertEqual(profile.current_job_title, "Product Manager")
        self.assertEqual(profile.company_name, "Acme Inc")

    def test_present_experience_spans_all_roles_at_current_company(self) -> None:
        html = """
        <html>
          <head>
            <title>Alex Doe - Staff Engineer at Example Labs | LinkedIn</title>
          </head>
          <body>
            Staff Engineer at Example Labs Jan 2024 - Present
            Senior Engineer at Example Labs Jan 2022 - Dec 2023
            Engineer at Earlier Co Jan 2020 - Dec 2021
          </body>
        </html>
        """

        profile = parse_profile_html(
            html,
            url="https://www.linkedin.com/in/alex-doe/",
            fetched_at=date(2026, 5, 1),
        )

        self.assertEqual(profile.company_name, "Example Labs")
        self.assertEqual(profile.current_job_title, "Staff Engineer")
        # Jan 2022 through May 2026 across both Example Labs roles.
        self.assertEqual(profile.present_experience_months, 52)
        self.assertEqual(
            profile.as_dict()["present_experience_in_current_company"],
            "4 years 4 months",
        )

    def test_does_not_truncate_company_name_before_date(self) -> None:
        html = """
        <html>
          <body>
            Senior Engineer at Example Labs Jan 2022 - Present
          </body>
        </html>
        """

        profile = parse_profile_html(
            html,
            url="https://www.linkedin.com/in/jane-candidate/",
            fetched_at=date(2026, 5, 1),
        )

        self.assertEqual(profile.company_name, "Example Labs")
        self.assertNotEqual(profile.company_name, "Ex")

    def test_extracts_stacked_experience_blocks(self) -> None:
        html = """
        <html>
          <head>
            <title>Alex Doe - Staff Engineer at Example Labs | LinkedIn</title>
          </head>
          <body>
            <div>Staff Engineer</div>
            <div>Example Labs</div>
            <div>Jan 2024 - Present · 2 yrs 4 mos</div>
            <div>Senior Engineer</div>
            <div>Example Labs</div>
            <div>Jan 2022 - Dec 2023</div>
          </body>
        </html>
        """

        profile = parse_profile_html(
            html,
            url="https://www.linkedin.com/in/alex-doe/",
            fetched_at=date(2026, 5, 1),
        )

        self.assertEqual(profile.current_job_title, "Staff Engineer")
        self.assertEqual(profile.company_name, "Example Labs")
        self.assertEqual(profile.present_experience_months, 52)

    def test_reads_json_ld_graph_and_works_for_list(self) -> None:
        html = (FIXTURES / "jane_candidate.html").read_text(encoding="utf-8")

        profile = parse_profile_html(
            html,
            url="https://www.linkedin.com/in/jane-candidate/",
            fetched_at=date(2026, 5, 1),
        )

        self.assertEqual(profile.full_name, "Jane Candidate")
        self.assertEqual(profile.current_job_title, "Senior Engineer")
        self.assertEqual(profile.company_name, "Example Labs")
        self.assertEqual(profile.present_experience_months, 52)
        self.assertEqual(profile.total_experience_months, 82)

    def test_merge_experience_months_collapses_overlaps(self) -> None:
        experiences = [
            Experience(
                title="Engineer",
                company="Acme",
                start=date(2020, 1, 1),
                end=date(2022, 6, 1),
            ),
            Experience(
                title="Consultant",
                company="Other",
                start=date(2021, 1, 1),
                end=date(2023, 1, 1),
            ),
        ]

        self.assertEqual(merge_experience_months(experiences), 36)

    def test_current_role_overrides_stale_headline_and_ignores_script_noise(self) -> None:
        html = """
        <html>
          <head>
            <title>Alex Doe - Senior Engineer at Old Co | LinkedIn</title>
            <script>
              Senior Engineer at Ex Jan 2022 - Present
            </script>
            <script type="application/ld+json">
            {
              "@type": "Person",
              "name": "Alex Doe",
              "jobTitle": "Senior Engineer",
              "worksFor": {"name": "Old Co"}
            }
            </script>
          </head>
          <body>
            <span>Staff Engineer</span>
            <span>Staff Engineer</span>
            <span>Example Labs · Full-time</span>
            <span>Example Labs · Full-time</span>
            <span>San Francisco Bay Area</span>
            <span>Jan 2024 - Present · 2 yrs 4 mos</span>
            <span>Jan 2024 - Present · 2 yrs 4 mos</span>
            <span>Senior Engineer</span>
            <span>Example Labs · Full-time</span>
            <span>London, United Kingdom</span>
            <span>Jan. 2022 — Dec. 2023</span>
            <span>Engineer</span>
            <span>Earlier Co</span>
            <span>Jan 2020 to Dec 2021</span>
          </body>
        </html>
        """

        profile = parse_profile_html(
            html,
            url="https://www.linkedin.com/in/alex-doe/",
            fetched_at=date(2026, 5, 1),
        )

        self.assertEqual(profile.full_name, "Alex Doe")
        self.assertEqual(profile.current_job_title, "Staff Engineer")
        self.assertEqual(profile.company_name, "Example Labs")
        self.assertNotEqual(profile.company_name, "Ex")
        self.assertNotEqual(profile.company_name, "Old Co")
        # Jan 2022 through May 2026 across both Example Labs roles.
        self.assertEqual(profile.present_experience_months, 52)
        # 23 months at Earlier Co, 23 months then 28 months at Example Labs.
        # Total experience does not fill the one-month gap between those roles.
        self.assertEqual(profile.total_experience_months, 74)

    def test_inline_dates_accept_period_month_and_to_separator(self) -> None:
        html = """
        <html>
          <body>
            Engineer at Acme Inc Jan. 2020 to Present
          </body>
        </html>
        """

        profile = parse_profile_html(
            html,
            url="https://www.linkedin.com/in/acme-engineer/",
            fetched_at=date(2026, 5, 1),
        )

        self.assertEqual(profile.current_job_title, "Engineer")
        self.assertEqual(profile.company_name, "Acme Inc")
        self.assertEqual(profile.present_experience_months, 76)
        self.assertEqual(profile.total_experience_months, 76)

    def test_company_tenure_and_format_months(self) -> None:
        experiences = [
            Experience(
                title="Staff Engineer",
                company="Example Labs",
                start=date(2024, 1, 1),
                end=date(2026, 5, 1),
                is_current=True,
            ),
            Experience(
                title="Senior Engineer",
                company="Example Labs",
                start=date(2022, 1, 1),
                end=date(2023, 12, 1),
            ),
        ]

        self.assertEqual(company_tenure_months(experiences, "Example Labs"), 52)
        self.assertEqual(format_months(52), "4 years 4 months")
        self.assertEqual(format_months(1), "1 month")
        self.assertEqual(format_months(12), "1 year")
        self.assertEqual(format_months(0), "0 months")
        self.assertEqual(format_months(None), "")

    def test_reads_json_ld_list_fields(self) -> None:
        html = """
        <html>
          <head>
            <title>Pat Lee | LinkedIn</title>
            <script type="application/ld+json">
            {
              "@type": "Person",
              "name": ["Pat Lee"],
              "jobTitle": ["Staff Engineer"],
              "worksFor": [{"name": "Northwind"}]
            }
            </script>
          </head>
        </html>
        """

        profile = parse_profile_html(html, url="https://www.linkedin.com/in/pat-lee/")

        self.assertEqual(profile.full_name, "Pat Lee")
        self.assertEqual(profile.current_job_title, "Staff Engineer")
        self.assertEqual(profile.company_name, "Northwind")

    def test_reads_name_from_og_description(self) -> None:
        html = """
        <html>
          <head>
            <meta property="og:description" content="Jane Doe - Designer at Studio | LinkedIn">
          </head>
        </html>
        """

        profile = parse_profile_html(html, url="https://www.linkedin.com/in/jane-doe/")

        self.assertEqual(profile.full_name, "Jane Doe")
        self.assertEqual(profile.current_job_title, "Designer")
        self.assertEqual(profile.company_name, "Studio")

    def test_grouped_company_first_experience_blocks(self) -> None:
        html = (FIXTURES / "alex_grouped.html").read_text(encoding="utf-8")

        profile = parse_profile_html(
            html,
            url="https://www.linkedin.com/in/alex-doe/",
            fetched_at=date(2026, 5, 1),
        )

        self.assertEqual(profile.full_name, "Alex Doe")
        self.assertEqual(profile.current_job_title, "Staff Engineer")
        self.assertEqual(profile.company_name, "Example Labs")
        self.assertEqual(profile.present_experience_months, 52)
        # 23 months at Earlier Co plus 23 and 28 months at Example Labs.
        # Total experience does not fill the one-month gap after Earlier Co.
        self.assertEqual(profile.total_experience_months, 74)

    def test_prefers_current_role_matching_headline_company(self) -> None:
        html = """
        <html>
          <head>
            <title>Pat Lee - Engineer at Main Co | LinkedIn</title>
          </head>
          <body>
            Advisor at Side Co Jan 2024 - Present
            Engineer at Main Co Jan 2020 - Present
          </body>
        </html>
        """

        profile = parse_profile_html(
            html,
            url="https://www.linkedin.com/in/pat-lee/",
            fetched_at=date(2027, 1, 1),
        )

        self.assertEqual(profile.current_job_title, "Engineer")
        self.assertEqual(profile.company_name, "Main Co")
        self.assertEqual(profile.present_experience_months, 84)
        self.assertEqual(profile.total_experience_months, 84)

    def test_uses_duration_text_when_dates_are_missing(self) -> None:
        html = """
        <html>
          <head>
            <title>Pat Lee - Staff Engineer at Northwind | LinkedIn</title>
          </head>
          <body>
            <div>Staff Engineer</div>
            <div>Northwind</div>
            <div>4 yrs 4 mos</div>
          </body>
        </html>
        """

        profile = parse_profile_html(html, url="https://www.linkedin.com/in/pat-lee/")

        self.assertEqual(profile.current_job_title, "Staff Engineer")
        self.assertEqual(profile.company_name, "Northwind")
        self.assertEqual(profile.present_experience_months, 52)
        self.assertEqual(profile.total_experience_months, 52)
        self.assertEqual(profile.as_dict()["total_experience"], "4 years 4 months")


if __name__ == "__main__":
    unittest.main()
