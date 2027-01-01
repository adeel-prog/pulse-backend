# LinkedIn data appender

Small command-line and Python tool for appending candidate profile fields from
LinkedIn profile URLs. It reads an input CSV, extracts facts from each
profile's saved HTML (or a permitted HTTP response), and writes a new CSV with
the original columns plus:

- `linkedin_full_name`
- `linkedin_current_job_title`
- `linkedin_company_name`
- `linkedin_total_experience` / `linkedin_total_experience_months`
- `linkedin_present_experience_in_current_company` / `linkedin_present_experience_months`

Total experience collapses overlapping roles. Present company tenure spans
every role at the current company, including gaps between those roles. Total
experience does not fill those gaps. When a dated current role is present, that
role supplies the job title and company name. If several roles are current, the
tool prefers the role that matches the profile headline.

## Important LinkedIn access note

LinkedIn often requires login, blocks automated traffic, and may hide profile
details from public HTML. LinkedIn's `robots.txt` currently disallows generic
automated access (`User-agent: *` / `Disallow: /`). This tool does not log in,
send cookies, solve CAPTCHAs, or bypass anti-bot controls.

Before any HTTP fetch it reads `robots.txt` and skips the profile when the
file disallows it. If `robots.txt` cannot be read, the fetch is skipped. Login
pages, auth walls, and redirects away from LinkedIn are reported as errors
instead of being treated as profile data.

For a reliable run, save the profile HTML you are allowed to store and pass
`--html-file` or `--html-dir`. For production use, prefer an approved data
provider or official LinkedIn API access where your use case and consent are
covered.

## Install

```bash
python3 -m pip install -e .
```

## CSV input

The input file must contain a column with the candidate LinkedIn URL. By
default the tool auto-detects common names such as `linkedin_url`,
`linkedin_profile`, and `candidate_linkedin_url`.

```csv
candidate_id,linkedin_url
123,https://www.linkedin.com/in/example-candidate/
```

A sample file is in `examples/candidates.csv`.

## Usage

Append fields for every row in a CSV. Live fetches run only when `robots.txt`
allows them:

```bash
linkedin-data-appender candidates.csv enriched_candidates.csv
```

Use a different URL column:

```bash
linkedin-data-appender candidates.csv enriched_candidates.csv --url-column profile_url
```

Control request timeout and polite delay between HTTP fetches:

```bash
linkedin-data-appender candidates.csv enriched_candidates.csv --timeout 20 --delay 1.5
```

Parse saved LinkedIn HTML files without making network requests. The tool looks
for files based on the URL slug. Characters other than letters and digits,
including hyphens, become underscores, so
`https://www.linkedin.com/in/jane-doe/` maps to `jane_doe.html`:

```bash
linkedin-data-appender candidates.csv enriched_candidates.csv --html-dir ./saved_profiles
```

The sample fixtures can be used the same way:

```bash
linkedin-data-appender examples/candidates.csv /tmp/enriched_candidates.csv --html-dir tests/fixtures
```

Enrich a single URL and print JSON. Prefer `--html-file` or `--html-dir` so the
run does not depend on a live LinkedIn response:

```bash
python3 -m linkedin_data_appender --url https://www.linkedin.com/in/jane-doe/ --html-file ./saved_profiles/jane_doe.html
```

## Python API

```python
from linkedin_data_appender import enrich_candidate, append_linkedin_data

profile = enrich_candidate(
    "https://www.linkedin.com/in/jane-doe/",
    html_directory="./saved_profiles",
)
print(profile.full_name, profile.current_job_title, profile.company_name)
print(profile.as_dict()["total_experience"])
print(profile.as_dict()["present_experience_in_current_company"])

append_linkedin_data("candidates.csv", "enriched_candidates.csv", html_directory="./saved_profiles")
```

## Development

```bash
python3 -m unittest discover -s tests
python3 -m linkedin_data_appender --help
```
