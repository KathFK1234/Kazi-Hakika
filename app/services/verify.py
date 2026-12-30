"""The "Is this job real?" rules: pure functions, no AI, no I/O.

The same inputs always give the same checks, for everyone. Network facts
(when the domain was registered, whether the link opens) are looked up by
app.services.lookups and passed in, so every rule here is unit-testable.

Checks never quote the ad back: details name the rule that matched (for
example "registration fee"), never the pasted text, so stored results hold
no ad text.
"""

import ipaddress
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import date
from typing import Literal
from urllib.parse import unquote, urlsplit

from app.fields import in_one_piece

# "note" says something worth knowing and never counts towards the verdict.
Result = Literal["pass", "warn", "flag", "unknown", "skip", "note"]
Verdict = Literal["verified", "unverified", "flagged"]

NEW_DOMAIN_DAYS = 90
MAX_HOST = 253
MAX_TEXT = 10_000

_LABEL = r"(?P<company>[^/.]+)"  # the company as the first part of the site's name
_STEP = r"(?P<company>[^/]+)"  # the company as a step of the path
# Hiring platforms: name, and what a job page's host and path look like, with
# the company where the link names it. A link to one skips the website's age (it
# is the platform's, and old), so each is here for a reason: a paying customer
# gets its company part, or it names nobody and the label stays unverified.
# Every shape comes from real job links or the platform's own redirects.
PLATFORMS: dict[str, tuple[str, re.Pattern[str]]] = {
    domain: (name, re.compile(shape, re.IGNORECASE))
    for domain, name, shape in (
        # The company is named.
        ("greenhouse.io", "Greenhouse", rf"(?:job-)?boards(?:\.eu)?\.greenhouse\.io/{_STEP}"),
        ("lever.co", "Lever", rf"jobs(?:\.eu)?\.lever\.co/{_STEP}"),
        ("myworkdayjobs.com", "Workday", rf"{_LABEL}(?:\.wd\d+)?\.myworkdayjobs\.com/"),
        (
            "smartrecruiters.com",
            "SmartRecruiters",
            rf"(?:jobs|careers)\.smartrecruiters\.com/{_STEP}",
        ),
        ("ashbyhq.com", "Ashby", rf"jobs\.ashbyhq\.com/{_STEP}"),
        ("bamboohr.com", "BambooHR", rf"{_LABEL}\.bamboohr\.com/(?:careers|jobs)\b"),
        (
            "workable.com",
            "Workable",
            rf"(?:apply\.workable\.com/{_STEP}|(?P<company2>[^/.]+)\.workable\.com/)",
        ),
        ("csod.com", "Cornerstone", rf"{_LABEL}\.csod\.com/(?:$|(?:ux/)?ats/careersite\b)"),
        ("jobvite.com", "Jobvite", rf"jobs\.jobvite\.com/{_STEP}"),
        ("deel.com", "Deel", rf"jobs\.deel\.com/{_STEP}"),
        ("ycombinator.com", "Y Combinator", rf"ycombinator\.com/companies/{_STEP}/jobs\b"),
        ("teamtailor.com", "Teamtailor", rf"{_LABEL}(?:\.na)?\.teamtailor\.com/(?:$|jobs\b)"),
        ("recruitee.com", "Recruitee", rf"{_LABEL}\.recruitee\.com/(?:$|o/)"),
        ("personio.com", "Personio", rf"{_LABEL}\.jobs\.personio\.com/"),
        ("personio.de", "Personio", rf"{_LABEL}\.jobs\.personio\.de/"),
        ("icims.com", "iCIMS", r"[^/.-]*careers[^/.-]*-(?P<company>[^/.]+)\.icims\.com/jobs\b"),
        ("taleo.net", "Taleo", rf"{_LABEL}\.taleo\.net/careersection\b"),
        ("applytojob.com", "JazzHR", rf"{_LABEL}\.applytojob\.com/(?:$|apply\b)"),
        ("rippling.com", "Rippling", rf"ats\.rippling\.com/{_STEP}/jobs\b"),
        # Free to open under any name, so the company part says nothing.
        ("breezy.hr", "Breezy", r"[^/.]+\.breezy\.hr/(?:$|p/)"),
        ("zohorecruit.com", "Zoho Recruit", r"[^/.]+\.zohorecruit\.com/(?:jobs|careers)\b"),
        # A code or a job's title, never the company. On oraclecloud.com only
        # the careers sites: the rest of it is anyone's files.
        (
            "oraclecloud.com",
            "Oracle Recruiting",
            r"[a-z0-9-]+\.fa\.(?:[a-z0-9]+\.)?oraclecloud\.com/hcmUI/CandidateExperience\b",
        ),
        ("successfactors.com", "SuccessFactors", r"career\d+\.successfactors\.com/careers?\b"),
        ("successfactors.eu", "SuccessFactors", r"career\d+\.successfactors\.eu/careers?\b"),
        ("brightermonday.co.ke", "BrighterMonday", r"brightermonday\.co\.ke/listings/"),
        ("fuzu.com", "Fuzu", r"fuzu\.com/[a-z]+/jobs/"),
        ("myjobmag.co.ke", "MyJobMag", r"myjobmag\.co\.ke/job/"),
    )
}
ANYONES = frozenset({"Breezy", "Zoho Recruit"})
# Steps and names that are the platform's own, never a company.
NOT_A_COMPANY = frozenset(
    {
        "www", "app", "login", "account", "accounts", "support", "help", "api", "embed", "apply",
        "j", "job", "jobs", "career", "careers", "resources", "blog", "view", "search",
    }
)  # fmt: skip
# Deel gives many links a long code where others have the company.
_CODE = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", re.IGNORECASE)
_WORKDAY_SERVER = re.compile(r"wd\d+", re.IGNORECASE)
SHORTENERS = frozenset(
    {"bit.ly", "tinyurl.com", "t.co", "goo.gl", "ow.ly", "cutt.ly", "rb.gy", "shorturl.at", "is.gd"}
)
CHAT_HOSTS = frozenset({"wa.me", "whatsapp.com", "t.me", "telegram.me"})
FORM_HOSTS = frozenset({"forms.gle"})
PERSONAL_EMAIL_DOMAINS = frozenset(
    {
        "gmail.com",
        "googlemail.com",
        "yahoo.com",
        "yahoo.co.uk",
        "ymail.com",
        "outlook.com",
        "hotmail.com",
        "live.com",
        "msn.com",
        "icloud.com",
        "me.com",
        "aol.com",
        "protonmail.com",
        "proton.me",
        "gmx.com",
        "mail.com",
        "yandex.com",
    }
)
# Second-level suffixes where the registrable domain has three labels
# (acme.co.ke). A short list for the region instead of the full Public
# Suffix List; anything else is treated as name.tld.
MULTI_LABEL_SUFFIXES = frozenset(
    {
        "co.ke", "or.ke", "ac.ke", "go.ke", "ne.ke", "sc.ke", "me.ke", "info.ke", "mobi.ke",
        "co.tz", "or.tz", "ac.tz", "go.tz", "co.ug", "or.ug", "ac.ug", "go.ug", "co.rw",
        "com.ng", "org.ng", "com.gh", "co.za", "org.za", "co.uk", "org.uk", "ac.uk",
        "com.au", "co.in", "com.sg", "com.br", "co.jp", "com.eg", "com.et",
    }
)  # fmt: skip
LEGAL_WORDS = frozenset({"limited", "ltd", "plc", "inc", "llc", "llp", "co", "company", "the"})
COMPANY_FILLER = LEGAL_WORDS | {
    "kenya", "ke", "group", "holdings", "africa", "eastafrica", "ea", "international",
    "technologies", "technology", "tech", "solutions", "services", "careers", "jobs", "and",
}  # fmt: skip


@dataclass(frozen=True)
class Check:
    id: str
    label: str
    result: Result
    detail: str

    def as_dict(self) -> dict[str, str]:
        return asdict(self)


@dataclass(frozen=True)
class Ad:
    url: str | None
    text: str
    company: str
    agency: str | None = None


@dataclass(frozen=True)
class Link:
    host: str
    domain: str  # registrable domain, e.g. acme.co.ke
    platform: str | None  # "Greenhouse", "LinkedIn", ... when it's a hiring platform
    slug: str | None  # the company named by the platform's URL, if any
    kind: Literal["platform", "shortener", "chat", "form", "ip", "site"]


@dataclass(frozen=True)
class Lookups:
    """Network facts: None means unknown (lookup failed or not done)."""

    registered_on: date | None = None
    link_ok: bool | None = None
    # An AI app sent it, and it isn't on the board: not opened, on purpose.
    link_held: bool = False


# --- parsing -------------------------------------------------------------


def registrable_domain(host: str) -> str:
    labels = host.lower().strip(".").split(".")
    if len(labels) >= 3 and ".".join(labels[-2:]) in MULTI_LABEL_SUFFIXES:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def parse_link(url: str) -> Link | None:
    """None if it isn't an http(s) link with a host."""
    url = url.strip()
    if not in_one_piece(url):  # urlsplit drops tabs and line breaks unseen
        return None
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower().rstrip(".")
    except ValueError:
        return None
    # A browser goes where a backslash or a step back leads; the rules would
    # read the company, or even the site, from what it skips.
    steps = parts.path.lower().replace("%2e", ".").split("/")
    if "\\" in url or ".." in steps:
        return None
    # No real name is longer (RFC 1035), and the database stores no longer one.
    if parts.scheme not in ("http", "https") or not 1 <= len(host) <= MAX_HOST:
        return None
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        return Link(host, host, None, None, "ip")
    host = host.removeprefix("www.")
    domain = registrable_domain(host)
    segments = [s for s in parts.path.split("/") if s]

    if domain == "linkedin.com":
        slug = segments[1] if len(segments) >= 2 and segments[0] == "company" else None
        slug = slug if slug and _plain(slug) else None
        if segments and segments[0] in ("jobs", "company"):
            return Link(host, domain, "LinkedIn", slug, "platform")
    if domain in PLATFORMS:
        name, shape = PLATFORMS[domain]
        page = shape.match(f"{host}/{'/'.join(segments)}")
        if page is None:
            # Its blog, say: an ordinary website that we happen to know.
            return Link(host, domain, name, None, "site")
        return Link(host, domain, name, _named(page), "platform")
    if host in SHORTENERS or domain in SHORTENERS:
        return Link(host, domain, None, None, "shortener")
    if domain in CHAT_HOSTS or host in CHAT_HOSTS:
        return Link(host, domain, None, None, "chat")
    if host in FORM_HOSTS or (host == "docs.google.com" and segments[:1] == ["forms"]):
        return Link(host, domain, None, None, "form")
    return Link(host, domain, None, None, "site")


def _named(page: re.Match[str]) -> str | None:
    """The company a platform's link names, if it names one."""
    slug = next((s for s in page.groupdict().values() if s), None)
    if slug is None or slug.lower() in NOT_A_COMPANY or not _plain(slug):
        return None
    return None if _CODE.match(slug) or _WORKDAY_SERVER.fullmatch(slug) else slug


def _plain(slug: str) -> bool:
    """Not with a letter of another alphabet, written out or as %D0%B0: it can
    look like one of ours and would be dropped when names are compared."""
    return unquote(slug).isascii()


def needs_domain_lookup(link: Link | None) -> str | None:
    """The domain whose registration date matters, or None."""
    return link.domain if link is not None and link.kind == "site" else None


def _words(value: str) -> list[str]:
    folded = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode().lower()
    folded = folded.replace("&", " and ")
    return re.findall(r"[a-z0-9]+", folded)


def name_key(name: str) -> str:
    """Agency names compared without case, punctuation or legal suffixes."""
    return "".join(w for w in _words(name) if w not in LEGAL_WORDS)


def company_key(name: str) -> str:
    """As name_key; a name it leaves nothing of (another alphabet, or only
    legal words) is compared as written, so two such names stay apart."""
    return (name_key(name) or " ".join(name.lower().split()))[:200]


def _company_forms(company: str, first_word: bool = True) -> set[str]:
    named = [w for w in _words(company) if w not in LEGAL_WORDS]
    core = [w for w in named if w not in COMPANY_FILLER] or named
    forms = {"".join(named), "".join(core)}
    if core and first_word:
        forms.add(core[0])
    if len(named) >= 2:
        forms.add("".join(w[0] for w in named))  # Kenya Commercial Bank -> kcb
    return {f for f in forms if len(f) >= 3}


def names_match(company: str, label: str) -> bool:
    """Does a domain label or platform slug belong to the company?

    Exact forms only: look-alike domains (tausi-careers.com, tausi-jobs.com)
    are how scam ads borrow a real name, so they don't count as a match.
    """
    return "".join(_words(label)) in _company_forms(company)


# --- text rules ----------------------------------------------------------

_FEE_WORDS = (
    "application|processing|registration|admin|administration|medical|training|interview"
    "|facilitation|commitment|placement|booking|clearance|visa|visa processing|recruitment"
    "|consultation|uniform|onboarding|vetting|certificate|insurance"
)
FEE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("a fee to apply or get hired", re.compile(rf"\b(?:{_FEE_WORDS})\s+(?:fees?|charges?)\b")),
    ("pay a fee or deposit", re.compile(
        r"\bpay\s+(?:a\s+|the\s+|an?\s+)?(?:small\s+|one[- ]off\s+|refundable\s+)?"
        r"(?:fee|deposit|amount|charge)")),
    ("pay to", re.compile(r"\bpay\s+to\b")),
    ("refundable deposit", re.compile(r"\brefundable\s+(?:deposit|fee)\b")),
    ("money in KSh", re.compile(
        r"\b(?:ksh|kshs|kes|sh)\.?\s*\d[\d,]*(?:\.\d+)?\s*(?:/=|/-)?.{0,40}?\b(?:fee|deposit|pay)"
        r"|\b(?:fee|deposit|pay)\b.{0,40}?\b(?:ksh|kshs|kes)\.?\s*\d")),
    ("an M-Pesa till or paybill", re.compile(
        r"\b(?:till|paybill|pay\s*bill)\s*(?:no\.?|number|#)?\s*:?\s*\d{4,}"
        r"|\blipa\s+na\s+m-?pesa\b|\bm-?pesa\b.{0,40}?\b(?:till|paybill|send|pay)\b")),
    ("ada (a fee, in Kiswahili)", re.compile(r"\bada\s+ya\s+\w+|\blipa\s+ada\b")),
    ("send money", re.compile(r"\bsend\s+(?:the\s+)?money\b")),
)  # fmt: skip
# One character before the @ is enough: only the domain is used, and looking for
# the whole name takes time that grows with the square of a long word.
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)")
PHONE_RE = re.compile(
    r"(?<!\d)(?:\+|00)?(?:254|0)\s?[17]\d{2}[\s-]?\d{3}[\s-]?\d{3}\b|\+\d{10,14}\b"
)
WHATSAPP_RE = re.compile(r"\bwhats\s?app\b|\bwa\.me\b", re.IGNORECASE)
OVERSEAS_RE = re.compile(
    r"\b(?:abroad|overseas|gulf|middle east|saudi|ksa|riyadh|jeddah|qatar|doha|dubai|uae"
    r"|abu dhabi|oman|muscat|kuwait|bahrain|lebanon|jordan|iraq|poland|romania)\b"
)
RECRUIT_RE = re.compile(
    r"\b(?:recruit\w*|agenc\w*|placement|visa|air ?tickets?|work permits?|housemaids?"
    r"|house ?helps?|domestic workers?|caregivers?)\b"
)


# Letters and symbols that show nothing (Hangul fillers, the Braille blank).
_BLANKS = frozenset("\u115f\u1160\u2800\u3164")


# Cyrillic, Greek and small-capital letters drawn like Latin ones, by the shape
# people see: a capital can look like a different letter from its small form.
_LOOKALIKE_CAPITALS = str.maketrans(
    "\u0412\u041d\u0420\u0421\u0422\u0423\u0425\u041a\u041c"
    "\u0392\u0395\u0396\u0397\u0399\u039a\u039c\u039d\u03a1\u03a4\u03a5\u03a7\u0391\u039f",
    "BHPCTYXKMBEZHIKMNPTYXAO",
)
_LOOKALIKES = str.maketrans(
    # Cyrillic a v e k m n o r s t u h, dze, i, j, dotted h, palochka, komi d, qa, we
    "\u0430\u0432\u0435\u043a\u043c\u043d\u043e\u0440\u0441\u0442\u0443\u0445"
    "\u0455\u0456\u0458\u04bb\u04cf\u0501\u051b\u051d"
    # Greek alpha iota kappa nu omicron rho tau upsilon chi
    "\u03b1\u03b9\u03ba\u03bd\u03bf\u03c1\u03c4\u03c5\u03c7"
    # Dotless i, script a and g, and small capitals a b c d e g h i j k l m n o p r t u v w y z f s
    "\u0131\u0251\u0261"
    "\u1d00\u0299\u1d04\u1d05\u1d07\u0262\u029c\u026a\u1d0a\u1d0b\u029f\u1d0d\u0274\u1d0f"
    "\u1d18\u0280\u1d1b\u1d1c\u1d20\u1d21\u028f\u1d22\ua730\ua731",
    "abekmhopctyxsijhldqwaikvoptuxiagabcdeghijklmnoprtuvwyzfs",  # pragma: allowlist secret
)


_SPACES = re.compile(r"\s+")


def _single_spaces(text: str) -> str:
    """Each run of spaces as one, or one line break if it holds any. The rules
    allow spaces in several places in a row, and trying every way to share a
    long run between them would keep the whole server busy."""
    return _SPACES.sub(lambda run: "\n" if "\n" in run[0] else " ", text)


def _unfold(char: str) -> str:
    """Compatibility characters as plain ones ("\uff21" as "A"). One that stands
    for a whole phrase (U+FDFA is 18 letters) stays as it is: it holds no Latin
    word, and a text full of them would grow 18 times."""
    plain = unicodedata.normalize("NFKD", char)
    return plain if len(plain) <= 4 else char


def _invisible(char: str) -> bool:
    return unicodedata.category(char) == "Cf" or char in _BLANKS


Readings = tuple[str, str]


def _readings(text: str | Readings) -> Readings:
    """As a person sees it: full-width and accented letters folded, letters
    of other alphabets that look Latin read as Latin. Invisible characters can
    split a word the rules look for ("f-ee"), or be all that parts two words,
    so it's read both ways: without them, and as spaces. Runs of spaces are
    read as one. Given readings, returns them: an ad is read once, not once
    for each rule."""
    if isinstance(text, tuple):
        return text
    folded = "".join(map(_unfold, text[:MAX_TEXT])).translate(_LOOKALIKE_CAPITALS)
    folded = folded.lower().translate(_LOOKALIKES)
    seen = [c for c in folded if unicodedata.category(c) not in ("Mn", "Me")]
    joined = "".join(c for c in seen if not _invisible(c))
    parted = "".join(" " if _invisible(c) else c for c in seen)
    return _single_spaces(joined), _single_spaces(parted)


def fee_phrases(text: str | Readings) -> list[str]:
    readings = _readings(text)
    return [label for label, pattern in FEE_PATTERNS if any(map(pattern.search, readings))]


def email_domains(text: str | Readings) -> list[str]:
    return sorted({domain for t in _readings(text) for domain in EMAIL_RE.findall(t)})


def has_phone_or_whatsapp(text: str | Readings) -> bool:
    return any(PHONE_RE.search(t) or WHATSAPP_RE.search(t) for t in _readings(text))


def is_overseas_recruitment(text: str | Readings) -> bool:
    return any(OVERSEAS_RE.search(t) and RECRUIT_RE.search(t) for t in _readings(text))


_APPLY_RE = re.compile(
    r"\b(?:apply|applications?|applicants?|cvs?|resumes?|cover letters?|curriculum vitae)\b"
)
_NOT_RE = re.compile(r"\b(?:not|never|don.?t|won.?t|cannot|can.?t)\b")
_SENTENCE_END = re.compile(r"[.!?]\s")


def applies_by_company_email(text: str | Readings) -> bool:
    """The ad says to apply to an email address, and has no personal one. Only
    the words before the address, in its own sentence, are looked at."""
    readings = _readings(text)
    if any(d in PERSONAL_EMAIL_DOMAINS for d in email_domains(readings)):
        return False
    for t in readings:
        for found in EMAIL_RE.finditer(t):
            before = _SENTENCE_END.split(t[max(0, found.start() - 200) : found.start() + 1])[-1]
            if _APPLY_RE.search(before) and not _NOT_RE.search(before):
                return True
    return False


# --- the checks ----------------------------------------------------------

BY_EMAIL = Check("apply_by_email", "Apply by email", "note", "The ad says to apply by email.")

LINK_LABELS = {
    "link_present": "Link to the job",
    "link_host": "Where the link goes",
    "domain_match": "Website matches the company",
    "domain_age": "Website age",
    "link_resolves": "Link opens",
}
TEXT_LABELS = {
    "fee_language": "Asks for money",
    "personal_email": "Company email",
    "whatsapp_only": "Ways to contact them",
    "overseas_recruiter": "Licensed agency (jobs abroad)",
}
HOST_WARNINGS = {
    "shortener": "A short link hides where it really goes. Ask for the full link.",
    "chat": "The link opens a chat (WhatsApp or Telegram), not a job ad.",
    "form": "The link is an online form, not a company or job site.",
    "ip": "The link is a bare number address, not a named website.",
}
NEA = "the National Employment Authority"


def _check(id_: str, result: Result, detail: str) -> Check:
    return Check(id_, LINK_LABELS.get(id_) or TEXT_LABELS[id_], result, detail)


def link_checks(link: Link | None, ad: Ad, lookups: Lookups, today: date) -> list[Check]:
    if link is None:
        detail = "No link given, so there's nothing to check."
        missing = (
            "There's no link to a company page or job site. Ask for one: real employers "
            "can point you to the ad."
        )
        return [_check("link_present", "warn", missing)] + [
            _check(id_, "skip", detail) for id_ in list(LINK_LABELS)[1:]
        ]
    return [
        _check("link_present", "pass", "A link was given."),
        _link_host(link, ad),
        _domain_match(link, ad),
        _domain_age(link, lookups, today),
        _link_resolves(lookups),
    ]


def relink(checks: list[dict[str, str]], url: str, company: str) -> list[dict[str, str]]:
    """A stored post's checks under today's list of platforms: what the link
    alone says, read again. What was looked up, and the ad's text, stand."""
    link = parse_link(url)
    if link is None or link.platform is None:
        return checks
    again = {"link_host", "domain_match"} | ({"domain_age"} if link.kind == "platform" else set())
    fresh = {
        c.id: c.as_dict() for c in link_checks(link, Ad(url, "", company), Lookups(), date.min)
    }
    return [fresh[c["id"]] if c.get("id") in again else c for c in checks]


def _company(ad: Ad) -> str:
    return ad.company.strip() or "the company"


def _link_host(link: Link, ad: Ad) -> Check:
    if link.kind == "platform":
        return _check("link_host", "pass", f"Hosted on {link.platform}, a site companies use.")
    if link.kind in HOST_WARNINGS:
        return _check("link_host", "warn", HOST_WARNINGS[link.kind])
    if names_match(ad.company, link.domain.split(".")[0]):
        own = f"On what looks like {_company(ad)}'s own website ({link.domain})."
        return _check("link_host", "pass", own)
    if link.platform:
        elsewhere = f"On {link.platform}'s website, but not a job page we know."
        return _check("link_host", "unknown", elsewhere)
    unknown = f"{link.domain} isn't a known job site, and we can't tell if it's {_company(ad)}'s."
    return _check("link_host", "unknown", unknown)


def _domain_match(link: Link, ad: Ad) -> Check:
    company = _company(ad)
    if not ad.company.strip():
        return _check("domain_match", "skip", "No company name given.")
    if link.kind == "platform":
        if link.slug is None:
            unnamed = f"This {link.platform} link doesn't name the company; open it to check."
            if link.platform in ANYONES:
                unnamed = (
                    f"We can't tell from a {link.platform} link whose page it is; open it to check."
                )
            return _check("domain_match", "unknown", unnamed)
        slug = "".join(_words(link.slug))
        whole = _company_forms(ad.company, first_word=False)
        if slug not in whole and slug in _company_forms(ad.company):
            # Any company could be "united"; a website's age isn't there to help.
            part = (
                f"The {link.platform} link names \u201c{link.slug}\u201d, only part of {company}'s "
                "name; open it to check."
            )
            return _check("domain_match", "unknown", part)
        if slug in whole:
            named = f"The {link.platform} link names {company}."
            return _check("domain_match", "pass", named)
        other = f"The {link.platform} link names \u201c{link.slug}\u201d, not {company}."
        return _check("domain_match", "warn", other)
    if link.kind != "site":
        return _check("domain_match", "skip", "Not a website we can match to a company.")
    if names_match(ad.company, link.domain.split(".")[0]):
        return _check("domain_match", "pass", f"{link.domain} matches {company}.")
    if link.platform:
        elsewhere = f"On {link.platform}'s website, but not a job page we know; open it to check."
        return _check("domain_match", "unknown", elsewhere)
    mismatch = (
        f"{link.domain} doesn't match {company}. Scam ads often copy a real company's name "
        "onto another website."
    )
    return _check("domain_match", "warn", mismatch)


def _domain_age(link: Link, lookups: Lookups, today: date) -> Check:
    if link.kind == "platform":
        return _check("domain_age", "pass", f"{link.platform} is a long-running hiring site.")
    if link.kind != "site":
        return _check("domain_age", "skip", "Not a website we can look up.")
    if lookups.registered_on is None:
        unknown = f"We couldn't find when {link.domain} was registered."
        return _check("domain_age", "unknown", unknown)
    age = (today - lookups.registered_on).days
    if age < NEW_DOMAIN_DAYS:
        new = (
            f"{link.domain} was registered only {max(age, 0)} days ago. New websites are "
            "common in scams."
        )
        return _check("domain_age", "warn", new)
    since = f"{link.domain} has been registered since {lookups.registered_on.year}."
    return _check("domain_age", "pass", since)


def _link_resolves(lookups: Lookups) -> Check:
    if lookups.link_held:
        held = (
            "Not opened. When an AI app asks, we open only links that are on our board. "
            "To have this one opened, check it on Kazi Hakika's own page."
        )
        return _check("link_resolves", "unknown", held)
    if lookups.link_ok is True:
        return _check("link_resolves", "pass", "The link opened.")
    if lookups.link_ok is False:
        broken = "The link didn't open. The ad may have closed, or it may not be real."
        return _check("link_resolves", "warn", broken)
    return _check("link_resolves", "unknown", "We couldn't check the link just now.")


def text_checks(ad: Ad, nea_keys: frozenset[str] | None, link: Link | None) -> list[Check]:
    if not ad.text.strip():
        return [
            _check(id_, "skip", "Paste the ad's text to run this check.") for id_ in TEXT_LABELS
        ]
    text = _readings(ad.text)
    return [
        _fees(text),
        _personal_email(text),
        _contact(text, _has_web(link)),
        _overseas(text, ad, nea_keys),
    ]


def _fees(text: Readings) -> Check:
    fees = fee_phrases(text)
    if not fees:
        return _check("fee_language", "pass", "No request for fees or deposits.")
    flagged = (
        f"Mentions {', '.join(fees)}. Real employers never charge you to apply, train or get hired."
    )
    return _check("fee_language", "flag", flagged)


def _personal_email(text: Readings) -> Check:
    domains = email_domains(text)
    personal = [d for d in domains if d in PERSONAL_EMAIL_DOMAINS]
    if personal:
        warn = (
            f"The contact uses a personal {personal[0]} address. Companies usually write "
            "from their own domain."
        )
        return _check("personal_email", "warn", warn)
    if domains:
        return _check("personal_email", "pass", "Contact emails use a company domain.")
    return _check("personal_email", "pass", "No personal email addresses in the ad.")


def _contact(text: Readings, has_web: bool) -> Check:
    if has_phone_or_whatsapp(text) and not email_domains(text) and not has_web:
        only = (
            "The only contact is a phone or WhatsApp number. Real employers also have an "
            "email address or a website."
        )
        return _check("whatsapp_only", "warn", only)
    return _check("whatsapp_only", "pass", "There's a way to reach them besides a phone number.")


NOT_ABROAD = "Not an ad recruiting for work abroad."
NOT_READ = "The link was changed, and the new ad's text wasn't read, so this wasn't checked."
NOT_AGAIN = "The post was edited, and we don't keep the ad's text, so this can't be checked again."


def recheck(
    old: list[dict[str, str]],
    before: Ad,
    now: Ad,
    facts: Lookups,
    today: date,
    keys: frozenset[str],
) -> list[dict[str, str]]:
    """The checks of an edited post. Each check that depends on what changed is
    done again; the rest stand. The ad's text is never stored: with `now.text`
    its checks run on that, and without it a new link's ad hasn't been read."""
    link, moved = parse_link(now.url or ""), now.url != before.url
    fresh = {c.id: c.as_dict() for c in link_checks(link, now, facts, today)}
    depend = set(LINK_LABELS) if moved else {"link_host", "domain_match"}
    kept = {c["id"]: c for c in old}
    out = [fresh[i] if i in depend or i not in kept else kept[i] for i in LINK_LABELS]
    if now.text.strip():
        return out + [c.as_dict() for c in text_checks(now, keys, link) + _notes(now)]
    for id_ in TEXT_LABELS:
        check = kept.get(id_) or _check(id_, "skip", NOT_AGAIN).as_dict()
        # A red flag stays until the text is read again: a new link is no way round it.
        if moved and check["result"] not in ("skip", "flag"):
            check = _check(id_, "skip", NOT_READ).as_dict()
        elif id_ == "overseas_recruiter" and now.company != before.company:
            check = _agency_again(check, now.company, keys)
        out.append(check)
    return out if moved else out + [c for c in old if c["result"] == "note"]


def _notes(ad: Ad) -> list[Check]:
    return [BY_EMAIL] if applies_by_company_email(ad.text) else []


def _has_web(link: Link | None) -> bool:
    return link is not None and link.kind in ("platform", "site")


def _agency_again(old: dict[str, str], company: str, keys: frozenset[str]) -> dict[str, str]:
    """An ad for work abroad. Whether it named an agency isn't stored, so only
    a company on the licensed list clears it, and a red flag stays one."""
    if old["result"] == "skip" or old["detail"] == NOT_ABROAD:
        return old
    if name_key(company) in keys:
        return _check(
            "overseas_recruiter", "pass", f"The agency is on {NEA}'s licensed list."
        ).as_dict()
    if old["result"] == "flag":
        return old
    return _check("overseas_recruiter", "unknown", NOT_AGAIN).as_dict()


def _overseas(text: Readings, ad: Ad, nea_keys: frozenset[str] | None) -> Check:
    if not is_overseas_recruitment(text):
        return _check("overseas_recruiter", "pass", NOT_ABROAD)
    agency = (ad.agency or ad.company).strip()
    if not agency:
        unnamed = (
            f"Recruits for work abroad but doesn't name the agency. {NEA[0].upper()}{NEA[1:]} "
            "lists licensed agencies at neaims.go.ke."
        )
        return _check("overseas_recruiter", "flag", unnamed)
    if not nea_keys:
        not_loaded = (
            f"We haven't loaded {NEA}'s licence list yet. Check the agency at neaims.go.ke "
            "before you pay or travel."
        )
        return _check("overseas_recruiter", "unknown", not_loaded)
    if name_key(agency) in nea_keys:
        return _check("overseas_recruiter", "pass", f"The agency is on {NEA}'s licensed list.")
    # Never repeat the agency's name: details are stored with board posts,
    # and the agency name is promised not to be.
    unlicensed = (
        f"The agency isn't on {NEA}'s list of licensed agencies. Unlicensed agencies "
        "recruiting for jobs abroad are a common scam."
    )
    return _check("overseas_recruiter", "flag", unlicensed)


def evaluate(
    ad: Ad, lookups: Lookups, today: date, nea_keys: frozenset[str] | None = None
) -> list[Check]:
    link = parse_link(ad.url) if ad.url else None
    return link_checks(link, ad, lookups, today) + text_checks(ad, nea_keys, link) + _notes(ad)


def verdict(results: Iterable[str]) -> Verdict:
    """Any flag: flagged. Every check passed: verified. Otherwise unverified.
    Notes don't count."""
    values = [r for r in results if r != "note"]
    if "flag" in values:
        return "flagged"
    if values and all(r == "pass" for r in values):
        return "verified"
    return "unverified"


def label_for(old: list[dict[str, str]], new: list[dict[str, str]], confirmed: bool) -> Verdict:
    """The label a post has once its checks go from old to new. What a
    moderator looked at and confirmed (the link and company unchanged) doesn't
    flag it again, while the confirmation stands."""
    label = verdict(c.get("result", "") for c in new)
    if label == "flagged" and confirmed and still_stands(old, new):
        return "unverified"
    return label


def still_stands(old: list[dict[str, str]], new: list[dict[str, str]]) -> bool:
    """Whether a moderator's confirmation covers the new checks too. Not a red
    flag or a warning they never saw, such as a link that has died since; what
    couldn't be looked up this time says nothing against it."""
    return _flags(new) <= _flags(old) and _warned(new) <= _warned(old)


def _warned(checks: list[dict[str, str]]) -> set[str]:
    return {c["id"] for c in checks if c.get("result") == "warn"}


def _flags(checks: list[dict[str, str]]) -> set[tuple[str, str]]:
    return {(c["id"], c["detail"]) for c in checks if c.get("result") == "flag"}
