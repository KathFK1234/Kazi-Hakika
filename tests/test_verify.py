"""Every verification rule, with Kenyan scam phrasings, and a labelled fixture of ads."""

import time
from datetime import date, timedelta

import pytest

from app.services import verify
from app.services.verify import Ad, Lookups, evaluate, parse_link, verdict

TODAY = date(2026, 11, 27)
OLD = Lookups(registered_on=date(2012, 5, 1), link_ok=True)


def _by_id(checks: list[verify.Check]) -> dict[str, verify.Check]:
    return {c.id: c for c in checks}


# --- links ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("url", "domain", "platform", "slug", "kind"),
    [
        ("https://www.tausi.co.ke/careers/1", "tausi.co.ke", None, None, "site"),
        ("https://careers.tausi.com/x", "tausi.com", None, None, "site"),
        ("https://boards.greenhouse.io/tausi/jobs/1", "greenhouse.io", "Greenhouse", "tausi",
         "platform"),
        ("https://job-boards.greenhouse.io/tausi/jobs/1", "greenhouse.io", "Greenhouse", "tausi",
         "platform"),
        ("https://jobs.lever.co/tausi/abc", "lever.co", "Lever", "tausi", "platform"),
        ("https://tausi.wd3.myworkdayjobs.com/en-US/x", "myworkdayjobs.com", "Workday", "tausi",
         "platform"),
        ("https://jobs.smartrecruiters.com/Tausi/1", "smartrecruiters.com", "SmartRecruiters",
         "Tausi", "platform"),
        ("https://jobs.ashbyhq.com/tausi/1", "ashbyhq.com", "Ashby", "tausi", "platform"),
        ("https://tausi.bamboohr.com/careers/1", "bamboohr.com", "BambooHR", "tausi", "platform"),
        ("https://www.linkedin.com/jobs/view/123", "linkedin.com", "LinkedIn", None, "platform"),
        ("https://www.linkedin.com/company/tausi/jobs", "linkedin.com", "LinkedIn", "tausi",
         "platform"),
        ("https://bit.ly/3abc", "bit.ly", None, None, "shortener"),
        ("https://wa.me/254700000000", "wa.me", None, None, "chat"),
        ("https://forms.gle/abc", "forms.gle", None, None, "form"),
        ("https://docs.google.com/forms/d/x", "google.com", None, None, "form"),
        ("http://203.0.113.9/jobs", "203.0.113.9", None, None, "ip"),
    ],
)  # fmt: skip
def test_parse_link(url: str, domain: str, platform: str, slug: str, kind: str) -> None:
    link = parse_link(url)
    assert link is not None
    assert (link.domain, link.platform, link.slug, link.kind) == (domain, platform, slug, kind)


@pytest.mark.parametrize("url", ["ftp://x.com/a", "javascript:alert(1)", "https://", "not a url"])
def test_parse_link_refuses_non_web_links(url: str) -> None:
    assert parse_link(url) is None


def test_linkedin_pages_other_than_jobs_are_ordinary_sites() -> None:
    link = parse_link("https://www.linkedin.com/posts/someone_hiring")
    assert link is not None and link.kind == "site"


@pytest.mark.parametrize(
    ("company", "label", "matches"),
    [
        ("Tausi Analytics Ltd", "tausi", True),
        ("Tausi Analytics Ltd", "tausianalytics", True),
        ("Kenya Commercial Bank", "kcb", True),
        ("Mawingu Technologies Kenya", "mawingu", True),
        ("Tausi Analytics", "tausi-careers", False),
        ("Tausi Analytics", "tausi-analytics", True),
        ("Tausi Analytics", "jobs-portal-ke", False),
        ("Tausi", "ta", False),
        ("Acme", "acmee", False),
        ("Kenya Commercial Bank", "kenyacommercialbank", True),
    ],
)
def test_names_match(company: str, label: str, matches: bool) -> None:
    assert verify.names_match(company, label) is matches


def test_no_link_warns_and_skips_the_link_checks() -> None:
    checks = _by_id(evaluate(Ad(None, "", "Tausi"), Lookups(), TODAY))
    assert checks["link_present"].result == "warn"
    for id_ in ("link_host", "domain_match", "domain_age", "link_resolves"):
        assert checks[id_].result == "skip"


def test_company_site_passes_every_link_check() -> None:
    checks = _by_id(evaluate(Ad("https://tausi.co.ke/jobs/1", "", "Tausi Analytics"), OLD, TODAY))
    for id_ in ("link_present", "link_host", "domain_match", "domain_age", "link_resolves"):
        assert checks[id_].result == "pass", checks[id_]


def test_look_alike_domain_does_not_match() -> None:
    checks = _by_id(evaluate(Ad("https://tausi-careers.com/a", "", "Tausi"), OLD, TODAY))
    assert checks["domain_match"].result == "warn"


def test_other_domain_warns_on_match_and_is_unknown_host() -> None:
    checks = _by_id(evaluate(Ad("https://jobs-hiring-now.com/a", "", "Tausi"), OLD, TODAY))
    assert checks["link_host"].result == "unknown"
    assert checks["domain_match"].result == "warn"


def test_ats_slug_must_match_the_company() -> None:
    good = _by_id(evaluate(Ad("https://jobs.lever.co/tausi/1", "", "Tausi"), OLD, TODAY))
    bad = _by_id(evaluate(Ad("https://jobs.lever.co/otherco/1", "", "Tausi"), OLD, TODAY))
    assert good["link_host"].result == good["domain_match"].result == "pass"
    assert bad["domain_match"].result == "warn"
    assert good["domain_age"].result == "pass"


def _match(url: str, company: str) -> str:
    return _by_id(evaluate(Ad(url, "", company), OLD, TODAY))["domain_match"].result


# The first six are on the live board.
NAMED = [
    ("https://apply.workable.com/genesis-analytics/j/D68B07C457", "Genesis Analytics"),
    ("https://palladium.csod.com/ux/ats/careersite/2/home/requisition/25866?c=palladium",
     "Palladium"),
    ("https://jobs.jobvite.com/prosperglobal/job/oPo3AfwA?__jvst=Job%20Board", "Prosper Global"),
    ("https://www.ycombinator.com/companies/mixrank/jobs/Fnwsojk-junior-software-engineer",
     "MixRank"),
    ("https://path.wd1.myworkdayjobs.com/External/job/Kenya/Developer_JR2706", "PATH"),
    ("https://job-boards.greenhouse.io/anthropic/jobs/5446014008", "Anthropic"),
    ("https://palladium.csod.com/", "Palladium Kenya"),
    ("https://genesis-analytics.workable.com/", "Genesis Analytics"),
    ("https://APPLY.workable.com/Genesis-Analytics", "Genesis Analytics"),
    ("https://jobs.eu.lever.co/tausi/1", "Tausi"),
    ("https://jobs.deel.com/klarna", "Klarna"),
    ("https://spark.teamtailor.com/jobs/1-solar-technician", "Spark"),
    ("https://7figures.na.teamtailor.com/", "7Figures"),
    ("https://holepunch.recruitee.com/o/senior-node-engineer", "Holepunch"),
    ("https://kaleidos.jobs.personio.com/job/2766441", "Kaleidos"),
    ("https://associatecareers-analysisgroup.icims.com/jobs/1/analyst/job", "Analysis Group"),
    ("https://kenyaairways.taleo.net/careersection/external/jobsearch.ftl", "Kenya Airways"),
    ("https://fusionauth.applytojob.com/apply/P0w/Engineer", "FusionAuth"),
    ("https://ats.rippling.com/rippling/jobs/c8520457", "Rippling"),
]  # fmt: skip


@pytest.mark.parametrize(("url", "company"), NAMED)
def test_a_platform_link_that_names_the_company(url: str, company: str) -> None:
    checks = evaluate(Ad(url, "Apply on this page.", company), OLD, TODAY, frozenset({"x"}))
    assert verdict(c.result for c in checks) == "verified"
    # It says what the link says, not that the employer is proven.
    assert _by_id(checks)["domain_match"].detail.endswith(f"link names {company}.")
    assert _match(url, "Safaricom") == "warn"


@pytest.mark.parametrize(
    "url",
    [
        "https://jobs.deel.com/4a9f4504-6058-403a-9cb7-5dc27b7fe85b-1789634936748/job-details/x",
        "https://apply.workable.com/",
        "https://apply.workable.com/j/ABC123",
        "https://apply.workable.com/api/v1/x",
        "https://jobs.workable.com/view/abc/analyst",
        "https://boards.greenhouse.io/embed/job_app?for=x",
        "https://jobs.lever.co/",
        "https://wd5.myworkdayjobs.com/en-US/x",
        "https://csod.com/",
        "https://www.csod.com/",
        "https://help.csod.com/",
        "https://www.greenhouse.io/blog",
        "https://www.ycombinator.com/companies/mixrank",
        "https://careers.icims.com/jobs",
        "https://acme.breezy.hr/p/865698971aa0-agent",
        "https://acme.zohorecruit.com/jobs/Careers",
        "https://egjd.fa.us6.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX/job/1",
        "https://career5.successfactors.eu/careers?company=EYHRISPRD1",
        "https://www.brightermonday.co.ke/listings/software-developer-r8pxm5",
        "https://www.fuzu.com/kenya/jobs/accountant-meru-green-earth",
        "https://www.myjobmag.co.ke/job/accounts-assistant-stratostaff",
    ],
)
def test_a_platform_link_that_names_nobody_is_unknown_and_hints_at_nothing(url: str) -> None:
    for company in ("Acme", "Careers", "Jobs", "Embed", "Help"):
        found = _by_id(evaluate(Ad(url, "", company), OLD, TODAY))["domain_match"]
        assert found.result == "unknown", company
        assert "scam" not in found.detail.lower()
        assert found.detail.endswith("open it to check.")


@pytest.mark.parametrize(
    "url",
    [
        "https://greenhouse.io.evil.com/safaricom/jobs/1",
        "https://evilgreenhouse.io/safaricom",
        "https://greenhouse-io.com/safaricom",
        "https://workable.com.evil.com/safaricom",
        "https://evil.com/apply.workable.com/safaricom",
        "https://safaricom.csod.com.evil.co.ke/",
        "https://apply.workable.com@evil.com/safaricom",
        "https://apply.xn--workble-7fg.com/safaricom",
        "https://objectstorage.us-ashburn-1.oraclecloud.com/n/x/hcmUI/CandidateExperience",
    ],
)
def test_what_only_looks_like_a_platform_is_none(url: str) -> None:
    link = parse_link(url)
    assert link is not None and link.kind == "site" and link.slug is None
    assert _match(url, "Safaricom") != "pass"


@pytest.mark.parametrize(
    "url",
    [
        "https://safaricom-careers.csod.com/",
        "https://apply.workable.com/safaricom-jobs/j/1",
        "https://careers-safaricomjobs.icims.com/jobs/1",
    ],
)
def test_a_borrowed_name_on_a_platform_warns(url: str) -> None:
    assert _match(url, "Safaricom") == "warn"


@pytest.mark.parametrize(
    ("company", "slug"),
    [
        ("United Nations", "united"),
        ("One Acre Fund", "one"),
        ("Standard Chartered", "standard"),
        ("Genesis Analytics", "genesis"),
    ],
)
def test_the_first_word_alone_is_not_enough_on_a_platform(company: str, slug: str) -> None:
    for url in (f"https://apply.workable.com/{slug}/j/1", f"https://{slug}.csod.com/"):
        assert _match(url, company) == "unknown"
    # A website's age is checked, so there it still counts.
    assert _match(f"https://{slug}.com/jobs", company) == "pass"


@pytest.mark.parametrize(
    ("company", "slug"),
    [
        ("Kenya Commercial Bank", "kcb"),
        ("Palladium Group Kenya Ltd", "palladium"),
        ("One Acre Fund", "one-acre-fund"),
    ],
)
def test_the_whole_name_its_core_or_initials_are(company: str, slug: str) -> None:
    assert _match(f"https://apply.workable.com/{slug}/j/1", company) == "pass"


@pytest.mark.parametrize(
    "url",
    [
        "https://apply.workable.com/safaricom\u0430/j/1",
        "https://apply.workable.com/safaricom%D0%B0/j/1",
        "https://apply.workable.com/s\u0430faricom/j/1",
        "https://safaricom\u0430.csod.com/",
        "https://www.linkedin.com/company/safaricom\u0430/jobs",
    ],
)
def test_a_letter_of_another_alphabet_never_passes(url: str) -> None:
    for company in ("Safaricom", "Sfaricom"):
        assert _match(url, company) == "unknown"


def test_a_slug_with_more_than_the_name_is_not_a_match() -> None:
    url = "https://job-boards.greenhouse.io/canonical_managed_posts/jobs/8375471"
    assert _match(url, "Canonical") == "warn"


def test_a_platforms_own_jobs_on_its_own_site_still_match() -> None:
    assert _match("https://www.deel.com/careers/1", "Deel") == "pass"


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.com\\@apply.workable.com/safaricom",
        "https://apply.workable.com/safaricom/../evil/j/1",
        "https://apply.workable.com/safaricom/%2E%2e/evil/j/1",
    ],
)
def test_a_link_a_browser_would_open_elsewhere_is_refused(url: str) -> None:
    assert parse_link(url) is None


def test_linkedin_job_view_cannot_be_matched() -> None:
    checks = _by_id(evaluate(Ad("https://linkedin.com/jobs/view/1", "", "Tausi"), OLD, TODAY))
    assert checks["link_host"].result == "pass"
    assert checks["domain_match"].result == "unknown"


@pytest.mark.parametrize("url", ["https://bit.ly/x", "https://wa.me/2547", "https://forms.gle/x"])
def test_shorteners_chats_and_forms_warn(url: str) -> None:
    checks = _by_id(evaluate(Ad(url, "", "Tausi"), Lookups(link_ok=True), TODAY))
    assert checks["link_host"].result == "warn"
    assert checks["domain_age"].result == "skip"


def test_domain_age() -> None:
    ad = Ad("https://tausi.co.ke/j", "", "Tausi")
    new = Lookups(registered_on=TODAY - timedelta(days=89), link_ok=True)
    edge = Lookups(registered_on=TODAY - timedelta(days=90), link_ok=True)
    assert _by_id(evaluate(ad, new, TODAY))["domain_age"].result == "warn"
    assert _by_id(evaluate(ad, edge, TODAY))["domain_age"].result == "pass"
    assert _by_id(evaluate(ad, Lookups(link_ok=True), TODAY))["domain_age"].result == "unknown"


def test_link_resolves() -> None:
    ad = Ad("https://tausi.co.ke/j", "", "Tausi")
    assert _by_id(evaluate(ad, OLD, TODAY))["link_resolves"].result == "pass"
    broken = Lookups(registered_on=OLD.registered_on, link_ok=False)
    assert _by_id(evaluate(ad, broken, TODAY))["link_resolves"].result == "warn"
    assert _by_id(evaluate(ad, Lookups(), TODAY))["link_resolves"].result == "unknown"


def test_needs_domain_lookup_only_for_ordinary_sites() -> None:
    assert verify.needs_domain_lookup(parse_link("https://tausi.co.ke/x")) == "tausi.co.ke"
    assert verify.needs_domain_lookup(parse_link("https://jobs.lever.co/t/1")) is None
    assert verify.needs_domain_lookup(None) is None


# --- text ----------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "Successful applicants will pay a registration fee of KSh 1,500.",
        "Application fee: Kshs. 500/= payable before the interview.",
        "Pay KES 2000 for medical fee at our clinic.",
        "A small processing fee applies.",
        "Send 1,000 to M-Pesa till number 543210 to book your slot.",
        "Lipa na M-Pesa paybill 400200, account: JOB.",
        "Training fees of Sh 3,500 are refundable after your first salary.",
        "Kindly pay to secure your position.",
        "A refundable deposit is required.",
        "Ada ya usajili ni shilingi 1000.",
        "Visa processing fee covered by the candidate.",
        "Interview charges apply.",
        "Please send the money to confirm.",
    ],
)
def test_fee_language_is_flagged(text: str) -> None:
    check = _by_id(evaluate(Ad(None, text, "Tausi"), Lookups(), TODAY))["fee_language"]
    assert check.result == "flag", text
    # Details name the rule, never the pasted text.
    assert text not in check.detail


@pytest.mark.parametrize(
    "text",
    [
        "Competitive salary of KSh 150,000 gross plus medical cover.",
        "We pay our interns a monthly stipend.",
        "No fees are charged at any stage of our recruitment.",
        "Apply on our careers page before 5 December.",
    ],
)
def test_ordinary_pay_talk_is_not_flagged(text: str) -> None:
    check = _by_id(evaluate(Ad(None, text, "Tausi"), Lookups(), TODAY))["fee_language"]
    assert check.result == "pass", text


def test_personal_email_warns_company_email_passes() -> None:
    gmail = _by_id(evaluate(Ad(None, "Send CVs to hr.tausi@gmail.com", "Tausi"), Lookups(), TODAY))
    own = _by_id(evaluate(Ad(None, "Send CVs to hr@tausi.co.ke", "Tausi"), Lookups(), TODAY))
    none = _by_id(evaluate(Ad(None, "Apply on the website", "Tausi"), Lookups(), TODAY))
    assert gmail["personal_email"].result == "warn"
    assert "hr.tausi" not in gmail["personal_email"].detail
    assert own["personal_email"].result == "pass"
    assert none["personal_email"].result == "pass"


@pytest.mark.parametrize(
    "text",
    [
        "Call or WhatsApp 0712 345 678 for details.",
        "Contact +254712345678",
        "WhatsApp only: 0110 123 456",
    ],
)
def test_phone_only_contact_warns(text: str) -> None:
    check = _by_id(evaluate(Ad(None, text, "Tausi"), Lookups(), TODAY))["whatsapp_only"]
    assert check.result == "warn"


def test_phone_with_email_or_company_link_is_fine() -> None:
    with_email = "WhatsApp 0712345678 or email hr@tausi.co.ke"
    assert _by_id(evaluate(Ad(None, with_email, "Tausi"), Lookups(), TODAY))[
        "whatsapp_only"
    ].result == ("pass")
    with_link = Ad("https://tausi.co.ke/j", "Questions? Call 0712345678", "Tausi")
    assert _by_id(evaluate(with_link, OLD, TODAY))["whatsapp_only"].result == "pass"


OVERSEAS = "Urgent recruitment for housemaids in Saudi Arabia. Free visa and air ticket."


def test_overseas_recruiter_not_on_the_nea_list_is_flagged() -> None:
    keys = frozenset({verify.name_key("Licensed Partners Ltd")})
    ad = Ad(None, OVERSEAS, "Gulf Dreams Agency")
    assert _by_id(evaluate(ad, Lookups(), TODAY, keys))["overseas_recruiter"].result == "flag"


def test_licensed_agency_passes_whatever_the_spelling() -> None:
    keys = frozenset({verify.name_key("Licensed Partners Limited")})
    ad = Ad(None, OVERSEAS, "Tausi", agency="licensed partners ltd.")
    assert _by_id(evaluate(ad, Lookups(), TODAY, keys))["overseas_recruiter"].result == "pass"


def test_overseas_without_the_list_loaded_is_unknown() -> None:
    ad = Ad(None, OVERSEAS, "Gulf Dreams Agency")
    assert _by_id(evaluate(ad, Lookups(), TODAY, frozenset()))["overseas_recruiter"].result == (
        "unknown"
    )


def test_local_role_is_not_an_overseas_recruitment() -> None:
    ad = Ad(None, "Backend engineer, Nairobi office, hybrid.", "Tausi")
    assert _by_id(evaluate(ad, Lookups(), TODAY))["overseas_recruiter"].result == "pass"


def test_no_text_skips_the_text_checks() -> None:
    checks = _by_id(evaluate(Ad("https://tausi.co.ke/j", "  ", "Tausi"), OLD, TODAY))
    for id_ in ("fee_language", "personal_email", "whatsapp_only", "overseas_recruiter"):
        assert checks[id_].result == "skip"


# --- verdicts and the fixture --------------------------------------------


@pytest.mark.parametrize(
    ("text", "noted"),
    [
        ("Send your CV and cover letter to hr@tausi.co.ke by Friday.", True),
        ("How to apply\nEmail careers@tausi.co.ke", True),
        ("Applications: jobs@tausi.co.ke. Questions: info@tausi.co.ke", True),
        ("Apply on our careers page. Questions: hr@tausi.co.ke", False),
        ("We do not take applications at info@tausi.co.ke", False),
        ("Write to info@tausi.co.ke for more.", False),
        ("Send your CV to tausi.jobs@gmail.com", False),
        ("Send your CV to hr@tausi.co.ke or tausi.jobs@gmail.com", False),
    ],
)
def test_applying_by_company_email_is_a_note(text: str, noted: bool) -> None:
    checks = evaluate(Ad("https://tausi.co.ke/jobs/1", text, "Tausi"), OLD, TODAY, frozenset({"x"}))
    assert [c.label for c in checks if c.result == "note"] == ["Apply by email"] * noted
    # Never the label's business: only a personal address takes "verified" away.
    label = verdict(c.result for c in checks)
    assert label == ("unverified" if "gmail" in text else "verified")
    assert label == verdict(c.result for c in checks if c.result != "note")


@pytest.mark.parametrize("results", [[], ["pass"], ["pass", "warn"], ["skip"], ["pass", "flag"]])
def test_notes_never_change_the_verdict(results: list[str]) -> None:
    assert verdict(["note", *results, "note"]) == verdict(results)


def test_companies_are_compared_as_names_are() -> None:
    key = verify.company_key
    assert key("Tausi Analytics Ltd.") == key(" TAUSI  analytics") == "tausianalytics"
    # Names nothing is left of stay apart, and are never empty.
    assert key("\u516c\u53f8") != key("\u5de5\u5382")
    assert key("The Company") == key("the  company") != ""
    assert len(key("\u0130" * 200)) <= 200


def test_verdict_rules() -> None:
    assert verdict(["pass", "pass"]) == "verified"
    assert verdict(["pass", "warn"]) == "unverified"
    assert verdict(["pass", "skip"]) == "unverified"
    assert verdict(["pass", "flag", "warn"]) == "flagged"
    assert verdict([]) == "unverified"


def test_same_input_same_checks() -> None:
    ad = Ad("https://tausi.co.ke/j", "Pay a registration fee", "Tausi")
    assert evaluate(ad, OLD, TODAY) == evaluate(ad, OLD, TODAY)


NEA = frozenset({verify.name_key("Licensed Partners Ltd")})
FIXTURE = [
    # (name, ad, lookups, expected verdict)
    ("real: company site, full text", Ad(
        "https://www.tausi.co.ke/careers/data-analyst",
        "Tausi Analytics is hiring a Data Analyst in Nairobi. Apply on our careers page. "
        "Questions: careers@tausi.co.ke. We never charge fees.", "Tausi Analytics"),
     OLD, "verified"),
    ("real: Greenhouse", Ad(
        "https://boards.greenhouse.io/mawingunetworks/jobs/4410",
        "Mawingu is hiring a Site Reliability Engineer (remote, Kenya).", "Mawingu Networks"),
     Lookups(link_ok=True), "verified"),
    ("real: licensed agency abroad", Ad(
        "https://www.licensedpartners.co.ke/jobs/12",
        "Licensed Partners is recruiting nurses for a hospital in Qatar. Visa sponsored. "
        "Email jobs@licensedpartners.co.ke.", "Licensed Partners Ltd"),
     OLD, "verified"),
    ("real but link only", Ad("https://www.tausi.co.ke/careers/1", "", "Tausi"),
     OLD, "unverified"),
    ("scam: registration fee", Ad(
        "https://tausi-jobs-portal.com/apply",
        "Tausi is recruiting 50 data clerks. Pay a registration fee of KSh 1,000 via M-Pesa "
        "till 889900 to confirm your interview.", "Tausi Analytics"),
     Lookups(registered_on=TODAY - timedelta(days=12), link_ok=True), "flagged"),
    ("scam: WhatsApp only, Gmail", Ad(
        None, "Urgent: shop attendants needed in Westlands. WhatsApp 0712 345 678 or send CV "
        "to jobs.westlands@gmail.com", "Westlands Supermarket"),
     Lookups(), "unverified"),
    ("scam: unlicensed overseas agency", Ad(
        None, "Gulf Dreams Recruitment: housemaids and drivers wanted in Dubai. Free visa and "
        "air tickets. Medical fee Sh 6,500.", "Gulf Dreams Recruitment"),
     Lookups(), "flagged"),
    ("scam: overseas, no fee, unlicensed", Ad(
        "https://gulfdreams.site/jobs", "Caregivers needed in Saudi Arabia. Agency handles "
        "visa and work permits.", "Gulf Dreams Recruitment"),
     Lookups(registered_on=TODAY - timedelta(days=30), link_ok=True), "flagged"),
    ("scam: medical fee in Kiswahili", Ad(
        None, "Nafasi za kazi! Lipa ada ya matibabu kabla ya mahojiano.", "Kazi Bora"),
     Lookups(), "flagged"),
]  # fmt: skip


@pytest.mark.parametrize(
    ("name", "ad", "lookups", "expected"), FIXTURE, ids=[f[0] for f in FIXTURE]
)
def test_fixture_ads_get_the_expected_label(
    name: str, ad: Ad, lookups: Lookups, expected: str
) -> None:
    checks = evaluate(ad, lookups, TODAY, NEA)
    assert verdict(c.result for c in checks) == expected, [
        (c.id, c.result) for c in checks if c.result != "pass"
    ]


def test_disguised_letters_are_read_as_people_see_them() -> None:
    assert verify.fee_phrases("Pay a registration f\N{ZERO WIDTH SPACE}ee today")
    assert verify.fee_phrases("registra\N{SOFT HYPHEN}tion fee")
    assert verify.email_domains(
        "Write to jobs\N{FULLWIDTH COMMERCIAL AT}gma\N{ZERO WIDTH SPACE}il.com"
    ) == ["gmail.com"]


@pytest.mark.parametrize(
    "number",
    [
        "00254712345678",
        "+254 712 345 678",
        "0712-345-678",
        "\N{FULLWIDTH DIGIT ZERO}712345678",
    ],
)
def test_phone_numbers_however_written(number: str) -> None:
    assert verify.has_phone_or_whatsapp(f"Call {number} only")
    assert not verify.has_phone_or_whatsapp("Ref 9900254712345678, 1200712345678")


def test_a_host_longer_than_any_name_is_refused() -> None:
    assert parse_link(f"https://{'a' * 253}/") is not None
    assert parse_link(f"https://{'a' * 254}/") is None
    assert parse_link(f"https://{'a' * 250}.co.ke/") is None


@pytest.mark.parametrize(
    "invisible",
    ["ZERO WIDTH SPACE", "COMBINING GRAPHEME JOINER", "HANGUL FILLER", "VARIATION SELECTOR-16"],
)
def test_invisible_characters_inside_words(invisible: str) -> None:
    import unicodedata

    hidden = unicodedata.lookup(invisible)
    assert verify.fee_phrases(f"Pay a registration f{hidden}ee today")
    assert "gmail.com" in verify.email_domains(f"jobs@gma{hidden}il.com")


def test_invisible_characters_between_words() -> None:
    gap = "\N{ZERO WIDTH SPACE}"
    assert "gmail.com" in verify.email_domains(f"jobs@gmail.com{gap}Apply now")
    assert verify.fee_phrases(f"registration{gap}fee")
    assert verify.is_overseas_recruitment(f"Jobs in{gap}Qatar, visa provided")


@pytest.mark.parametrize(
    "text",
    [
        "Pay  a \t small   registration \n\n fee",
        "Send it to till" + " " * 300 + "123456",
        "Lipa\u00a0\u00a0na   M-Pesa",
    ],
)
def test_runs_of_spaces_hide_nothing(text: str) -> None:
    assert verify.fee_phrases(text)


def test_a_line_break_still_parts_two_sentences() -> None:
    assert not verify.fee_phrases("Salary: KSh 80,000 net  \n  No deposit")


def test_every_address_in_a_row_is_found() -> None:
    text = "jobs@acme.co.ke_hr@gmail.com,x@b.example"
    assert verify.email_domains(text) == ["acme.co.ke", "b.example", "gmail.com"]


@pytest.mark.parametrize(
    "text",
    [
        ("till" + " " * 300) * 33,
        "till" + " " * 9_996,
        "paybill" + "\u200b" * 9_993,
        "pay a" + "\n" * 9_995,
        "a" * 10_000,
        "1-" * 5_000,
        "a@" * 5_000,
        "a@" + "a." * 4_999,
        "\ufdfa" * 10_000,
    ],
    ids=lambda text: ascii(text[:8]),
)
def test_no_text_keeps_the_server_busy(text: str) -> None:
    """The rules hold up every other request while they run, so the time they
    take must grow with the text, not with its square or worse."""
    started = time.perf_counter()
    evaluate(Ad(url=None, text=text, company="Acme"), Lookups(), TODAY)
    assert time.perf_counter() - started < 2


@pytest.mark.parametrize(
    "text", ["R\u00e9gistrati\u00f4n fee", "Certi\ufb01cate fee", "\uff30ay to"]
)
def test_accents_and_joined_letters_read_as_plain_ones(text: str) -> None:
    assert verify.fee_phrases(text)


def test_a_character_for_a_whole_phrase_does_not_grow_the_text() -> None:
    joined, parted = verify._readings("\ufdfa" * 100)
    assert len(joined) == len(parted) == 100
