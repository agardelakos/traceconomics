"""What every source adapter shares: a polite HTTP client and the run context.

Polite fetching means: one request at a time, a pause between requests, a
User-Agent that names the project, retries with growing waits, and respect
for each host's robots.txt, wherever a redirect leads.

Limits, so a broken or hostile server can't fill the disk or hold the run: a download stops at a
size limit and a total deadline, and a redirect may not go from https to http.
"""

from __future__ import annotations

import email.message
import os
import time
import urllib.error
import urllib.request
import urllib.robotparser
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urlsplit

from traceconomics.archive.store import Archive, StoreResult, sha256_text, utc_now

# Headers worth keeping in a manifest; the rest is noise.
KEPT_HEADERS = ("content-type", "content-length", "content-disposition", "last-modified", "etag", "date")

# The largest download allowed. Basis (2026-11-29): the largest file ever archived is 63.5 MB
# (Eurostat's full HICP file), so this leaves room to grow sixteenfold while a runaway response
# stops long before the disk fills.
MAX_DOWNLOAD = 1 << 30
# The longest one download may take, however steadily the bytes arrive (the socket timeout only
# catches a server that goes silent). An assumption: the largest file seen still arrives at
# 35 KB/s in this time, slower than any source has been.
DEADLINE_SECONDS = 1800.0
# Where a publisher sends every request while its servers are down. The page answers 200 with a
# notice, so without this list it would be read as the file asked for, in an unknown format.
# The European Commission's page: seen on 2026-12-28, in place of DG EMPL's whole API.
OUTAGE_HOSTS = frozenset({"sorry.ec.europa.eu"})


class FetchError(Exception):
    """A download that failed after its retries, or that the host's robots.txt doesn't allow."""


class Unavailable(FetchError):
    """A download that failed because the publisher's server is down or can't be reached.

    It says nothing about the file: a missing file (4xx) or a refused download is a plain FetchError.
    """


class _OutagePage(Exception):
    """A redirect to a publisher's outage page: retried, like a server error."""


class _Refused(Exception):
    """A download that must not be retried: over a limit, or redirected where it may not go."""


@dataclass(frozen=True)
class Response:
    """One completed download: the URL asked for, the status, the headers worth keeping and when it ended.

    `final_url` is where a redirect led, if anywhere: the address the bytes really came from.
    """

    url: str
    status: int
    headers: dict[str, str]
    retrieved_at: datetime
    final_url: str | None = None

    @property
    def filename(self) -> str | None:
        """File name from Content-Disposition, if the server sent one."""
        cd = self.headers.get("content-disposition")
        if not cd:
            return None
        msg = email.message.Message()
        msg["content-disposition"] = cd
        name = msg.get_filename()
        return os.path.basename(name) if name else None  # noqa: PTH119  a name the server sent: basename's rule ("a/" gives ""), not Path.name's

    def manifest(self) -> dict:
        """The status and headers, as kept in a snapshot's manifest, and where a redirect led, if it did."""
        out = {"status": self.status, "headers": self.headers}
        if self.final_url:
            out["final_url"] = self.final_url
        return out


class _Redirects(urllib.request.HTTPRedirectHandler):
    """Follows a redirect only to where the client may go: never https to http, and robots.txt asked first."""

    def __init__(self, client: HttpClient):
        self.client = client

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        """The request for the redirect's target (urllib has already made `newurl` absolute).

        Raises `_Refused`, or `_OutagePage` if the target is a publisher's outage page.
        """
        old, new = urlsplit(req.full_url), urlsplit(newurl)
        if old.scheme == "https" and new.scheme != "https":
            raise _Refused(f"redirected from https to {new.scheme}: {newurl}")
        if new.hostname in OUTAGE_HOSTS:
            raise _OutagePage(f"the publisher's server is unavailable (redirected to its outage page, {newurl})")
        try:
            self.client._check_robots(newurl)
        except FetchError as exc:
            raise _Refused(f"redirected to {newurl}: {exc}") from exc
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class HttpClient:
    """A polite HTTP client: one request at a time, a pause between them, retries, robots.txt respected."""

    def __init__(
        self,
        user_agent: str,
        pause_seconds: float = 2.0,
        retries: int = 3,
        timeout: float = 120.0,
        max_bytes: int = MAX_DOWNLOAD,
        deadline: float = DEADLINE_SECONDS,
    ):
        self.user_agent = user_agent
        self.pause_seconds = pause_seconds
        self.retries = retries
        self.timeout = timeout
        self.max_bytes = max_bytes
        self.deadline = deadline
        self._opener = urllib.request.build_opener(_Redirects(self))
        self._last_request = 0.0
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}

    def download(self, url: str, dest: Path) -> Response:
        """Stream a URL to a file.

        Raises FetchError after the last retry: `Unavailable` if the publisher's server was down.
        """
        self._check_robots(url)
        last_error: Exception | None = None
        failure: type[FetchError] = FetchError
        for attempt in range(self.retries):
            if attempt:
                time.sleep(self.pause_seconds * 5 * attempt)
            try:
                return self._get(url, dest)
            except urllib.error.HTTPError as exc:
                last_error = exc
                failure = Unavailable if exc.code >= 500 else FetchError
                if exc.code < 500 and exc.code != 429:
                    break  # a client error won't fix itself
            except _Refused as exc:
                last_error, failure = exc, FetchError
                break  # a limit or a refused redirect won't change on a retry
            except (_OutagePage, urllib.error.URLError, TimeoutError, ConnectionError) as exc:
                last_error, failure = exc, Unavailable
        dest.unlink(missing_ok=True)
        raise failure(f"{url}: {last_error}")

    def get_bytes(self, url: str, tmp: Path) -> tuple[Response, bytes]:
        """Download a URL through the file `tmp` and return the response and the bytes; `tmp` is deleted.

        Raises FetchError as `download` does.
        """
        resp = self.download(url, tmp)
        try:
            return resp, tmp.read_bytes()
        finally:
            tmp.unlink(missing_ok=True)

    def _get(self, url: str, dest: Path) -> Response:
        wait = self._last_request + self.pause_seconds - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        req = urllib.request.Request(url, headers={"User-Agent": self.user_agent})
        started = time.monotonic()
        try:
            with self._opener.open(req, timeout=self.timeout) as r, dest.open("wb") as f:
                stated = r.headers.get("Content-Length", "")
                if stated.isdigit() and int(stated) > self.max_bytes:
                    raise _Refused(f"{int(stated):,} bytes stated, over the limit of {self.max_bytes:,} bytes")
                size = 0
                while chunk := r.read(1 << 20):
                    size += len(chunk)
                    if size > self.max_bytes:
                        raise _Refused(f"more than the limit of {self.max_bytes:,} bytes")
                    if time.monotonic() - started > self.deadline:
                        raise _Refused(f"still arriving after {self.deadline:.0f} s")
                    f.write(chunk)
                f.flush()
                os.fsync(f.fileno())
                headers = {k.lower(): v for k, v in r.headers.items() if k.lower() in KEPT_HEADERS}
                final = r.geturl()
                return Response(
                    url=url,
                    status=r.status,
                    headers=headers,
                    retrieved_at=utc_now(),
                    final_url=final if final != url else None,
                )
        finally:
            self._last_request = time.monotonic()

    def _check_robots(self, url: str) -> None:
        parts = urlsplit(url)
        host = f"{parts.scheme}://{parts.netloc}"
        if host not in self._robots:
            rp: urllib.robotparser.RobotFileParser | None  # None: the host has no robots.txt
            rp = urllib.robotparser.RobotFileParser()
            req = urllib.request.Request(host + "/robots.txt", headers={"User-Agent": self.user_agent})
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    # A robots.txt is a few KB; one this size is not a robots.txt.
                    rp.parse(r.read(1 << 20).decode("utf-8", "replace").splitlines())
            except urllib.error.HTTPError as exc:
                # No robots.txt (4xx) means no restrictions; a server error means we can't tell.
                if exc.code >= 500:
                    raise Unavailable(f"{host}/robots.txt: {exc}") from exc
                rp = None
            except (urllib.error.URLError, TimeoutError) as exc:
                raise Unavailable(f"{host}/robots.txt: {exc}") from exc
            self._robots[host] = rp
            self._last_request = time.monotonic()
        rp = self._robots[host]
        if rp is not None and not rp.can_fetch(self.user_agent, url):
            raise FetchError(f"{url}: disallowed by robots.txt")


@dataclass
class RunContext:
    """Everything an adapter needs for one run, plus what it reports back."""

    archive: Archive
    http: HttpClient
    today: date
    # Releases dated on or before this day are out. Before the daily run time it's yesterday,
    # so a morning run on a release day doesn't count as having fetched that release.
    released_through: date | None = None
    dry_run: bool = False
    results: list[StoreResult] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)
    # The archived (source, dataset) of each failure, in step with `failures`: what the job reads
    # to tell a failure that leaves a release input stale from one that feeds nothing.
    failed: list[tuple[str, str]] = field(default_factory=list)
    # The failures of `failed` where only the publisher's server was down and an archived copy
    # exists: nothing suggests the copy is wrong, only that it may be behind.
    outages: list[tuple[str, str]] = field(default_factory=list)
    alerts: list[str] = field(default_factory=list)
    # Release topics ("elstat-cpi", "eurostat-hicp", ...) whose files came with new content in
    # this run: the evidence that a release day's release has arrived (job.awaited).
    brought: set[str] = field(default_factory=set)
    # Worth knowing, nothing to act on: reported without marking the run's email as an alert.
    notes: list[str] = field(default_factory=list)
    planned: list[str] = field(default_factory=list)

    def fail(self, source: str, dataset: str, detail: str | FetchError) -> None:
        """Report a failure of one archived dataset (every failure goes through here).

        Pass a failed download's exception itself, so an outage is told from other failures.
        """
        self.failures.append(f"{source}/{dataset}: {detail}")
        self.failed.append((source, dataset))
        if isinstance(detail, Unavailable) and self.archive.latest(source, dataset) is not None:
            self.outages.append((source, dataset))

    def fetch_and_store(
        self,
        source: str,
        dataset: str,
        url: str,
        *,
        ext: str | None = None,
        content_of=None,
        extra: dict | None = None,
    ) -> tuple[StoreResult | None, bytes | None]:
        """Download a URL and store it.

        Returns the result and, for small files, the bytes.

        content_of, if given, turns the downloaded bytes into the text used for
        change detection (e.g. the visible text of a web page).
        """
        if self.dry_run:
            self.planned.append(f"{source}/{dataset}: {url}")
            return None, None
        tmp = self.archive.new_tmp()
        try:
            resp = self.http.download(url, tmp)
        except FetchError as exc:
            self.archive.log_failure(source, dataset, url, str(exc))
            self.fail(source, dataset, exc)
            return None, None
        data = tmp.read_bytes() if tmp.stat().st_size <= 5_000_000 else None
        content_sha = None
        if content_of is not None and data is not None:
            content_sha = sha256_text(content_of(data))
        if ext is None:
            ext = guess_ext(resp)
        extra = dict(extra or {})
        if resp.filename:
            extra.setdefault("original_name", resp.filename)
        result = self.archive.store_file(
            source,
            dataset,
            tmp,
            url=url,
            retrieved_at=resp.retrieved_at,
            ext=ext,
            content_sha256=content_sha,
            http=resp.manifest(),
            extra=extra,
        )
        self.results.append(result)
        return result, data


def guess_ext(resp: Response) -> str:
    """A file extension for a download: from the server's file name, else from its content type, else empty."""
    name = resp.filename
    if name and "." in name:
        return "." + name.rsplit(".", 1)[1].lower()
    ctype = resp.headers.get("content-type", "").split(";")[0].strip().lower()
    return {
        "text/html": ".html",
        "application/json": ".json",
        "application/xml": ".xml",
        "text/xml": ".xml",
        "application/pdf": ".pdf",
        "text/plain": ".txt",
        "application/gzip": ".gz",
        "application/x-gzip": ".gz",
    }.get(ctype, "")
