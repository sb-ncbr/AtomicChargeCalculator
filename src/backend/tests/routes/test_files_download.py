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


@pytest.mark.asyncio
async def test_download_removes_its_archive_after_sending(tmp_path):
    archive = tmp_path / "download.zip"
    archive.write_text("x")
    request = Mock()
    request.state.user = None
    io = Mock()
    io.zip_results.return_value = str(archive)

    response = await download_charges(
        request, COMPUTATION, io=io, calculations=storage_with(None, EQEQ)
    )

    assert io.zip_results.call_args.args[1] == [("eqeq", None)]
    assert archive.exists()
    await response.background()
    assert not archive.exists()
