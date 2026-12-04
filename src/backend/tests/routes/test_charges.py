import pytest
from models.issue import IssueDto
from models.calculation import (
    CalculationConfigDto,
    CalculationDto,
    CalculationResultDto,
)

EEM = CalculationConfigDto(method="eem", parameters="EEM_example")
EQEQ = CalculationConfigDto(method="eqeq", parameters=None)
NAMES = {"hash1": "first.sdf", "hash2": "second.sdf"}


def calculation(file_hash: str, config: CalculationConfigDto, name: str | None = None):
    return CalculationDto(
        file=name or NAMES[file_hash],
        file_hash=file_hash,
        charges={f"{file_hash}-{config.method}": [0.0]},
        config=config,
    )


@pytest.mark.asyncio
async def test_unavailable_charges_name_the_method_parameters_and_file():
    from unittest.mock import AsyncMock, Mock

    from api.v1.routes.charges import _unavailable_charges
    from models.calculation import CalculationFailureDto
    from models.method import Method
    from models.parameters import Parameters

    service = Mock()
    service.get_available_methods.return_value = [
        Method(name="EEM", internal_name="eem", full_name="", publication=None, type="3D", has_parameters=True)
    ]
    service.get_available_parameters = AsyncMock(
        return_value=[Parameters(full_name="Example", internal_name="EEM_example", publication="", method="eem", notes="")]
    )
    failed = CalculationResultDto(
        config=EEM,
        calculations=[],
        failures=[
            CalculationFailureDto(
                file="first.sdf",
                file_hash="hash1",
                message="failed",
                kind="formal_charge_unsupported",
                issues=[
                    IssueDto(
                        kind="formal_charge_unsupported",
                        message="failed",
                        source="rejection",
                        molecule="ammonium",
                    )
                ],
            )
        ],
    )

    assert await _unavailable_charges([failed], service) == [
        {
            "method": "eem",
            "methodName": "EEM",
            "parameters": "EEM_example",
            "parametersName": "Example",
            "file": "first.sdf",
            "message": "failed",
            "kind": "formal_charge_unsupported",
            "issues": [
                {
                    "kind": "formal_charge_unsupported",
                    "message": "failed",
                    "source": "rejection",
                    "molecule": "ammonium",
                    "atomIndices": [],
                }
            ],
        }
    ]


def test_a_configuration_must_name_a_method():
    from api.v1.schemas.charges import CalculateChargesRequest
    from pydantic import ValidationError

    CalculateChargesRequest(configs=[], file_hashes=["hash1"])
    with pytest.raises(ValidationError, match="must name a method"):
        CalculateChargesRequest(
            configs=[{"method": "eqeq"}, {"method": None}], file_hashes=["hash1"]
        )


def test_file_warnings_are_listed_once_per_file():
    from api.v1.routes.charges import _file_warnings

    def warned(config):
        result = calculation("hash1", config)
        result.warnings = [
            IssueDto(
                kind="unbonded_residue_atoms",
                message="2 atoms in 1 residue have no bonds",
                source="import",
                molecule="first",
                atom_indices=[5, 6],
            ),
            IssueDto(kind="hydrogens_missing", message="no hydrogen atoms", source="input"),
        ]
        return result

    results = [
        CalculationResultDto(config=EEM, calculations=[warned(EEM), calculation("hash2", EEM)]),
        CalculationResultDto(config=EQEQ, calculations=[warned(EQEQ)]),
    ]

    missing = {
        "file": "first.sdf",
        "kind": "hydrogens_missing",
        "message": "no hydrogen atoms",
        "source": "input",
        "molecule": None,
        "atomIndices": [],
    }
    # The warning about reading the file is listed once; those about a calculation name it.
    assert _file_warnings(results) == [
        {
            "file": "first.sdf",
            "kind": "unbonded_residue_atoms",
            "message": "2 atoms in 1 residue have no bonds",
            "source": "import",
            "molecule": "first",
            "atomIndices": [5, 6],
        },
        {**missing, "method": "eem", "parameters": "EEM_example"},
        {**missing, "method": "eqeq", "parameters": None},
    ]


@pytest.mark.asyncio
async def test_unknown_parameters_are_rejected_before_calculating():
    from unittest.mock import Mock

    from api.v1.exceptions import BadRequestError
    from api.v1.routes.charges import calculate_charges
    from api.v1.schemas.charges import CalculateChargesRequest

    request = Mock()
    request.state.user = None
    storage = Mock()
    storage.get_calculation_set.return_value = None
    service = Mock()
    service.config_error.return_value = "Parameters 'SQEqp_x' are not available for method sqeqp."
    io = Mock()

    with pytest.raises(BadRequestError) as error:
        await calculate_charges(
            request,
            CalculateChargesRequest(
                configs=[{"method": "sqeqp", "parameters": "SQEqp_x"}], file_hashes=["hash1"]
            ),
            Mock(),
            response_format="charges",
            charge_service=service,
            storage_service=storage,
            mmcif_service=Mock(),
            io_service=io,
        )

    assert error.value.status_code == 400
    assert "'SQEqp_x' are not available" in error.value.detail
    io.remove_results.assert_not_called()
    io.prepare_inputs.assert_not_called()


def failing_services():
    from unittest.mock import AsyncMock, Mock

    from models.calculation import CalculationFailureDto

    service = Mock()
    service.config_error.return_value = None
    service.get_available_methods.return_value = []
    service.calculate_charges = AsyncMock(
        return_value=[
            CalculationResultDto(
                config=EEM,
                calculations=[],
                failures=[
                    CalculationFailureDto(
                        file="first.sdf", file_hash="hash1", message="Boom.", kind="boom"
                    )
                ],
            )
        ]
    )
    io = Mock()
    io.get_file_size.return_value = 1
    io.max_file_size = 100
    io.is_calculating.return_value = False
    return service, io


def test_file_warnings_of_a_failed_file_are_listed():
    from api.v1.routes.charges import _file_warnings
    from models.calculation import CalculationFailureDto

    unbonded = IssueDto(kind="unbonded_residue_atoms", message="no bonds", source="import")
    failure = CalculationFailureDto(
        file="second.sdf",
        file_hash="hash2",
        message="failed",
        kind="atom_ids_unsupported",
        warnings=[unbonded],
    )
    results = [
        CalculationResultDto(config=EEM, calculations=[calculation("hash1", EEM)], failures=[failure])
    ]

    assert [(w["file"], w["kind"]) for w in _file_warnings(results)] == [
        ("second.sdf", "unbonded_residue_atoms")
    ]


@pytest.mark.asyncio
async def test_a_request_waiting_for_charges_fails_when_no_charges_were_calculated():
    from unittest.mock import Mock

    from api.v1.exceptions import BadRequestError
    from api.v1.routes.charges import calculate_charges
    from api.v1.schemas.charges import CalculateChargesRequest
    from models.calculation import CalculationState

    request = Mock()
    request.state.user = None
    storage = Mock()
    storage.get_calculation_set.return_value = None
    service, io = failing_services()

    with pytest.raises(BadRequestError) as error:
        await calculate_charges(
            request,
            CalculateChargesRequest(
                configs=[{"method": "eem", "parameters": "EEM_example"}], file_hashes=["hash1"]
            ),
            Mock(),
            response_format="charges",
            charge_service=service,
            storage_service=storage,
            mmcif_service=Mock(),
            io_service=io,
        )

    assert error.value.status_code == 400
    assert "first.sdf: Boom." in error.value.detail
    assert io.change_computation_state.call_args.args[2] is CalculationState.FAILED


@pytest.mark.asyncio
async def test_a_background_calculation_records_its_failure():
    from unittest.mock import Mock

    from api.v1.routes.charges import _calculate_charges_in_background
    from models.calculation import CalculationState
    from models.setup import AdvancedSettingsDto

    service, io = failing_services()

    await _calculate_charges_in_background(
        "comp", ["hash1"], AdvancedSettingsDto(), [EEM], None, service, Mock(), Mock(), io
    )

    state, note = io.change_computation_state.call_args.args[2:]
    assert state is CalculationState.FAILED
    assert "first.sdf: Boom." in note


@pytest.mark.asyncio
async def test_suggestions_read_the_files_with_the_selection_of_the_calculation():
    from unittest.mock import AsyncMock, Mock

    from api.v1.routes.charges import best_parameters, suitable_methods
    from api.v1.schemas.charges import BestParametersRequest, SuitableMethodsRequest
    from models.parameters import Parameters

    request = Mock()
    request.state.user = None
    service = Mock()
    service.get_suitable_methods = AsyncMock(return_value=None)
    service.get_best_parameters = AsyncMock(
        return_value=Parameters(
            full_name="EEM", internal_name="EEM_x", publication="", method="eem", notes=""
        )
    )
    service.get_available_methods.return_value = [Mock(internal_name="eem")]

    await suitable_methods(
        request,
        SuitableMethodsRequest.model_validate(
            {"fileHashes": ["hash1"], "selection": "polymers", "permissiveTypes": False}
        ),
        charge_service=service,
        io_service=Mock(),
    )
    await best_parameters(
        BestParametersRequest.model_validate(
            {"methodName": "eem", "fileHash": "hash1", "selection": "polymers-and-ligands"}
        ),
        charge_service=service,
        io_service=Mock(),
    )

    settings = service.get_suitable_methods.call_args.args[1]
    assert (settings.selection, settings.permissive_types) == ("polymers", False)
    settings = service.get_best_parameters.call_args.args[2]
    assert (settings.selection, settings.permissive_types) == ("polymers-and-ligands", True)


def test_settings_of_computations_before_chargefw_3_are_shown_but_not_calculated():
    from types import SimpleNamespace

    from pydantic import ValidationError

    from models.setup import (
        AdvancedSettingsDto,
        LegacySettingsError,
        StoredSettingsDto,
        settings_for_calculation,
    )

    stored = SimpleNamespace(selection="without-hetatm", permissive_types=True)

    assert StoredSettingsDto.model_validate(stored).selection == "without-hetatm"
    with pytest.raises(LegacySettingsError, match="left out HETATM records"):
        settings_for_calculation(stored)
    with pytest.raises(ValidationError):
        AdvancedSettingsDto(selection="without-hetatm")

    current = SimpleNamespace(selection="polymers", permissive_types=False)
    assert settings_for_calculation(current) == AdvancedSettingsDto(
        selection="polymers", permissive_types=False
    )


@pytest.mark.asyncio
async def test_a_computation_before_chargefw_3_is_not_calculated_again():
    from types import SimpleNamespace
    from unittest.mock import Mock

    from api.v1.exceptions import BadRequestError
    from api.v1.routes.charges import calculate_charges
    from api.v1.schemas.charges import CalculateChargesRequest

    request = Mock()
    request.state.user = None
    storage = Mock()
    storage.get_calculation_set.return_value = SimpleNamespace(
        user_id=None,
        advanced_settings=SimpleNamespace(selection="without-hetatm", permissive_types=True),
    )
    service, io = failing_services()

    with pytest.raises(BadRequestError) as error:
        await calculate_charges(
            request,
            CalculateChargesRequest(
                configs=[{"method": "eem", "parameters": "EEM_example"}],
                file_hashes=[],
                computation_id="comp",
            ),
            Mock(),
            response_format="charges",
            charge_service=service,
            storage_service=storage,
            mmcif_service=Mock(),
            io_service=io,
        )

    assert error.value.status_code == 400
    assert "left out HETATM records" in error.value.detail
    service.calculate_charges.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("rejection", ["too_large", "no_suitable_method"])
async def test_files_of_a_rejected_request_do_not_become_inputs(rejection):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, Mock

    from api.v1.exceptions import BadRequestError
    from api.v1.routes.charges import calculate_charges
    from api.v1.schemas.charges import CalculateChargesRequest
    from integrations.chargefw.base import ChargeCalculationError

    request = Mock()
    request.state.user = None
    storage = Mock()
    storage.get_calculation_set.return_value = SimpleNamespace(
        user_id=None,
        advanced_settings=SimpleNamespace(selection="all", permissive_types=True),
    )
    service = Mock()
    service.get_computation_suitable_methods = AsyncMock(
        side_effect=ChargeCalculationError("Atom ID 'M14' is not a positive integer.", kind="x")
    )
    io = Mock()
    io.max_file_size = 100
    io.get_file_size.return_value = 1000 if rejection == "too_large" else 1

    with pytest.raises(BadRequestError) as error:
        await calculate_charges(
            request,
            CalculateChargesRequest(configs=[], file_hashes=["hash2"], computation_id="comp"),
            Mock(),
            response_format="charges",
            charge_service=service,
            storage_service=storage,
            mmcif_service=Mock(),
            io_service=io,
        )

    assert error.value.status_code == (413 if rejection == "too_large" else 400)
    io.remove_results.assert_not_called()
    io.prepare_inputs.assert_not_called()


@pytest.mark.asyncio
async def test_calculations_of_a_guest_belong_to_the_address_nginx_saw():
    from unittest.mock import AsyncMock, Mock

    from api.v1.routes.charges import calculate_charges
    from api.v1.schemas.charges import CalculateChargesRequest

    request = Mock()
    request.state.user = None
    request.headers = {"x-real-ip": "192.0.2.7"}
    storage = Mock()
    storage.get_calculation_set.return_value = None
    service = Mock()
    service.config_error.return_value = None
    service.get_available_methods.return_value = []
    service.calculate_charges = AsyncMock(
        return_value=[CalculationResultDto(config=EEM, calculations=[calculation("hash1", EEM)])]
    )
    io = Mock()
    io.get_file_size.return_value = 1
    io.max_file_size = 100
    io.is_calculating.return_value = False
    io.store_configs = AsyncMock()

    await calculate_charges(
        request,
        CalculateChargesRequest(
            configs=[{"method": "eem", "parameters": "EEM_example"}], file_hashes=["hash1"]
        ),
        Mock(),
        response_format="charges",
        charge_service=service,
        storage_service=storage,
        mmcif_service=Mock(),
        io_service=io,
    )

    assert service.calculate_charges.call_args.args[-1] == "192.0.2.7"



@pytest.mark.asyncio
@pytest.mark.parametrize(
    "user_id, owner_id, allowed",
    [
        ("11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222", False),
        (None, "22222222-2222-2222-2222-222222222222", False),
        ("11111111-1111-1111-1111-111111111111", None, False),
        ("22222222-2222-2222-2222-222222222222", "22222222-2222-2222-2222-222222222222", True),
        (None, None, True),
    ],
    ids=["other-user", "guest-on-user", "user-on-guest", "owner", "guest-on-guest"],
)
async def test_a_stored_computation_is_calculated_again_by_its_owner_only(user_id, owner_id, allowed):
    import uuid
    from types import SimpleNamespace
    from unittest.mock import Mock

    from api.v1.exceptions import BadRequestError, NotFoundError
    from api.v1.routes.charges import calculate_charges
    from api.v1.schemas.charges import CalculateChargesRequest

    request = Mock()
    request.state.user = None if user_id is None else Mock(id=user_id)
    storage = Mock()
    storage.get_calculation_set.return_value = SimpleNamespace(
        user_id=None if owner_id is None else uuid.UUID(owner_id),
        advanced_settings=SimpleNamespace(selection="all", permissive_types=True),
    )
    service = Mock()
    service.config_error.return_value = None
    io = Mock()
    io.get_quota.return_value = (0, 1, 1)
    # Stops at the first step after the check; the rest is not under test.
    io.ensure_file_hashes_exist.side_effect = BadRequestError(status_code=400, detail="past the check")

    with pytest.raises(BadRequestError if allowed else NotFoundError) as error:
        await calculate_charges(
            request,
            CalculateChargesRequest(configs=[], file_hashes=["hash1"], computation_id="comp"),
            Mock(),
            response_format="none",
            charge_service=service,
            storage_service=storage,
            mmcif_service=Mock(),
            io_service=io,
        )

    assert error.value.detail == ("past the check" if allowed else "Computation not found.")
    io.remove_results.assert_not_called()
    io.prepare_inputs.assert_not_called()


def repeated_calculation(io):
    """Calculates the stored guest computation "comp" again with a mocked calculation."""
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, Mock

    from api.v1.routes.charges import calculate_charges
    from api.v1.schemas.charges import CalculateChargesRequest

    request = Mock()
    request.state.user = None
    request.headers = {}
    storage = Mock()
    storage.get_calculation_set.return_value = SimpleNamespace(
        user_id=None, advanced_settings=SimpleNamespace(selection="all", permissive_types=True)
    )
    service = Mock()
    service.config_error.return_value = None
    service.get_available_methods.return_value = []
    service.calculate_charges = AsyncMock(
        return_value=[CalculationResultDto(config=EEM, calculations=[calculation("hash1", EEM)])]
    )
    io.get_input_hashes.return_value = ["hash1"]
    io.get_file_size.return_value = 1
    io.max_file_size = 100
    io.store_configs = AsyncMock()

    return calculate_charges(
        request,
        CalculateChargesRequest(
            configs=[{"method": "eem", "parameters": "EEM_example"}],
            file_hashes=[],
            computation_id="comp",
        ),
        Mock(),
        response_format="charges",
        charge_service=service,
        storage_service=storage,
        mmcif_service=Mock(),
        io_service=io,
    )


@pytest.mark.asyncio
async def test_a_calculation_removes_the_results_of_the_one_before_it():
    from unittest.mock import Mock

    from models.calculation import CalculationState

    io = Mock()
    io.is_calculating.return_value = False

    await repeated_calculation(io)

    steps = [call[0] for call in io.mock_calls]
    assert steps.count("remove_results") == 1
    # Removed before anything of the new calculation is written, its state included.
    assert steps.index("remove_results") < steps.index("change_computation_state")
    # After everything that can fail, so that the computation is not left without a state.
    assert steps.index("prepare_inputs") < steps.index("remove_results")
    assert io.remove_results.call_args.args == (None, "comp")
    assert io.change_computation_state.call_args.args[2] is CalculationState.COMPLETED


@pytest.mark.asyncio
async def test_a_computation_being_calculated_is_not_calculated_again():
    from unittest.mock import Mock

    from api.v1.exceptions import BadRequestError

    io = Mock()
    io.is_calculating.return_value = True

    with pytest.raises(BadRequestError) as error:
        await repeated_calculation(io)

    assert error.value.status_code == 409
    assert "is being calculated" in error.value.detail
    io.remove_results.assert_not_called()
    io.change_computation_state.assert_not_called()


@pytest.mark.asyncio
async def test_a_computation_whose_input_is_gone_keeps_its_results():
    from unittest.mock import Mock

    from api.v1.exceptions import BadRequestError

    io = Mock()
    io.is_calculating.return_value = False
    # The request names no files; the stored input of the computation is checked next.
    io.ensure_file_hashes_exist.side_effect = [
        None,
        BadRequestError(status_code=404, detail="File 'hash1' not found."),
    ]

    with pytest.raises(BadRequestError) as error:
        await repeated_calculation(io)

    assert error.value.detail == "File 'hash1' not found."
    assert io.ensure_file_hashes_exist.call_args.args == (["hash1"], None)
    io.remove_results.assert_not_called()
    io.change_computation_state.assert_not_called()
