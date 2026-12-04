import uuid
from unittest.mock import Mock

import pytest
from api.v1.exceptions import BadRequestError, NotFoundError
from api.v1.routes.charges import calculate_charges
from api.v1.schemas.charges import CalculateChargesRequest
from db.schemas.calculation import CalculationSet

OWNER = str(uuid.uuid4())
COMPUTATION = str(uuid.uuid4())


def make_request(user_id: str | None) -> Mock:
    request = Mock()
    request.state.user = None if user_id is None else Mock(id=user_id)
    return request


def make_io() -> Mock:
    io = Mock()
    io.get_quota.return_value = (0, 1, 1)
    return io


async def call_calculate(user_id: str | None, owner_id: str | None, io: Mock):
    storage = Mock()
    storage.get_calculation_set.return_value = CalculationSet(
        id=COMPUTATION, user_id=None if owner_id is None else uuid.UUID(owner_id)
    )
    data = CalculateChargesRequest(
        configs=[], file_hashes=["a" * 64], computation_id=COMPUTATION
    )

    return await calculate_charges(
        make_request(user_id),
        data,
        Mock(),
        response_format="none",
        chargefw2=Mock(),
        storage_service=storage,
        mmcif_service=Mock(),
        io_service=io,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "user_id, owner_id",
    [
        (str(uuid.uuid4()), OWNER),  # another user's computation
        (None, OWNER),  # a user's computation, by a guest
        (OWNER, None),  # a guest computation, by a user
    ],
    ids=["other-user", "guest-on-user", "user-on-guest"],
)
async def test_calculate_refuses_computation_of_someone_else(user_id, owner_id):
    io = make_io()

    with pytest.raises(NotFoundError):
        await call_calculate(user_id, owner_id, io)

    io.prepare_inputs.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("user_id", [OWNER, None], ids=["user", "guest"])
async def test_calculate_accepts_own_computation(user_id):
    io = make_io()

    # Stops at the first step after the check; the rest is not under test.
    io.ensure_file_hashes_exist.side_effect = RuntimeError("past the owner check")

    with pytest.raises(BadRequestError) as error:
        await call_calculate(user_id, user_id, io)

    assert str(error.value.__cause__) == "past the owner check"
