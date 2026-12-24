"""The import command's safety rules (scripts/import_secop.py): when it stops, and what it leaves
untouched when it does.

Nothing here reaches datos.gov.co or data/raw/: the source is a function that answers in its
place, and the files go to a temporary folder.
"""

import json
from functools import partial

import httpx
import pytest
from sqlalchemy import func, select

from app.db import database_name
from app.models import Contract, Entity, Import
from scripts import import_secop
from tests.factories import raw_row


@pytest.fixture(autouse=True)
def raw_dir(tmp_path, monkeypatch):
    """A temporary folder in place of data/raw/, for every test here: a download deletes it."""
    folder = tmp_path / "raw"
    monkeypatch.setattr(import_secop, "RAW_DIR", folder)
    return folder


@pytest.fixture(autouse=True)
def waits(monkeypatch) -> list[int]:
    """The waits between attempts, in seconds: written down, not waited."""
    seconds = []
    monkeypatch.setattr(import_secop.time, "sleep", seconds.append)
    return seconds


class Source:
    """Stands in for datos.gov.co: gives the prepared answers in order, and keeps the requests.
    An answer is a page of rows, an HTTP status, or an error to raise."""

    def __init__(self):
        self.answers = []
        self.requests = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        assert self.answers, "one request more than the test prepared"
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, int):
            return httpx.Response(answer)
        return httpx.Response(200, json=answer)


@pytest.fixture(autouse=True)
def source(monkeypatch) -> Source:
    source = Source()
    client = partial(httpx.Client, transport=httpx.MockTransport(source))
    monkeypatch.setattr(import_secop.httpx, "Client", client)
    return source


def run(monkeypatch, *options: str) -> None:
    """The command, as typed in a terminal."""
    monkeypatch.setattr("sys.argv", ["import_secop", *options])
    import_secop.main()


def some_rows(good: int, bad: int = 0) -> list[dict]:
    """Rows that load, and rows that are rejected because they have no value."""
    return [raw_row(id_contrato=f"GOOD.{n:03}") for n in range(good)] + [
        raw_row(id_contrato=f"WORSE.{n:03}", valor_del_contrato=None) for n in range(bad)
    ]


def save(folder, *pages: list[dict], **changes) -> None:
    """Files as a finished download leaves them."""
    folder.mkdir()
    for number, page in enumerate(pages, 1):
        (folder / f"page_{number:04d}.json").write_text(json.dumps(page), encoding="utf-8")
    manifest = {
        "dataset": "jbjy-vk9h",
        "department": "Norte de Santander",
        "date_from": "2024-01-01",
        "date_to": "2025-12-31",
        "downloaded_at": "2026-01-15T12:00:00+00:00",
        "pages": len(pages),
        "rows": sum(len(page) for page in pages),
    }
    (folder / "manifest.json").write_text(json.dumps(manifest | changes), encoding="utf-8")


def count(db, model) -> int:
    return db.scalar(select(func.count()).select_from(model))


# --- Too many rejected rows --------------------------------------------------------------


def test_more_than_5_percent_rejected_loads_nothing(db, raw_dir, monkeypatch):
    """That many bad rows means the source changed its format, and the good ones can't be
    trusted either."""
    save(raw_dir, some_rows(good=18, bad=1))  # 1 in 19 is 5.3%

    with pytest.raises(SystemExit) as stop:
        run(monkeypatch, "--skip-download")

    # A text as the exit code is printed, and makes the command end as failed.
    assert stop.value.code == "Stopped: 1 of 19 rows rejected. Nothing was loaded."
    assert [count(db, model) for model in (Entity, Contract, Import)] == [0, 0, 0]


def test_exactly_5_percent_rejected_still_loads(db, raw_dir, monkeypatch):
    save(raw_dir, some_rows(good=19, bad=1))
    run(monkeypatch, "--skip-download")
    assert (count(db, Contract), count(db, Import)) == (19, 1)


# --- Files that don't match the download's record ------------------------------------------


@pytest.mark.parametrize("recorded", [3, 5])
def test_files_that_do_not_match_the_manifest_load_nothing(db, raw_dir, monkeypatch, recorded):
    """A page lost, or one left over from somewhere else."""
    save(raw_dir, some_rows(good=2), some_rows(good=2), rows=recorded)

    with pytest.raises(RuntimeError, match=f"4 rows on disk, manifest says {recorded}"):
        run(monkeypatch, "--skip-download")

    assert count(db, Entity) == 0


# --- Retries -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "failure",
    [429, 500, 502, 503, 504, httpx.ReadTimeout("slow"), httpx.ConnectError("no network")],
    ids=repr,
)
def test_a_temporary_failure_is_retried(source, waits, raw_dir, failure):
    source.answers = [failure, some_rows(good=2)]
    assert import_secop.download("X", "2024-01-01", "2024-12-31") == 2
    assert waits == [2]


def test_it_gives_up_after_five_attempts(source, waits):
    source.answers = [503] * 5
    with pytest.raises(RuntimeError, match=r"Gave up after 5 attempts \(HTTP 503\)"):
        import_secop.download("X", "2024-01-01", "2024-12-31")
    assert len(source.requests) == 5
    assert waits == [2, 4, 8, 16]  # longer each time, and none after the last attempt


@pytest.mark.parametrize("status", [400, 403, 404])
def test_a_wrong_request_is_not_retried(source, waits, status):
    """It would be just as wrong the second time."""
    source.answers = [status]
    with pytest.raises(httpx.HTTPStatusError):
        import_secop.download("X", "2024-01-01", "2024-12-31")
    assert waits == []


def test_a_failed_download_keeps_the_last_one(source, raw_dir, monkeypatch):
    monkeypatch.setattr(import_secop, "PAGE_SIZE", 2)
    save(raw_dir, some_rows(good=1))
    before = {path.name: path.read_bytes() for path in raw_dir.iterdir()}

    source.answers = [some_rows(good=2), 404]  # the first page arrives, the second fails
    with pytest.raises(httpx.HTTPStatusError):
        import_secop.download("X", "2024-01-01", "2024-12-31")

    assert {path.name: path.read_bytes() for path in raw_dir.iterdir()} == before


def test_a_download_that_finds_nothing_keeps_the_last_one(db, source, raw_dir, monkeypatch):
    """Most likely a misspelled department."""
    save(raw_dir, some_rows(good=1))
    source.answers = [[]]

    with pytest.raises(SystemExit, match="no contracts found for 'Norte de Santandr'"):
        run(monkeypatch, "--department", "Norte de Santandr")

    assert len(list(raw_dir.glob("page_*.json"))) == 1
    assert count(db, Import) == 0


# --- The whole command ---------------------------------------------------------------------


@pytest.mark.parametrize(("rows", "requests"), [(3, 2), (4, 3)])  # 4: the last page is full
def test_download_and_load(db, source, raw_dir, monkeypatch, rows, requests):
    monkeypatch.setattr(import_secop, "PAGE_SIZE", 2)
    monkeypatch.setattr(import_secop, "BATCH_SIZE", 2)
    save(raw_dir, *[some_rows(good=1)] * 5)  # an older download with more pages, to be replaced
    everything = some_rows(good=rows)
    source.answers = [everything[:2], everything[2:]] + [[]] * (requests - 2)

    run(monkeypatch, "--department", "Valle d'Aosta", "--from", "2024-02-01", "--to", "2024-03-31")

    assert count(db, Contract) == rows
    record = db.scalars(select(Import)).one()
    assert (record.department, record.rows_read) == ("Valle d'Aosta", rows)
    assert (str(record.date_from), str(record.date_to)) == ("2024-02-01", "2024-03-31")

    asked = [request.url.params["$where"] for request in source.requests]
    assert len(asked) == requests
    assert asked[0] == (
        "departamento = 'Valle d''Aosta' AND fecha_de_firma between "
        "'2024-02-01T00:00:00' and '2024-03-31T23:59:59.999'"
    )
    assert asked[1] == asked[0] + " AND id_contrato > 'GOOD.001'"  # on from the last one received


def test_skip_download_asks_the_source_for_nothing(db, source, raw_dir, monkeypatch):
    save(raw_dir, some_rows(good=1))
    run(monkeypatch, "--skip-download")
    assert source.requests == []
    assert count(db, Contract) == 1


def test_files_from_another_folder(db, source, raw_dir, tmp_path, monkeypatch):
    save(raw_dir, some_rows(good=1))
    save(tmp_path / "other", some_rows(good=3))
    run(monkeypatch, "--from-dir", str(tmp_path / "other"))
    assert source.requests == []
    assert count(db, Contract) == 3
    assert raw_dir.exists()


def test_a_company_number_is_requested_but_never_a_persons(source):
    """A supplier who is a person has their ID card number in the same field (D2)."""
    source.answers = [some_rows(good=1)]
    import_secop.download("X", "2024-01-01", "2024-12-31")
    fields = source.requests[0].url.params["$select"]
    assert "case(tipodocproveedor = 'NIT', documento_proveedor) AS supplier_nit" in fields
    assert fields.count("documento_proveedor") == 1  # nowhere else


def test_it_says_which_database_before_doing_anything(monkeypatch, capsys):
    """Even a run that fails at once has said where it was going to load."""
    with pytest.raises(FileNotFoundError):  # nothing was downloaded
        run(monkeypatch, "--skip-download")
    assert capsys.readouterr().out.splitlines()[0] == f"Database: {database_name()}"
