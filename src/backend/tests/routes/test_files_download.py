import asyncio
import uuid
from unittest.mock import Mock

import pytest
from api.v1.routes.files import _stored_configs, download_charges
from db.schemas.calculation import CalculationConfig, CalculationSet

OWNER = str(uuid.uuid4())
COMPUTATION = str(uuid.uuid4())


def storage_with(owner_id: str | None, configs: list[CalculationConfig]) -> Mock:
    storage = Mock()
    storage.get_calculation_set.return_value = CalculationSet(
        id=COMPUTATION,
        user_id=None if owner_id is None else uuid.UUID(owner_id),
        configs=configs,
    )
    return storage


EQEQ = [CalculationConfig(method="eqeq", parameters=None)]


@pytest.mark.parametrize("user_id", [OWNER, None], ids=["user", "guest"])
def test_download_has_the_methods_of_the_owners_last_calculation(user_id):
    assert _stored_configs(COMPUTATION, user_id, storage_with(user_id, EQEQ)) == [("eqeq", None)]


@pytest.mark.parametrize(
    "user_id, owner_id",
    [(str(uuid.uuid4()), OWNER), (None, OWNER), (OWNER, None)],
    ids=["other-user", "guest-on-user", "user-on-guest"],
)
def test_methods_of_someone_elses_computation_do_not_choose_the_files(user_id, owner_id):
    assert _stored_configs(COMPUTATION, user_id, storage_with(owner_id, EQEQ)) is None


def test_download_has_everything_when_the_methods_are_not_known():
    unknown = Mock()
    unknown.get_calculation_set.return_value = None

    assert _stored_configs(COMPUTATION, None, unknown) is None
    assert _stored_configs(COMPUTATION, None, storage_with(None, [])) is None
    # An id that is not one of the database is not looked up there.
    assert _stored_configs("legacy-1", None, unknown) is None
    unknown.get_calculation_set.assert_called_once_with(COMPUTATION)


async def send_download(scope_headers=()):
    """Sends a download of a real archive through ASGI; returns what was sent and the archive."""
    import tempfile

    archive = tempfile.TemporaryFile()
    archive.write(b"zip content")
    archive.seek(0)
    request = Mock()
    request.state.user = None
    io = Mock()
    io.zip_results.return_value = archive

    response = await download_charges(
        request, COMPUTATION, io=io, calculations=storage_with(None, EQEQ)
    )
    assert io.zip_results.call_args.args[1] == [("eqeq", None)]

    sent = []

    async def receive():
        # the client stays connected
        await asyncio.Event().wait()

    async def send(message):
        sent.append(message)

    scope = {"type": "http", "method": "GET", "headers": list(scope_headers), "asgi": {"spec_version": "2.0"}}
    await response(scope, receive, send)
    return sent, archive


@pytest.mark.asyncio
@pytest.mark.parametrize("headers", [(), ((b"range", b"bytes=999999-"),)], ids=["plain", "range"])
async def test_download_sends_its_archive_and_closes_it(headers):
    """The archive has no name, so closing it removes it; a range request gets all of it."""
    sent, archive = await send_download(headers)

    assert sent[0]["status"] == 200
    assert dict(sent[0]["headers"])[b"content-length"] == b"11"
    assert b"".join(m.get("body", b"") for m in sent[1:]) == b"zip content"
    assert archive.closed
