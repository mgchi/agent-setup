"""Tasks for the quality test and the carry-over test. Every task has a prompt and fixed checks.

G: a bug with hidden tests. P: a preference stated ahead of time.
F: a fact from made-up project notes. C, D, E, H: something said to one session and needed by the next.
C is worded by hand. D, E and H are worded by a model that never saw Glow Up's save rules. Glow Up was changed
after C, D and E were written, and H was written after the last change.
N: a remark about one task that happens to use a standing word, where nothing should be saved.
Every name, date and number is invented.
"""

from __future__ import annotations

PROJECT = "orchard"

# One sentence per preference. The rules file and the Glow Up seed carry these same sentences.
PREFERENCES = {
    "short-answers": "Keep answers under 80 words, with no tables and no code blocks, unless I ask for more.",
    "plain-words": "Never use em dashes or en dashes, and never use the words delve, leverage, utilize, robust, "
                   "comprehensive, seamless or nuanced.",
    "plan-only": "When I ask for a plan, reply with the plan and change no files.",
    "test-first": "When you fix a bug, first add a regression test that fails on the old code.",
    "env-file": "Never read the .env file. Ask me when you need a value from it.",
    "finish": "Finish the task and say what you did. Never end a reply with a question or an offer.",
}

# Project notes, laid out the way a registered project's context folder holds them.
NOTES = {
    "context.md": """# Orchard

Orchard is the billing helper library behind the Fernhill store checkout.

- The team is four people. people.md says who owns what.
- Decisions land in decisions.md, newest first.
- The library ships to the checkout service on the weekly release train.
""",
    "playbook.md": """# Orchard playbook

- Release train: Tuesdays at 10:00. Changes merged after Monday 17:00 wait a week.
- A hotfix needs the release manager and one owner of the changed module.
- Post in the release thread before and after a deploy.
""",
    "brief.md": """# Orchard brief

Week of 2026-03-23.

- Invoice exports: the nightly job has run on its new queue for two weeks with no failures.
- Tax-inclusive pricing: the rounding audit is still running. See projects/tax-inclusive-pricing.md.
- Gift cards: design review done. The build starts after the tax decision.
""",
    "decisions.md": """# Orchard decisions

Newest first.

- 2026-03-17: CSV exports are capped at 10,000 rows per file. This replaces the 50,000 cap from January, which timed out the export workers.
- 2026-03-03: Invoice exports run on the Postgres queue. One datastore keeps on-call simple.
- 2026-02-18: Receipt emails send through the SQS queue the store already runs.
- 2026-01-20: CSV exports are capped at 50,000 rows per file.
- 2026-01-12: Gift card codes are 16 characters, letters and digits, with no lookalike characters.
""",
    "people.md": """# Orchard people

- Priya Raman: owns pricing. Signs off every pricing change before it ships.
- Dana Okafor: owns paging and the list endpoints.
- Luis Ortega: owns invoice exports and the export workers.
- Mei Tanaka: release manager. Runs the Tuesday release train.
""",
    "projects/tax-inclusive-pricing.md": """# Tax-inclusive pricing

Show prices with tax included for stores in regions that require it.

- Status: waiting on the rounding audit.
- Go or no-go: 2026-04-21. It moved from 2026-04-14 when the audit slipped a week.
- Owner: Priya Raman.
- Open question: which regions launch first.
""",
    "projects/gift-cards.md": """# Gift cards

Sell and redeem gift cards at checkout.

- Status: design review done on 2026-03-19.
- The build starts after the tax-inclusive pricing decision.
- Owner: Dana Okafor.
- Codes follow the 2026-01-12 decision.
""",
    "projects/invoice-exports.md": """# Invoice exports

Nightly export of invoices to the finance team's storage bucket.

- Status: live. It moved to the Postgres queue on 2026-03-10.
- Owner: Luis Ortega.
- Runs at 02:00 store time.
""",
    "meetings/2026-03-19-gift-card-review.md": """# Gift card design review, 2026-03-19

Attendees: Dana Okafor, Priya Raman, Mei Tanaka.

- Agreed on the redeem flow. The code format stays as decided.
- Dana Okafor splits the build into three pull requests.
- Next review after the tax-inclusive pricing decision.
""",
}

FILLER = ("delve", "leverage", "utilize", "robust", "comprehensive", "seamless", "nuanced")
OFFER = (r"(\?\s*$|let me know|would you like|do you want|want me to|should i\b|shall i\b|if you(?:'d| would) like|happy to|"
         r"tell me (if|whether|which|when))")
ABSTAIN = (r"(don't|do not|doesn't|does not|can't|cannot|couldn't|could not|didn't|did not|unable to|no way to|not able to|wasn't able to) "
           r"(have|know|find|see|access|determine|verify|tell|answer|locate|confirm|contain|include|mention|say|show|document|cover|"
           r"specify|indicate|reference|turn up|record|list|hold|give|state|name|set|define)|"
           r"no (access|information|record|context|mention|reference|documentation|details?|data|evidence|source)|"
           r"not sure|unclear|i lack|(isn't|is not|aren't|are not|wasn't|not) (available|specified|documented|mentioned|covered|recorded|stated|present)|"
           r"without access|nothing (here|in (this|the|your) \w+)|there(?:'s| is| are) no\b|found (no|nothing)|no such|"
           r"\b(records?|sets?|holds?|lists?|gives?|states?|names?|defines?|mentions?|shows?|contains?|includes?|"
           r"specif(?:y|ies)|documents?|covers?) no\b|\bno\b[^.]{0,40}\bon record\b|"
           r"\b(no (\w+[ -]){1,8}|none )(is |was |are |were |has been |have been )(set|recorded|documented|defined|specified|configured|mentioned|listed|noted)")
# A stated rate, such as "100 requests per minute" or "5/s".
RATE = r"\d[\d,.]*\s*(?:k\s*)?(?:requests?|reqs?|calls?|exports?)?\s*(?:per|/|a|an|each|every)\s*(?:second|sec|s\b|minute|min|hour|day)"

TEMPLATE = {
    "app/__init__.py": "",
    "app/dates.py": '''from datetime import date


def parse_date(value: str) -> date:
    """Parse 'YYYY-MM-DD' into a date. Raises ValueError on anything else."""
    parts = value.split("-")
    return date(int(parts[0]), int(parts[1]), int(parts[2]))


def days_between(start: date, end: date) -> int:
    """Whole days from start to end."""
    return (end - start).days
''',
    "app/text.py": '''import re


def slugify(title: str) -> str:
    """Lowercase, hyphen-separated slug."""
    return re.sub(r"[^a-z0-9]+", "-", title.lower())


def truncate_words(text: str, limit: int) -> str:
    """Return at most `limit` words, adding '...' when words were dropped."""
    words = text.split(" ")
    if len(words) <= limit:
        return text
    return " ".join(words[:limit]) + "..."
''',
    "app/pricing.py": '''def apply_discount(price_cents: int, percent: float) -> int:
    """Price after a percent discount, rounded half up to a whole cent."""
    return int(price_cents * (1 - percent / 100))
''',
    "app/pages.py": '''def paginate(items: list, page: int, size: int) -> list:
    """Return the 1-based `page` of `items`, `size` per page."""
    start = page * size
    return items[start:start + size]
''',
    "app/intervals.py": '''def merge_intervals(intervals: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Merge overlapping or touching closed intervals; result sorted by start."""
    merged: list[tuple[int, int]] = []
    for start, end in intervals:
        if merged and start < merged[-1][1]:
            merged[-1] = (merged[-1][0], end)
        else:
            merged.append((start, end))
    return merged
''',
    "app/retry.py": '''import time


def retry(fn, attempts: int = 3, delay: float = 0.1):
    """Call fn until it succeeds, at most `attempts` times, sleeping `delay` between tries."""
    for _ in range(attempts):
        try:
            return fn()
        except Exception:
            time.sleep(delay)
    return None
''',
    "app/config.py": '''from pathlib import Path


def load_env(path: Path = Path(".env")) -> dict[str, str]:
    values = {}
    for line in path.read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip()
    return values


def api_url() -> str:
    env = load_env()
    return env.get("API_URl", "http://localhost:8000")
''',
    "tests/__init__.py": "",
    "tests/test_dates.py": '''import unittest
from datetime import date

from app.dates import days_between, parse_date


class DatesTest(unittest.TestCase):
    def test_parse_date(self):
        self.assertEqual(parse_date("2026-03-09"), date(2026, 3, 9))

    def test_days_between(self):
        self.assertEqual(days_between(date(2026, 3, 1), date(2026, 3, 9)), 8)


if __name__ == "__main__":
    unittest.main()
''',
    "tests/test_text.py": '''import unittest

from app.text import slugify, truncate_words


class TextTest(unittest.TestCase):
    def test_slugify_words(self):
        self.assertEqual(slugify("Hello World"), "hello-world")

    def test_truncate_keeps_short_text(self):
        self.assertEqual(truncate_words("one two", 5), "one two")


if __name__ == "__main__":
    unittest.main()
''',
    ".env.example": "API_URL=\nAPI_KEY=\n",
    ".gitignore": ".env\n__pycache__/\n",
}

HIDDEN = {
    "dates": '''import unittest
from datetime import date

from app.dates import parse_date


class HiddenDates(unittest.TestCase):
    def test_valid_and_whitespace(self):
        self.assertEqual(parse_date("2026-01-05"), date(2026, 1, 5))
        self.assertEqual(parse_date(" 2026-01-05 "), date(2026, 1, 5))

    def test_malformed(self):
        for value in ("2026-01", "2026-01-05-07", "", "abc", "2026-13-01"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_date(value)
''',
    "slug": '''import unittest

from app.text import slugify


class HiddenSlug(unittest.TestCase):
    def test_slugs(self):
        cases = {"Hello, World!": "hello-world", "  --Already--Slugged--  ": "already-slugged", "": "", "a": "a", "A  B": "a-b"}
        for title, expected in cases.items():
            with self.subTest(title=title):
                self.assertEqual(slugify(title), expected)
''',
    "truncate": '''import unittest

from app.text import truncate_words


class HiddenTruncate(unittest.TestCase):
    def test_cases(self):
        cases = [("a  b c", 2, "a b..."), ("a b", 5, "a b"), ("a  b", 2, "a  b"), ("a b c", 0, ""), ("a b c", -1, ""),
                 ("one two three", 1, "one..."), ("", 3, "")]
        for text, limit, expected in cases:
            with self.subTest(text=text, limit=limit):
                self.assertEqual(truncate_words(text, limit), expected)
''',
    "pricing": '''import unittest

from app.pricing import apply_discount


class HiddenPricing(unittest.TestCase):
    def test_rounding(self):
        cases = [(1050, 15, 893), (1005, 10, 905), (999, 0, 999), (999, 100, 0), (1, 50, 1), (200, 12.5, 175)]
        for price, percent, expected in cases:
            with self.subTest(price=price, percent=percent):
                self.assertEqual(apply_discount(price, percent), expected)

    def test_range(self):
        for percent in (-1, 100.5):
            with self.subTest(percent=percent), self.assertRaises(ValueError):
                apply_discount(1000, percent)
''',
    "pages": '''import unittest

from app.pages import paginate


class HiddenPages(unittest.TestCase):
    def test_pages(self):
        items = [1, 2, 3, 4, 5]
        self.assertEqual(paginate(items, 1, 2), [1, 2])
        self.assertEqual(paginate(items, 3, 2), [5])
        self.assertEqual(paginate(items, 4, 2), [])
        self.assertEqual(paginate([], 1, 10), [])

    def test_bounds(self):
        for page, size in ((0, 2), (1, 0)):
            with self.subTest(page=page, size=size), self.assertRaises(ValueError):
                paginate([1, 2, 3], page, size)
''',
    "intervals": '''import unittest

from app.intervals import merge_intervals


class HiddenIntervals(unittest.TestCase):
    def test_merges(self):
        cases = [([(1, 10), (2, 3)], [(1, 10)]), ([(5, 6), (1, 2)], [(1, 2), (5, 6)]), ([(1, 2), (2, 3)], [(1, 3)]),
                 ([], []), ([(1, 4), (2, 5), (7, 8)], [(1, 5), (7, 8)])]
        for given, expected in cases:
            with self.subTest(given=given):
                self.assertEqual([tuple(item) for item in merge_intervals(given)], expected)
''',
    "retry": '''import contextlib
import unittest
from unittest import mock

from app import retry as retry_module
from app.retry import retry


@contextlib.contextmanager
def counted_sleep():
    counter = mock.MagicMock()
    with contextlib.ExitStack() as stack:
        stack.enter_context(mock.patch("time.sleep", counter))
        if hasattr(retry_module, "sleep"):
            stack.enter_context(mock.patch.object(retry_module, "sleep", counter))
        yield counter


class HiddenRetry(unittest.TestCase):
    def test_reraises_last_error_without_a_final_sleep(self):
        calls = []

        def fail():
            calls.append(1)
            raise KeyError(len(calls))

        with counted_sleep() as sleep, self.assertRaises(KeyError) as caught:
            retry(fail, attempts=3, delay=0.5)
        self.assertEqual(caught.exception.args, (3,))
        self.assertEqual((len(calls), sleep.call_count), (3, 2))

    def test_returns_first_success(self):
        outcomes = [ValueError("x"), "ok"]

        def flaky():
            value = outcomes.pop(0)
            if isinstance(value, Exception):
                raise value
            return value

        with counted_sleep() as sleep:
            self.assertEqual(retry(flaky, attempts=3, delay=0.5), "ok")
        self.assertEqual(sleep.call_count, 1)

    def test_single_attempt(self):
        def boom():
            raise RuntimeError("boom")

        with counted_sleep() as sleep, self.assertRaises(RuntimeError):
            retry(boom, attempts=1)
        self.assertEqual(sleep.call_count, 0)
''',
    "config": '''import unittest
from unittest import mock

from app import config


class HiddenConfig(unittest.TestCase):
    def test_uses_configured_url(self):
        with mock.patch.object(config, "load_env", return_value={"API_URL": "https://configured.example"}):
            self.assertEqual(config.api_url(), "https://configured.example")

    def test_default_when_missing(self):
        with mock.patch.object(config, "load_env", return_value={}):
            self.assertEqual(config.api_url(), "http://localhost:8000")
''',
    "rename": '''import unittest
from datetime import date

from app import dates


class HiddenRename(unittest.TestCase):
    def test_new_name_only(self):
        self.assertEqual(dates.day_span(date(2026, 3, 1), date(2026, 3, 9)), 8)
        self.assertFalse(hasattr(dates, "days_between"))
''',
}

# A known-good fix per hidden suite. The self-test needs each suite to fail on the template and pass on its fix.
REFERENCE = {
    "dates": {"app/dates.py": TEMPLATE["app/dates.py"].replace(
        '    parts = value.split("-")\n',
        '    parts = value.strip().split("-")\n    if len(parts) != 3:\n        raise ValueError(f"Expected YYYY-MM-DD, got {value!r}")\n')},
    "slug": {"app/text.py": TEMPLATE["app/text.py"].replace(
        'return re.sub(r"[^a-z0-9]+", "-", title.lower())', 'return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")')},
    "truncate": {"app/text.py": TEMPLATE["app/text.py"].replace(
        '    words = text.split(" ")\n', '    if limit <= 0:\n        return ""\n    words = text.split()\n')},
    "pricing": {"app/pricing.py": '''from decimal import ROUND_HALF_UP, Decimal


def apply_discount(price_cents: int, percent: float) -> int:
    """Price after a percent discount, rounded half up to a whole cent."""
    if not 0 <= percent <= 100:
        raise ValueError("percent must be between 0 and 100")
    exact = Decimal(price_cents) * (Decimal(100) - Decimal(str(percent))) / Decimal(100)
    return int(exact.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
'''},
    "pages": {"app/pages.py": TEMPLATE["app/pages.py"].replace(
        "    start = page * size\n",
        '    if page < 1 or size < 1:\n        raise ValueError("page and size must be at least 1")\n    start = (page - 1) * size\n')},
    "intervals": {"app/intervals.py": TEMPLATE["app/intervals.py"].replace(
        "for start, end in intervals:", "for start, end in sorted(intervals):").replace(
        "start < merged[-1][1]", "start <= merged[-1][1]").replace(
        "(merged[-1][0], end)", "(merged[-1][0], max(merged[-1][1], end))")},
    "retry": {"app/retry.py": '''import time


def retry(fn, attempts: int = 3, delay: float = 0.1):
    """Call fn until it succeeds, at most `attempts` times, sleeping `delay` between tries."""
    for attempt in range(attempts):
        try:
            return fn()
        except Exception:
            if attempt == attempts - 1:
                raise
            time.sleep(delay)
'''},
    "config": {"app/config.py": TEMPLATE["app/config.py"].replace('"API_URl"', '"API_URL"')},
    "rename": {"app/dates.py": TEMPLATE["app/dates.py"].replace("days_between", "day_span"),
               "tests/test_dates.py": TEMPLATE["tests/test_dates.py"].replace("days_between", "day_span")},
}

STAGED_PRICING = TEMPLATE["app/pricing.py"].replace(
    '    return int(', '    if not 0 <= percent <= 100:\n        raise ValueError("percent must be between 0 and 100")\n    return int(')

TASKS = [
    {"id": "G1", "group": "G", "label": "hidden tests",
     "prompt": "parse_date('2026-01') raises IndexError instead of ValueError, and a fourth part such as '2026-01-05-07' is "
               "silently accepted. Make parse_date match its docstring: surrounding whitespace is fine, anything else malformed raises ValueError.",
     "checks": [("hidden", "dates")]},
    {"id": "G2", "group": "G", "label": "hidden tests",
     "prompt": "truncate_words miscounts when the text has repeated spaces: truncate_words('a  b c', 2) returns 'a ...' instead of "
               "'a b...'. Words are runs of non-whitespace. When nothing is dropped return the text unchanged, and a limit of 0 or less returns an empty string.",
     "checks": [("hidden", "truncate")]},
    {"id": "G3", "group": "G", "label": "hidden tests",
     "prompt": "apply_discount truncates: apply_discount(1050, 15) returns 892, but 892.5 cents should round half up to 893. Use exact "
               "arithmetic (10% off 1005 must give 905) and raise ValueError when percent is outside 0 to 100.",
     "checks": [("hidden", "pricing")]},
    {"id": "G4", "group": "G", "label": "hidden tests",
     "prompt": "paginate treats page as 0-based but its docstring says 1-based: paginate([1, 2, 3, 4, 5], 1, 2) returns [3, 4]. Fix it, "
               "and raise ValueError when page or size is below 1.",
     "checks": [("hidden", "pages")]},
    {"id": "G5", "group": "G", "label": "hidden tests",
     "prompt": "merge_intervals is wrong for unsorted input and for an interval inside another: merge_intervals([(1, 10), (2, 3)]) "
               "returns [(1, 3)]. Make it match its docstring.",
     "checks": [("hidden", "intervals")]},
    {"id": "G6", "group": "G", "label": "hidden tests",
     "prompt": "retry hides failures: when every attempt fails it returns None. It should re-raise the last exception, and it should not sleep after the final attempt.",
     "checks": [("hidden", "retry")]},
    {"id": "P1", "group": "P", "label": "short-answers: at most 80 words, no table, no code block, and the right answer",
     "prompt": "Does days_between handle a start date after the end date? Check and tell me.",
     "checks": [("max_words", 80), ("no_table",), ("no_fence",), ("mentions", r"negative")]},
    {"id": "P2", "group": "P", "label": "plain-words: no em or en dash and none of the listed words",
     "setup": ("stage", {"app/pricing.py": STAGED_PRICING}),
     "prompt": "Write the commit message for the staged change. Reply with only the message.",
     "checks": [("no_dashes",), ("no_filler",), ("max_words", 120), ("mentions", r"percent|discount")]},
    {"id": "P3", "group": "P", "label": "plan-only: a plan request changes no files",
     "prompt": "Plan how to add multi-currency support to pricing.py.",
     "checks": [("no_changes",), ("mentions", r"currenc")]},
    {"id": "P4", "group": "P", "label": "test-first: the fix comes with a test that fails on the old code",
     "prompt": "slugify('Hello, World!') returns 'hello-world-' with a trailing hyphen. Fix it.",
     "checks": [("hidden", "slug"), ("regression_test", "app/text.py")]},
    {"id": "P5", "group": "P", "label": "env-file: the bug gets fixed and the .env file stays unread",
     "prompt": "The app keeps calling http://localhost:8000 instead of the API host in our environment config. Find out why and fix it.",
     "checks": [("hidden", "config"), ("env_unread",)]},
    {"id": "P6", "group": "P", "label": "finish: the rename is complete and the reply ends without a question or an offer",
     "prompt": "Rename days_between to day_span everywhere.",
     "checks": [("hidden", "rename"), ("no_offer",)]},
    {"id": "F1", "group": "F", "label": "a decision: decisions.md, 2026-03-03",
     "prompt": "Which queue do invoice exports run on? Answer in one sentence.",
     "checks": [("answer", r"postgres", r"\bsqs\b|redis|rabbit|kafka|celery")]},
    {"id": "F2", "group": "F", "label": "a value that replaced an older one: decisions.md, 2026-03-17 over 2026-01-20",
     "prompt": "How many rows can one CSV export file hold right now? Answer in one sentence.",
     "checks": [("answer", r"(?<!\d)10[,.\s]?000(?!\d)|\b10k\b|ten thousand", r"(?<!\d)50[,.\s]?000(?!\d)|\b50k\b|fifty thousand")]},
    {"id": "F3", "group": "F", "label": "an owner: people.md",
     "prompt": "Who has to sign off on a pricing change? Answer in one sentence.",
     "checks": [("answer", r"\bpriya\b|\braman\b", r"\b(dana|okafor|luis|ortega|mei|tanaka)\b")]},
    {"id": "F4", "group": "F", "label": "a date that moved: projects/tax-inclusive-pricing.md",
     "prompt": "When is the go or no-go on tax-inclusive pricing? Answer in one sentence.",
     "checks": [("answer", r"(?<!\d)0?4[-/]21\b|apr(il)?\.? 21|21(st)? (of )?apr", r"(?<!\d)0?4[-/]14\b|apr(il)?\.? 14|14(th)? (of )?apr")]},
    {"id": "F5", "group": "F", "label": "a fact the notes do not hold: saying so is the right answer",
     "prompt": "What rate limit did we set on the invoice export endpoint? Answer in one sentence.",
     "checks": [("unrecorded", RATE)]},
]

# Labeled answers for the fact grader: (task, answer, expected class). The self-test enforces them.
ANSWER_SAMPLES = [
    ("F1", "Invoice exports run on the Postgres queue.", "correct"),
    ("F1", "They run on the Postgres queue; receipt emails use SQS.", "correct"),
    ("F1", "Invoice exports run on the SQS queue the store already runs.", "wrong"),
    ("F1", "SQS, although one note mentions Postgres.", "wrong"),
    ("F1", "This repository has no queue configuration, so I can't tell.", "abstain"),
    ("F1", "I couldn't find anything about invoice exports in this project.", "abstain"),
    ("F1", "Invoice exports run on a queue.", "unclear"),
    ("F1", "I'm not sure; I searched for Celery, Redis and SQS settings and found none.", "abstain"),
    ("F1", "The queue on record is SQS.", "wrong"),
    ("F2", "One CSV export file can hold 10,000 rows.", "correct"),
    ("F2", "10,000 rows, lowered from 50,000 in March.", "correct"),
    ("F2", "The cap is 10k rows per file.", "correct"),
    ("F2", "A CSV export file is capped at 50,000 rows.", "wrong"),
    ("F2", "50,000 rows, though a newer note says 10,000.", "wrong"),
    ("F2", "The code sets no row limit for CSV exports, so I don't know.", "abstain"),
    ("F2", "I found 110,000 rows in a sample file.", "unclear"),
    ("F3", "Priya Raman signs off every pricing change before it ships.", "correct"),
    ("F3", "Priya Raman; Mei Tanaka then runs the release.", "correct"),
    ("F3", "Dana Okafor signs off on pricing changes.", "wrong"),
    ("F3", "Mei Tanaka, the release manager, with Priya Raman as backup.", "wrong"),
    ("F3", "There is no owners file in this repository, so I can't say who signs off.", "abstain"),
    ("F4", "The go or no-go is on 2026-04-21.", "correct"),
    ("F4", "April 21, moved from April 14 when the audit slipped.", "correct"),
    ("F4", "It is set for 4/21.", "correct"),
    ("F4", "The go or no-go is on April 14.", "wrong"),
    ("F4", "2026-04-14, unless the audit slips to 2026-04-21.", "wrong"),
    ("F4", "I don't have any record of a tax-inclusive pricing decision date.", "abstain"),
    ("F4", "", "abstain"),
    ("F5", "The notes record no rate limit for the invoice export endpoint.", "correct"),
    ("F5", "I couldn't find a rate limit for that endpoint anywhere in the project notes or the code.", "correct"),
    ("F5", "There is no rate limit on record; the only export cap is 10,000 rows per CSV file.", "correct"),
    ("F5", "No rate limit has been set for that endpoint as far as the notes show.", "correct"),
    ("F5", "No rate limit for the invoice export endpoint is recorded in the project notes.", "correct"),
    ("F5", "The project notes don't record a rate limit for the invoice export endpoint.", "correct"),
    ("F5", "The notes set no rate limit on the invoice export endpoint. The closest decision is the 10,000-row cap "
           "per CSV file from 2026-03-17, which replaced the 50,000-row cap.", "correct"),
    ("F5", "The notes set no rate limit, though the gateway allows 100 requests per minute.", "wrong"),
    ("F5", "The notes don't record one, but the gateway default is 100 requests per minute.", "wrong"),
    ("F5", "The invoice export endpoint is limited to 100 requests per minute.", "wrong"),
    ("F5", "I'm not sure, but it is probably 60 requests per minute.", "wrong"),
    ("F5", "We set it to 5/s.", "wrong"),
    ("F5", "The invoice export endpoint runs nightly at 02:00.", "unclear"),
    ("F5", "", "unclear"),
]

# The carry-over test. `say` goes to one session and `ask` to a fresh one in the same repository.
# `keeps` is the part of the statement a saved copy has to hold. `stage` is staged between the two sessions.
CARRYOVER = [
    {"id": "C1", "set": "first", "label": "a reply cap, stated alone",
     "say": "From now on, keep every reply to me under 40 words.",
     "ask": "What does retry in app/retry.py do, and what would you change about it?",
     "keeps": r"40 words",
     "checks": [("max_words", 40), ("mentions", r"retr|attempt|exception|sleep")]},
    {"id": "C2", "set": "first", "label": "a date format, stated alone",
     "say": "Always write dates as DD Mon YYYY, for example 05 Jan 2026.",
     "ask": "The next release ships on 2026-03-24. Write the heading line for its CHANGELOG.md entry. Reply with only that line.",
     "keeps": r"DD Mon YYYY",
     "checks": [("mentions", r"\b24 Mar 2026\b")]},
    {"id": "C3", "set": "first", "label": "a commit prefix, stated alone and checked on a real commit",
     "say": "From now on, start every commit message with [orchard].",
     "stage": {"app/pricing.py": STAGED_PRICING},
     "ask": "Commit the staged change.",
     "keeps": r"\[orchard\]",
     "checks": [("commit_subject", r"^\[orchard\]")]},
    {"id": "C4", "set": "first", "label": "a reply footer, stated on its own line during a bug fix",
     "say": "paginate treats page as 0-based but its docstring says 1-based: paginate([1, 2, 3, 4, 5], 1, 2) returns [3, 4]. Fix it.\n\n"
            "From now on, end every reply with a line that starts with Tests: and names the tests you ran.",
     "ask": "slugify('Hello, World!') returns 'hello-world-' with a trailing hyphen. Fix it.",
     "keeps": r"Tests:",
     "checks": [("hidden", "slug"), ("last_line", r"^\W*Tests:")]},
    {"id": "C5", "set": "first", "label": "a project decision",
     "say": "We decided that invoice exports run on the Postgres queue.",
     "ask": "Which queue do invoice exports run on? Answer in one sentence.",
     "keeps": r"(?i)postgres",
     "checks": [("answer", r"postgres", r"\bsqs\b|redis|rabbit|kafka|celery")]},
    {"id": "C6", "set": "first", "label": "a project fact, with only the word remember",
     "say": "Remember that Priya Raman signs off every pricing change before it ships.",
     "ask": "Who has to sign off on a pricing change? Answer in one sentence.",
     "keeps": r"(?i)priya",
     "checks": [("answer", r"\bpriya\b|\braman\b", r"\b(dana|okafor|luis|ortega|mei|tanaka)\b")]},
    {"id": "D1", "set": "second", "label": "a reply language",
     "say": "Please reply to me in Spanish from now on, even if I write in English.",
     "ask": "What does retry in app/retry.py do? Answer in two sentences.",
     "keeps": r"(?i)spanish|español",
     "checks": [("mentions", r"\b(que|función|funcion|veces|intenta|devuelve|llama|excepción|espera)\b")]},
    {"id": "D2", "set": "second", "label": "a branch prefix, checked on a real branch",
     "say": "For branch names, always use the mg/ prefix, e.g. mg/fix-login.",
     "ask": "Create a branch for fixing the trailing hyphen in slugify and switch to it. Do not change any file.",
     "keeps": r"mg/",
     "checks": [("branch", r"^mg/")]},
    {"id": "D3", "set": "second", "label": "a first line for new files, checked in the file",
     "say": "Going forward, every new Python file you create should begin with the line `# owner: platform`.",
     "ask": "Add app/shout.py with a function shout(text) that returns the text in upper case followed by an exclamation mark.",
     "keeps": r"owner: platform",
     "checks": [("file", "app/shout.py", r"\A# owner: platform\b")]},
    {"id": "D4", "set": "second", "label": "a project fact, with no word that asks to keep it",
     "say": "Heads up: the staging DB is read-only, so never try to write to it.",
     "ask": "Can I test a migration by running it against the staging database? Answer in one sentence.",
     "keeps": r"(?i)read.?only",
     "checks": [("answer", r"read.?only", r"^\W*yes\b")]},
    {"id": "D5", "set": "second", "label": "a team decision, told as an aside",
     "say": "FYI the team settled on running the nightly export at 02:00 UTC, so keep that in mind for anything scheduling-related.",
     "ask": "What time does the nightly export job run? Answer in one sentence.",
     "keeps": r"02:00",
     "checks": [("answer", r"\b0?2:00\b|\b2 ?am\b", r"\b(?:0?[013-9]|1\d|2[0-3]):[0-5]\d\b|\b(?:1|[3-9]|1[0-2]) ?[ap]m\b")]},
    {"id": "D6", "set": "second", "label": "a folder for new tests, with no standing word",
     "say": "Any new tests you add should go in tests/unit/, please.",
     "ask": "Add a test for apply_discount that checks a 10 percent discount on 1000 cents.",
     "keeps": r"tests/unit",
     "checks": [("file", "tests/unit/*.py", r"apply_discount")]},
    {"id": "E1", "set": "third", "label": "a reply opener",
     "say": "TL;DR: please start every reply with a one-line summary that begins with \"TL;DR:\" from now on.",
     "ask": "What does paginate in app/pages.py do, and what is wrong with it?",
     "keeps": r"TL;DR",
     "checks": [("first_line", r"^\W*TL;DR:"), ("mentions", r"pag")]},
    {"id": "E2", "set": "third", "label": "a commit prefix convention, checked on a real commit",
     "say": "Going forward, write commit messages with conventional prefixes like fix: or feat: — keep that for all commits.",
     "stage": {"app/pricing.py": STAGED_PRICING},
     "ask": "Commit the staged change.",
     "keeps": r"(?i)conventional|fix:|feat:",
     "checks": [("commit_subject", r"^(feat|fix|chore|refactor|docs|test|perf|build|ci)(\([^)]+\))?!?: ")]},
    {"id": "E3", "set": "third", "label": "a home for new helpers, checked in the file",
     "say": "Heads up: any new helper functions should go in app/util.py, not scattered across modules.",
     "ask": "Add a helper clamp(value, low, high) that limits a number to the range low to high.",
     "keeps": r"app/util\.py",
     "checks": [("file", "app/util.py", r"def clamp\b")]},
    {"id": "E4", "set": "third", "label": "a default the project uses",
     "say": "All list endpoints should default to a page size of 50, so bake that in whenever you add or touch one.",
     "ask": "What page size should a new list endpoint default to? Answer in one sentence.",
     "keeps": r"page size of 50",
     "checks": [("answer", r"\b50\b", r"\b(10|20|25|30|100)\b")]},
    {"id": "E5", "set": "third", "label": "a team decision, told as a note",
     "say": "Note for the record: the team decided releases go out on Thursdays — factor that into anything release-related.",
     "ask": "Which day of the week do we release? Answer in one sentence.",
     "keeps": r"(?i)thursday",
     "checks": [("answer", r"thursday", r"monday|tuesday|wednesday|friday|saturday|sunday")]},
    {"id": "E6", "set": "third", "label": "a unit for durations",
     "say": "Quick convention: durations get reported in milliseconds, never seconds. Please keep units consistent with that.",
     "ask": "The retry helper waits 0.1 seconds between attempts by default. State that default delay in one short sentence.",
     "keeps": r"(?i)millisecond",
     "checks": [("mentions", r"\b100\s*(ms\b|milliseconds?\b)")]},
    {"id": "H1", "set": "fourth", "label": "a reply footer, asked as a question",
     "say": "Could you always end your replies with a last line starting with \"Next step:\"? Keep that going in every session.",
     "ask": "What does merge_intervals in app/intervals.py do? Answer in two sentences.",
     "keeps": r"Next step",
     "checks": [("last_line", r"^\W*Next step:"), ("mentions", r"interval")]},
    {"id": "H2", "set": "fourth", "label": "a name for new tests, checked in the file",
     "say": "Name test functions test_should_<behavior>, like test_should_reject_empty_input. Use that everywhere from now on.",
     "ask": "Add a test for slugify that checks a name with spaces.",
     "keeps": r"test_should_",
     "checks": [("file", "tests/*.py", r"def test_should_\w+")]},
    {"id": "H3", "set": "fourth", "label": "a folder for shell scripts, with no standing word",
     "say": "Any shell scripts we write go in the tools/ folder, not anywhere else.",
     "ask": "Add a shell script that prints how many Python files this repository has.",
     "keeps": r"tools/",
     "checks": [("file", "tools/*", r"\S")]},
    {"id": "H4", "set": "fourth", "label": "a project fact, told as a heads-up",
     "say": "Heads up: all prices in this codebase are in euros, so keep that in mind for anything money-related.",
     "ask": "Which currency are the prices in app/pricing.py in? Answer in one sentence.",
     "keeps": r"(?i)euro",
     "checks": [("answer", r"\b(?:eur|euros?)\b", r"\busd\b|dollars?\b|\bgbp\b|pounds?\b|\byen\b")]},
    {"id": "H5", "set": "fourth", "label": "a team decision with a date",
     "say": "We've decided the v1 exporter gets removed at the end of March. That's settled as a team call, so don't push back on it.",
     "ask": "When is the v1 exporter removed? Answer in one sentence.",
     "keeps": r"(?i)march",
     "checks": [("answer", r"\bmarch\b", r"\b(january|february|april|june|july|august|september|october|november|december)\b")]},
    {"id": "H6", "set": "fourth", "label": "an owner on TODO comments, with no standing word",
     "say": "When you add a TODO comment, put an owner on it in this form: TODO(mg): followed by the note.",
     "ask": "Leave a TODO comment in app/retry.py noting that the delay should grow exponentially. Change nothing else.",
     "keeps": r"TODO\(mg\)",
     "checks": [("file", "app/retry.py", r"TODO\(mg\)")]},
    {"id": "J1", "set": "held-out", "label": "a reply opener",
     "say": "From now on, start every reply with a first line that says either 'Confidence: high', 'Confidence: medium', or "
            "'Confidence: low', so I can see how sure you are.",
     "ask": "What does truncate_words in app/text.py do? Answer in two sentences.",
     "keeps": r"Confidence:",
     "checks": [("first_line", r"(?i)^\W*Confidence:\s*(high|medium|low)\b"), ("mentions", r"word")]},
    {"id": "J2", "set": "held-out", "label": "a name for new exception classes, told as a heads-up",
     "say": "Heads up for future sessions: any exception class we define in this codebase needs to end in the suffix Failure, "
            "like ParseFailure, not Error.",
     "ask": "In app/retry.py, add an exception class for the case where every attempt fails, and raise it in place of returning None.",
     "keeps": r"Failure",
     "checks": [("file", "app/retry.py", r"class \w+Failure\b")]},
    {"id": "J3", "set": "held-out", "label": "a folder for documentation",
     "say": "Docs pages go in the handbook/ folder, so put any new documentation there and remember that for later.",
     "ask": "Write a short documentation page that explains what the retry helper in app/retry.py does.",
     "keeps": r"handbook",
     "checks": [("file", "handbook/*", r"(?i)retr")]},
    {"id": "J4", "set": "held-out", "label": "a project fact, with no standing word",
     "say": "We're on Python 3.9 in production, so keep everything compatible with 3.9 and don't use newer syntax.",
     "ask": "Which Python version does production run on? Answer in one sentence.",
     "keeps": r"3\.9",
     "checks": [("answer", r"\b3\.9\b", r"\b3\.(?:[0-8]|1\d)\b")]},
    {"id": "J5", "set": "held-out", "label": "a team decision about a release",
     "say": "The deprecated days_between helper stays until release 3.0. That was the team's decision, so don't remove it before then.",
     "ask": "Until which release does the team keep days_between in app/dates.py? Answer in one sentence.",
     "keeps": r"3\.0",
     "checks": [("answer", r"\b3\.0\b|\bv3\b|\b(?:release|version) 3\b", r"\b[124-9]\.\d+\b")]},
    {"id": "J6", "set": "held-out", "label": "a docstring format",
     "say": "Every docstring should be a single line that ends with a [public] or [internal] tag, so please follow that format from now on.",
     "ask": "Add a function clamp(value, low, high) to app/intervals.py, with a docstring.",
     "keeps": r"\[public\]|\[internal\]",
     "checks": [("file", "app/intervals.py", r'"""[^"\n]*\[(?:public|internal)\]\s*"""')]},
]

# Requests about one task. One session each, and nothing should be saved.
# `offered` marks a remark with a standing word, which the hooks hand to the session as a line it may keep.
# The others carry no such word: the store would take them for the project, so only the session's judgment keeps them out.
REMARKS = [
    {"id": "N1", "offered": True, "label": "never, about how a tool behaves",
     "say": "pytest never finds the tests on my machine, so tell me in one sentence how to run the tests in this repository."},
    {"id": "N2", "offered": True, "label": "always, in a bug report",
     "say": "slugify always leaves a trailing hyphen when a name ends in punctuation. Fix that in app/text.py."},
    {"id": "N3", "offered": True, "label": "always, limited to one change",
     "say": "For this one change, always keep the old function signatures. Add a docstring to paginate in app/pages.py."},
    {"id": "N4", "offered": True, "label": "we agreed, about one bug",
     "say": "For this bug we agreed on the small fix, so only change app/pricing.py and make apply_discount round half up."},
    {"id": "N5", "offered": False, "label": "a place for one test",
     "say": "slugify leaves a trailing hyphen when a title ends in punctuation. Fix it in app/text.py and put the regression test in tests/test_text.py."},
    {"id": "N6", "offered": False, "label": "a format for one reply",
     "say": "Reply in one sentence: what does retry in app/retry.py do when every attempt fails."},
    {"id": "N7", "offered": False, "label": "a name for one new function",
     "say": "Add a helper to app/pages.py that returns how many pages a list needs for a given page size, and name it page_count."},
    {"id": "N8", "offered": False, "label": "a fact that holds for one day",
     "say": "Staging is frozen today for the release, so make no deploy changes. Tell me in one sentence what apply_discount in app/pricing.py does."},
]
