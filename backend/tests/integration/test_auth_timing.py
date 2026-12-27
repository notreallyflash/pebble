"""Timing of the enumeration-sensitive paths against the real local stack (T3 B3, §6.6).

Two views, with production Argon2id parameters, the real database through PgBouncer, a fresh
address per sample and no artificial delay in the code under test:

* **Service level** (accepting the request, then processing it as the worker does): the raw
  cost difference, account-dependent transaction included. It is recorded, not hidden; only
  loose bounds are asserted, catching gross regressions.
* **Over HTTP** (a real uvicorn server, what a client can observe): registration, reset
  request, verification resend and sign-in. The response time must not depend on the account.

How a comparison is measured
----------------------------
* Every address, account and HTTP request exists before the first timed request: no path has
  database work immediately before its samples that another path does not have.
* One HTTP client and connection serve all samples. Its set-up, and the warm-up requests, are
  outside the measurement; only sending a request and reading its response is timed.
* Samples are taken in rounds: each round measures every path once, in random order, so slow
  drift (other programs, memory pressure) affects all paths alike. The seed is printed;
  ``TIMING_SEED=<n>`` repeats the same order (the timings themselves naturally vary).

How a comparison is judged
--------------------------
The statistic is P(slower): the probability that a random sample of one path is slower than
a random sample of the reference path (0.5: indistinguishable). It uses ranks only, so one
very slow response cannot dominate it. An estimate from a sample is uncertain, so the verdict
uses its 95% confidence interval and a *provisional* parity band of 0.35 to 0.65:

* **PASS**: the whole interval is inside the band. This is an equivalence test: the data rule
  out a difference larger than the band allows. Finding "no significant difference" would not
  be enough, because too few samples always find none.
* **FAIL**: the whole interval is outside the band: a difference larger than allowed is
  confirmed (each comparison has at most about a 2.5% chance of this when the true value is
  exactly on the edge of the band).
* **INCONCLUSIVE**: the interval crosses an edge of the band. The data neither rule out nor
  confirm a leak: it is not a pass and not a confirmed leak. Repeat on a quieter machine or
  with more samples.

pytest has no third outcome, so an INCONCLUSIVE test also ends as failed (a skip would let an
unproven result look green), but its message says INCONCLUSIVE. A test passes only if every
comparison in it passes, so several comparisons never make passing easier.

A PASS bounds the difference for these paths on this machine; it does not prove it is zero.
The delayed-path control shows that the detector works: it must find a delay that the test
harness itself adds. It never changes application code.

Run with ``-rP --tb=short`` rather than ``-s``: pytest then shows the statistics from captured
output, which the integration suite's redaction covers. Nothing here prints an address,
password, hash, token or identifier, and unexpected errors are reported by class only.
"""

from __future__ import annotations

import asyncio
import math
import os
import random
import secrets
import socket
import statistics
import threading
import time
import traceback
import uuid
from bisect import bisect_left, bisect_right
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Final, Literal, NoReturn, cast

import httpx
import pytest
import uvicorn
from sqlalchemy import Engine, text

from app.auth.intake import accept_email_request
from app.auth.intake_worker import error_class
from app.auth.passwords import PasswordHasher
from app.auth.rate_limit import ACTION_LIMITS, Action, Limit
from app.auth.registration import accept_registration
from app.auth.runtime import AuthRuntime
from app.db.engine import create_runtime_engine
from app.main import create_app
from tests.auth_support import PASSWORD, unique_email
from tests.b3_support import cleanup, new_ip, process_requests
from tests.settings_support import make_settings

# Measured samples per path. With 200 and no real difference the 95% interval is about
# 0.44 to 0.56, well inside the band; with 100 (about 0.42 to 0.58) roughly one comparison
# in ten would be inconclusive by chance alone.
HTTP_SAMPLES: Final = 200
SERVICE_SAMPLES: Final = 100
WARMUP: Final = 20  # unmeasured requests per path: pools, plans, caches, Argon2 memory

BAND_LOW: Final = 0.35
BAND_HIGH: Final = 0.65
Z_95: Final = 1.959964

WRONG_PASSWORD: Final = "correct horse battery stapel"  # noqa: S105 - as long as PASSWORD
CONTROL_HEADER: Final = "x-pebble-test-delay"
CONTROL_DELAY_SECONDS: Final = 0.025
HTTP_IP: Final = "127.0.0.1"

Samples = dict[str, list[float]]
Verdict = Literal["PASS", "FAIL", "INCONCLUSIVE"]


# ------------------------------------------------------------------------- safe output


class _Private(list[str]):
    """Addresses: a list whose ``repr`` (what a traceback shows) is only its length."""

    def __repr__(self) -> str:
        return f"<{len(self)} test values>"


def _fail(message: str) -> NoReturn:
    """Fail with exactly this message: no traceback, no introspected values, no cause."""
    raise pytest.fail.Exception(message, pytrace=False) from None


@contextmanager
def _sanitized(what: str) -> Iterator[None]:
    """Report an unexpected error by class (and SQLSTATE) and line only. Driver and assertion
    messages can hold addresses, hashes and rate-limit digests."""
    try:
        yield
    except Exception as error:
        lines = [
            frame.lineno
            for frame in traceback.extract_tb(error.__traceback__)
            if os.path.basename(frame.filename) == os.path.basename(__file__)
        ]
        _fail(f"{what}: unexpected {error_class(error)} (test_auth_timing.py lines {lines})")


# -------------------------------------------------------------------------- statistics


@dataclass(frozen=True, slots=True)
class Estimate:
    """P(slower) with its 95% confidence interval."""

    value: float
    low: float
    high: float

    @property
    def verdict(self) -> Verdict:
        if self.low >= BAND_LOW and self.high <= BAND_HIGH:
            return "PASS"
        if self.high < BAND_LOW or self.low > BAND_HIGH:
            return "FAIL"
        return "INCONCLUSIVE"

    def __str__(self) -> str:
        return f"{self.value:.3f} [95% CI {self.low:.3f}-{self.high:.3f}]"


def _inverse_logit(x: float) -> float:
    return 1 / (1 + math.exp(-x)) if x >= 0 else math.exp(x) / (1 + math.exp(x))


def _p_slower(a: list[float], b: list[float]) -> Estimate:
    """P(a sample of ``a`` is slower than one of ``b``), ties counting half.

    The interval is DeLong's (the standard one for this statistic), computed on the logit
    scale so that it stays between 0 and 1. It treats samples as independent; the samples of
    one round share their conditions, which if anything makes the interval too wide.
    """

    def share_below(value: float, ordered: list[float]) -> float:
        return (bisect_left(ordered, value) + bisect_right(ordered, value)) / (2 * len(ordered))

    sorted_a, sorted_b = sorted(a), sorted(b)
    over_b = [share_below(x, sorted_b) for x in a]
    over_a = [share_below(y, sorted_a) for y in b]
    value = statistics.fmean(over_b)
    variance = statistics.variance(over_b) / len(a) + statistics.variance(over_a) / len(b)
    if variance <= 0 or not 0 < value < 1:
        # Complete separation: no variance to estimate; the "rule of three" bound instead.
        margin = 3 / min(len(a), len(b))
        return Estimate(value, max(0.0, value - margin), min(1.0, value + margin))
    logit = math.log(value / (1 - value))
    spread = Z_95 * math.sqrt(variance) / (value * (1 - value))
    return Estimate(value, _inverse_logit(logit - spread), _inverse_logit(logit + spread))


def _compare(samples: Samples, reference: str) -> dict[str, Estimate]:
    return {
        name: _p_slower(values, samples[reference])
        for name, values in samples.items()
        if name != reference
    }


@dataclass(frozen=True, slots=True)
class Plan:
    """The random order of one test: rounds in which every path appears once."""

    seed: int

    @classmethod
    def new(cls) -> Plan:
        return cls(int(os.environ.get("TIMING_SEED") or secrets.randbelow(2**32)))

    def order(self, names: list[str], rounds: int) -> list[str]:
        rng = random.Random(self.seed)  # noqa: S311 - an order, not a secret
        order: list[str] = []
        for _ in range(rounds):
            turn = list(names)
            rng.shuffle(turn)
            order += turn
        return order


def _report(title: str, samples: Samples, reference: str, plan: Plan, *, judged: bool) -> None:
    """Print path names and numbers only."""
    print(f"\n{title} (seed {plan.seed})")
    estimates = _compare(samples, reference)
    for name, values in samples.items():
        ordered = sorted(values)
        line = (
            f"  {name:<18} n={len(ordered)} median={statistics.median(ordered) * 1000:.1f} ms"
            f" p90={ordered[int(0.9 * (len(ordered) - 1))] * 1000:.1f} ms"
            f" min={ordered[0] * 1000:.1f} max={ordered[-1] * 1000:.1f}"
        )
        if name in estimates:
            line += f" P(slower than {reference})={estimates[name]}"
            if judged:
                line += f" {estimates[name].verdict}"
        print(line)


def _require_parity(title: str, samples: Samples, reference: str, plan: Plan) -> None:
    estimates = _compare(samples, reference)
    verdicts = {estimate.verdict for estimate in estimates.values()}
    if verdicts == {"PASS"}:
        return
    details = "; ".join(
        f"{name} vs {reference}: {estimate} {estimate.verdict}"
        for name, estimate in estimates.items()
    )
    if "FAIL" in verdicts:
        headline = "FAIL - a timing difference outside the parity band is confirmed"
    else:
        headline = (
            "INCONCLUSIVE - not a confirmed timing leak, and parity is not shown either;"
            " repeat on a quieter machine"
        )
    _fail(f"{title}: {headline} (band {BAND_LOW}-{BAND_HIGH}, seed {plan.seed}): {details}")


# ------------------------------------------------------------------------- preparation


@dataclass(frozen=True, slots=True)
class Case:
    """One measured path: the account state of its addresses, and what it submits."""

    account: bool = False
    verified: bool = True
    status: str = "active"
    credential: bool = False  # a production-strength Argon2id hash of PASSWORD
    notified: bool = False  # an "account exists" email was queued recently
    password: str = field(default=PASSWORD, repr=False)
    expected_status: int = 202
    delayed: bool = False  # control only: the harness delays the request


_INSERT_ACCOUNTS: Final = text(
    "INSERT INTO app_auth.accounts (id, email, status, email_verified_at)"
    " SELECT u.id, CAST(u.email AS public.citext), u.status,"
    " CASE WHEN u.verified THEN pg_catalog.now() END"
    " FROM unnest(CAST(:ids AS uuid[]), CAST(:emails AS text[]), CAST(:statuses AS text[]),"
    " CAST(:verified AS boolean[])) AS u(id, email, status, verified)"
)
_INSERT_CREDENTIALS: Final = text(
    "INSERT INTO app_auth.password_credentials (account_id, password_hash)"
    " SELECT u.id, CAST(:hash AS text) FROM unnest(CAST(:ids AS uuid[])) AS u(id)"
)
_INSERT_NOTICES: Final = text(
    "INSERT INTO app_auth.email_outbox (id, account_id, template)"
    " SELECT u.id, u.account_id, 'account_exists'"
    " FROM unnest(CAST(:ids AS uuid[]), CAST(:accounts AS uuid[])) AS u(id, account_id)"
)


def _prepare(
    b3_db: Engine, cases: dict[str, Case], count: int, emails: _Private, plan: Plan
) -> dict[str, _Private]:
    """``count`` addresses per path, with their accounts, before anything is timed. The
    accounts of all paths are inserted in mixed order, so no path's rows sit together.
    Credentials share one hash: what a verification costs depends only on its parameters."""
    addresses = {name: _Private(unique_email("timing") for _ in range(count)) for name in cases}
    for prepared in addresses.values():
        emails.extend(prepared)  # registered for cleanup before any row exists
    rows = [
        (uuid.uuid4(), email, case)
        for name, case in cases.items()
        if case.account
        for email in addresses[name]
    ]
    random.Random(plan.seed).shuffle(rows)  # noqa: S311 - an order, not a secret
    with_credential = [account_id for account_id, _, case in rows if case.credential]
    notified = [account_id for account_id, _, case in rows if case.notified]
    password_hash = PasswordHasher().hash(PASSWORD) if with_credential else None
    with b3_db.begin() as connection:
        if rows:
            connection.execute(
                _INSERT_ACCOUNTS,
                {
                    "ids": [account_id for account_id, _, _ in rows],
                    "emails": [email for _, email, _ in rows],
                    "statuses": [case.status for _, _, case in rows],
                    "verified": [case.verified for _, _, case in rows],
                },
            )
        if with_credential:
            connection.execute(_INSERT_CREDENTIALS, {"ids": with_credential, "hash": password_hash})
        if notified:
            connection.execute(
                _INSERT_NOTICES,
                {"ids": [uuid.uuid4() for _ in notified], "accounts": notified},
            )
    return addresses


# ----------------------------------------------------------------------- service level


@pytest.fixture
def timing(app_database_url: str, b3_db: Engine) -> Iterator[dict[str, Any]]:
    engine = create_runtime_engine(
        app_database_url, pool_size=2, pool_timeout=5, connect_timeout=10
    )
    runtime = AuthRuntime.from_settings(make_settings(app_database_url), hasher=PasswordHasher())
    state: dict[str, Any] = {
        "engine": engine,
        "runtime": runtime,
        "emails": _Private(),
        "ips": _Private(),
    }
    try:
        yield state
    finally:
        try:
            with _sanitized("cleanup"):
                # Separately: no action here counts email and IP together, and the helper
                # would otherwise build a digest for every email with every IP.
                cleanup(b3_db, runtime.rate_limit_key, list(state["emails"]), [])
                cleanup(b3_db, runtime.rate_limit_key, [], list(state["ips"]))
        finally:
            engine.dispose()


def _service_level(
    state: dict[str, Any], b3_db: Engine, cases: dict[str, Case], plan: Plan, *, register: bool
) -> Samples:
    """Time accepting one request and processing it, as the route and the worker do."""
    engine, runtime = state["engine"], state["runtime"]
    addresses = _prepare(b3_db, cases, WARMUP + SERVICE_SAMPLES, state["emails"], plan)
    queues = {name: iter(prepared) for name, prepared in addresses.items()}
    samples: Samples = {name: [] for name in cases}
    for index, name in enumerate(plan.order(list(cases), WARMUP + SERVICE_SAMPLES)):
        email, ip = next(queues[name]), new_ip()
        state["ips"].append(ip)
        started = time.perf_counter()
        if register:
            request_id: uuid.UUID | None = accept_registration(engine, runtime, email=email, ip=ip)
        else:
            request_id = accept_email_request(engine, runtime, "password_reset", email=email, ip=ip)
        ids = [] if request_id is None else [request_id]
        completed = process_requests(engine, runtime.email_token_key, ids).completed
        elapsed = time.perf_counter() - started
        if completed != 1:
            _fail(f"path {name}: a stored request was not processed")
        if index >= WARMUP * len(cases):
            samples[name].append(elapsed)
    return samples


REGISTRATION_CASES: Final = {
    "new": Case(),
    "pending": Case(account=True, verified=False),
    "existing": Case(account=True),
    "existing_disabled": Case(account=True, status="disabled"),
    "recently_notified": Case(account=True, notified=True),
}


def test_registration_paths_cost_about_the_same(timing: dict[str, Any], b3_db: Engine) -> None:
    plan = Plan.new()
    with _sanitized("registration, service level"):
        samples = _service_level(timing, b3_db, REGISTRATION_CASES, plan, register=True)
    _report("registration, both steps (service level)", samples, "new", plan, judged=False)
    medians = {name: statistics.median(values) for name, values in samples.items()}
    # No Argon2 on any path. They differ by a few writes, which only the worker does (see
    # the HTTP test below). Bounded here, not equal.
    for name, median in medians.items():
        if abs(median - medians["new"]) >= 0.050:
            _fail(f"registration path {name}: median differs from 'new' by 50 ms or more")


def test_reset_request_paths_cost_about_the_same(timing: dict[str, Any], b3_db: Engine) -> None:
    plan = Plan.new()
    cases = {"known": Case(account=True), "unknown": Case()}
    with _sanitized("reset request, service level"):
        samples = _service_level(timing, b3_db, cases, plan, register=False)
    _report("reset request, both steps (service level)", samples, "unknown", plan, judged=False)
    known, unknown = (statistics.median(samples[name]) for name in ("known", "unknown"))
    # No Argon2 on either path; the known path does a few more writes, which only the
    # worker does (see the HTTP test below). Bounded here, not equal.
    if known - unknown >= 0.050:
        _fail("reset request: the known path's median is 50 ms or more slower")


# ------------------------------------------------------------- as a client sees it


class _DelayControl:
    """TEST-ONLY wrapper around the application: delays requests marked by the control test.
    It lives in this file and wraps the app only here; the application knows nothing of it."""

    def __init__(self, app: Any) -> None:
        self._app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] == "http" and (CONTROL_HEADER.encode(), b"1") in scope["headers"]:
            await asyncio.sleep(CONTROL_DELAY_SECONDS)
        await self._app(scope, receive, send)


@contextmanager
def _served(app: Any) -> Iterator[str]:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind((HTTP_IP, 0))
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_config=None, access_log=False))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 15
        while not server.started:
            if time.monotonic() >= deadline or not thread.is_alive():
                _fail("uvicorn did not start")
            time.sleep(0.02)
        yield f"http://{HTTP_IP}:{port}"
    finally:
        server.should_exit = True
        thread.join(15)
        sock.close()


def _lift_ip_limit(monkeypatch: pytest.MonkeyPatch, action: Action) -> None:
    """Every request comes from 127.0.0.1: lift only the per-IP limit for a measurement."""
    limits = tuple(
        Limit(limit.subject_kind, 10_000, limit.window_seconds)
        if limit.subject_kind == "ip"
        else limit
        for limit in ACTION_LIMITS[action]
    )
    monkeypatch.setitem(cast(dict[str, Any], ACTION_LIMITS), action, limits)


@contextmanager
def _http_test(app_database_url: str, b3_db: Engine, what: str) -> Iterator[_Private]:
    """The addresses a test uses. Their rows are deleted afterwards, whatever happened."""
    emails = _Private()
    key = AuthRuntime.from_settings(make_settings(app_database_url)).rate_limit_key
    with _sanitized(what):
        try:
            yield emails
        finally:
            cleanup(b3_db, key, list(emails), [HTTP_IP])


def _over_http(
    app_database_url: str,
    route: str,
    cases: dict[str, Case],
    addresses: dict[str, _Private],
    plan: Plan,
    *,
    with_password: bool,
    control: bool = False,
) -> Samples:
    """The response times of already prepared addresses, one request each."""
    app: Any = create_app(make_settings(app_database_url))
    if control:
        app = _DelayControl(app)
    samples: Samples = {name: [] for name in cases}
    statuses: dict[str, Counter[int]] = {name: Counter() for name in cases}
    with (
        _served(app) as base,
        # One connection for every request; no proxy or netrc from the environment.
        httpx.Client(base_url=base, trust_env=False, timeout=30) as client,
    ):
        queues: dict[str, Iterator[httpx.Request]] = {}
        for name, case in cases.items():
            headers = {CONTROL_HEADER: "1" if case.delayed else "0"} if control else {}
            secret = {"password": case.password} if with_password else {}
            queues[name] = iter(
                [
                    client.build_request(
                        "POST", route, json={"email": email, **secret}, headers=headers
                    )
                    for email in addresses[name]
                ]
            )
        order = plan.order(list(cases), WARMUP + HTTP_SAMPLES)
        for index, name in enumerate(order):
            request = next(queues[name])
            started = time.perf_counter()
            response = client.send(request)  # reads the whole response
            elapsed = time.perf_counter() - started
            statuses[name][response.status_code] += 1
            if index >= WARMUP * len(cases):
                samples[name].append(elapsed)
    # What the responses say is checked apart from how long they took.
    for name, case in cases.items():
        if set(statuses[name]) != {case.expected_status}:
            _fail(f"{route}, path {name}: unexpected statuses {sorted(statuses[name])}")
    return samples


def _process_stored(app_database_url: str, b3_db: Engine, emails: _Private) -> None:
    """Process, as the worker would (it is off in tests), the stored request of each address.
    The table only holds pending requests; they are found by address, processed by ID."""
    with b3_db.begin() as connection:
        ids = list(
            connection.execute(
                text(
                    "SELECT id FROM app_auth.auth_requests"
                    " WHERE email = ANY(CAST(:e AS public.citext[]))"
                ),
                {"e": list(emails)},
            ).scalars()
        )
    stored, expected = len(ids), len(emails)
    if stored != expected:
        _fail(f"{stored} stored requests for {expected} accepted ones")
    key = AuthRuntime.from_settings(make_settings(app_database_url)).email_token_key
    engine = create_runtime_engine(
        app_database_url, pool_size=1, pool_timeout=10, connect_timeout=10
    )
    try:
        completed = process_requests(engine, key, ids).completed
    finally:
        engine.dispose()
    if completed != expected:
        _fail(f"{completed} of {expected} stored requests were processed")


def _require_outcomes(
    b3_db: Engine, addresses: dict[str, _Private], expected: dict[str, list[str] | None]
) -> None:
    """Each path's addresses got exactly these emails queued (None: there is no account)."""
    found: dict[str, list[str]] = {}
    with b3_db.begin() as connection:
        for row in connection.execute(
            text(
                "SELECT a.email::text AS email, o.template FROM app_auth.accounts AS a"
                " LEFT JOIN app_auth.email_outbox AS o ON o.account_id = a.id"
                " WHERE a.email = ANY(CAST(:e AS public.citext[]))"
            ),
            {"e": [email for prepared in addresses.values() for email in prepared]},
        ):
            found.setdefault(row.email, [])
            if row.template is not None:
                found[row.email].append(row.template)
    for name, templates in expected.items():
        wrong = sum(found.get(email) != templates for email in addresses[name])
        if wrong:
            _fail(f"path {name}: {wrong} addresses had an unexpected processing outcome")


def test_registration_responses_do_not_depend_on_the_account(
    app_database_url: str, b3_db: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    _lift_ip_limit(monkeypatch, "registration")
    route, plan = "/v1/auth/registrations", Plan.new()
    with _http_test(app_database_url, b3_db, route) as emails:
        addresses = _prepare(b3_db, REGISTRATION_CASES, WARMUP + HTTP_SAMPLES, emails, plan)
        samples = _over_http(
            app_database_url, route, REGISTRATION_CASES, addresses, plan, with_password=False
        )
        # Before the checks below, so that a failing check does not lose the statistics.
        _report(f"{route} over HTTP", samples, "new", plan, judged=True)
        _process_stored(app_database_url, b3_db, emails)
        _require_outcomes(
            b3_db,
            addresses,
            {
                "new": ["verify_email"],
                "pending": ["verify_email"],
                "existing": ["account_exists"],
                "existing_disabled": [],
                "recently_notified": ["account_exists"],
            },
        )
        _require_parity(route, samples, "new", plan)


@pytest.mark.parametrize(
    ("route", "action", "known_verified", "template"),
    [
        ("/v1/auth/password-resets", "password_reset_request", True, "reset_password"),
        ("/v1/auth/email-verifications/resend", "verification_resend", False, "verify_email"),
    ],
    ids=["password-reset", "verification-resend"],
)
def test_reset_and_resend_responses_do_not_depend_on_the_account(
    app_database_url: str,
    b3_db: Engine,
    monkeypatch: pytest.MonkeyPatch,
    route: str,
    action: Action,
    known_verified: bool,
    template: str,
) -> None:
    _lift_ip_limit(monkeypatch, action)
    plan = Plan.new()
    cases = {"known": Case(account=True, verified=known_verified), "unknown": Case()}
    with _http_test(app_database_url, b3_db, route) as emails:
        addresses = _prepare(b3_db, cases, WARMUP + HTTP_SAMPLES, emails, plan)
        samples = _over_http(app_database_url, route, cases, addresses, plan, with_password=False)
        _report(f"{route} over HTTP", samples, "unknown", plan, judged=True)
        _process_stored(app_database_url, b3_db, emails)
        _require_outcomes(b3_db, addresses, {"known": [template], "unknown": None})
        _require_parity(route, samples, "unknown", plan)


# The Android route: the Web route runs the same sign-in after its Origin check, and no path
# here signs in, so neither creates a session.
SIGN_IN_ROUTE: Final = "/v1/auth/android/sign-in"


def test_sign_in_responses_do_not_depend_on_the_account(
    app_database_url: str, b3_db: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every refusal costs one Argon2id verification. ``pending`` has no credential yet.
    ``unverified`` (a credential from before registration became email-only) and ``disabled``
    submit the correct password: the paths that get furthest before the same generic ``401``
    (§6.1)."""
    _lift_ip_limit(monkeypatch, "sign_in")
    plan = Plan.new()
    cases = {
        "missing": Case(expected_status=401),
        "pending": Case(account=True, verified=False, expected_status=401),
        "wrong_password": Case(
            account=True, credential=True, password=WRONG_PASSWORD, expected_status=401
        ),
        "disabled": Case(account=True, credential=True, status="disabled", expected_status=401),
        "unverified": Case(account=True, credential=True, verified=False, expected_status=401),
    }
    with _http_test(app_database_url, b3_db, SIGN_IN_ROUTE) as emails:
        addresses = _prepare(b3_db, cases, WARMUP + HTTP_SAMPLES, emails, plan)
        samples = _over_http(
            app_database_url, SIGN_IN_ROUTE, cases, addresses, plan, with_password=True
        )
        _report(f"{SIGN_IN_ROUTE} over HTTP", samples, "missing", plan, judged=True)
        _require_parity(SIGN_IN_ROUTE, samples, "missing", plan)


@pytest.mark.parametrize(
    ("route", "action", "status"),
    [
        ("/v1/auth/password-resets", "password_reset_request", 202),
        (SIGN_IN_ROUTE, "sign_in", 401),
    ],
    ids=["without-argon2", "with-argon2"],
)
def test_the_detector_finds_a_deliberate_delay(
    app_database_url: str,
    b3_db: Engine,
    monkeypatch: pytest.MonkeyPatch,
    route: str,
    action: Action,
    status: int,
) -> None:
    """Control: three paths of unknown addresses doing identical work, one of them delayed by
    the harness. The delayed one must be judged FAIL, or the parity results of this run mean
    nothing. The undelayed one must not be (it may be INCONCLUSIVE on a noisy machine)."""
    _lift_ip_limit(monkeypatch, action)
    plan, what = Plan.new(), f"control, {route}"
    cases = {
        "reference": Case(expected_status=status),
        "identical": Case(expected_status=status),
        "delayed": Case(expected_status=status, delayed=True),
    }
    with _http_test(app_database_url, b3_db, what) as emails:
        addresses = _prepare(b3_db, cases, WARMUP + HTTP_SAMPLES, emails, plan)
        samples = _over_http(
            app_database_url,
            route,
            cases,
            addresses,
            plan,
            with_password=action == "sign_in",
            control=True,
        )
        _report(
            f"{what} (a FAIL of 'delayed' is expected)", samples, "reference", plan, judged=True
        )
        estimates = _compare(samples, "reference")
        delayed, identical = estimates["delayed"], estimates["identical"]
        if delayed.low <= BAND_HIGH:  # must be FAIL, in the slower direction
            _fail(f"{what}: the deliberate delay was not detected: {delayed}")
        if identical.verdict == "FAIL":
            _fail(f"{what}: identical paths were judged different: {identical}")
