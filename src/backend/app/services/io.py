"""Service for handling file operations."""

import datetime
import json
import os
import tempfile
from pathlib import Path
import traceback
import zipfile
from typing import IO, Tuple

from dotenv import load_dotenv
from fastapi import UploadFile, status

from api.v1.exceptions import BadRequestError
from api.v1.constants import ALLOWED_FILE_TYPES
from models.calculation import CalculationConfigDto, CalculationState

from integrations.io.base import IOBase
from services.logging.base import LoggerBase

load_dotenv()

# What users see for a computation that the API process did not finish.
INTERRUPTED = "The calculation was interrupted, most likely because the server ran out of memory. Start it again; for a large structure, choose fewer methods at once."


class IOService:
    """Service for handling file operations."""

    def __init__(self, io: IOBase, logger: LoggerBase):
        self.io = io
        self.logger = logger

        self.workdir = Path(os.environ.get("ACC_DATA_DIR", ""))
        self.examples_dir = Path(os.environ.get("ACC_EXAMPLES_DIR", ""))

        self.user_quota = int(os.environ.get("ACC_USER_STORAGE_QUOTA_BYTES", 0))
        self.guest_file_quota = int(
            os.environ.get("ACC_GUEST_FILE_STORAGE_QUOTA_BYTES", 0)
        )
        self.guest_compute_quota = int(
            os.environ.get("ACC_GUEST_COMPUTE_STORAGE_QUOTA_BYTES", 0)
        )

        self.max_file_size = int(os.environ.get("ACC_MAX_FILE_SIZE_BYTES", 0))
        self.max_upload_size = int(os.environ.get("ACC_MAX_UPLOAD_SIZE_BYTES", 0))

        self._ensure_env_set()

    def create_dir(self, path: str) -> None:
        """Create directory based on path."""

        if self.io.path_exists(path):
            return

        self.logger.info(f"Creating directory {path}")

        try:
            self.io.mkdir(path)
        except Exception as e:
            self.logger.error(
                f"Unable to create directory '{path}': {traceback.format_exc()}"
            )
            raise e

    def cp(self, path_from: str, path_to: str) -> str:
        """Copy file from source to destination."""

        self.logger.info(f"Copying from {path_from} to {path_to}.")

        try:
            path = self.io.cp(path_from, path_to)
            return path
        except Exception as e:
            self.logger.error(
                f"Unable to copy '{path_from}' to '{path_to}': {traceback.format_exc()}"
            )
            raise e

    async def store_upload_file(
        self, file: UploadFile, directory: str
    ) -> tuple[str, str]:
        """Store uploaded file in the provided directory."""
        self.logger.info(f"Storing file {file.filename}.")

        try:
            return await self.io.store_upload_file(file, directory)
        except Exception as e:
            self.logger.error(
                f"Error storing file {file.filename}: {traceback.format_exc()}"
            )
            raise e

    def remove_file(self, file_hash: str, user_id: str | None = None) -> None:
        """Remove file with provided hash.

        Args:
            file_hash (str): File hash.
            user_id (str | None): User id.

        Raises:
            e: Error removing file.
        """

        self.logger.info(f"Removing file {file_hash}.")

        try:
            path = self.get_filepath(file_hash, user_id)
            if path:
                self.io.rm(path)
        except Exception as e:
            self.logger.error(
                f"Error removing file {file_hash}: {traceback.format_exc()}"
            )
            raise e

    def zip_charges(self, directory: str) -> str:
        """Create archive from directory."""

        self.logger.info(f"Creating archive from {directory}.")

        try:
            archive_dir = Path(directory) / "archive"
            self.io.mkdir(str(archive_dir))

            for extension in ["cif", "pqr", "txt", "mol2"]:
                self.io.mkdir(str(archive_dir / extension))

            for file in self.io.listdir(directory):
                extension = file.rsplit(".", 1)[-1]
                file_path = str(Path(directory) / file)

                if extension in ["pqr", "txt", "mol2"]:
                    new_name = self.parse_filename(file)[
                        -1
                    ]  # removing hash from filename
                    self.io.cp(file_path, str(Path(archive_dir) / extension / new_name))
                elif extension == "cif":
                    self.io.cp(file_path, str(Path(archive_dir) / extension))

            return self.io.zip(str(archive_dir), str(archive_dir))
        except Exception as e:
            self.logger.error(
                f"Error creating archive from {directory}: {traceback.format_exc()}"
            )
            raise e

    def zip_results(
        self, directory: str, configs: list[tuple[str, str | None]] | None = None
    ) -> IO[bytes]:
        """Packs the charges of a computation into a new archive, and returns it open.

        Each calculation writes files named after its methods and nothing removes them, so
        the folder of a computation calculated again also has the files of its earlier
        calculations. Each download has its own archive: a temporary file without a name,
        outside the storage of users, that is gone once it is closed, however that happens.

        Args:
            configs: Methods and parameters whose files are packed; all files if None.
        """

        self.logger.info(f"Packing charges from {directory}.")

        try:
            # as the files are named:
            # <input name>-<method>-<parameters>.<input format>.<format>
            ends = (
                None
                if configs is None
                else [f"-{method}-{parameters}" for method, parameters in configs]
            )
            formats = ["cif", "pqr", "txt", "mol2"]
            packed: dict[str, list[tuple[str, str]]] = {name: [] for name in formats}

            for file in sorted(self.io.listdir(directory)):
                extension = file.rsplit(".", 1)[-1]
                # What the engine is writing has a name that starts with a dot.
                if file.startswith(".") or extension not in formats:
                    continue
                name = file
                if extension != "cif":
                    parts = file.rsplit(".", 2)
                    if (
                        ends is not None
                        and len(parts) == 3
                        and not any(parts[0].endswith(end) for end in ends)
                    ):
                        continue
                    name = self.parse_filename(file)[-1]  # without the hash
                packed[extension].append((str(Path(directory) / file), name))

            archive_file = tempfile.TemporaryFile()
            try:
                with zipfile.ZipFile(archive_file, "w", zipfile.ZIP_DEFLATED) as archive:
                    for extension in formats:
                        archive.writestr(f"{extension}/", "")
                        for path, name in packed[extension]:
                            archive.write(path, f"{extension}/{name}")
                archive_file.seek(0)
            except Exception:
                archive_file.close()
                raise
            return archive_file
        except Exception as e:
            self.logger.error(
                f"Error packing charges from {directory}: {traceback.format_exc()}"
            )
            raise e

    def listdir(self, directory: str) -> list[str]:
        """List directory contents."""
        return self.io.listdir(directory)

    def path_exists(self, path: str) -> bool:
        """Check if path exists."""

        return self.io.path_exists(path)

    def get_storage_path(self, user_id: str | None) -> str:
        """Get path to user storage."""

        if user_id is not None:
            path = self.workdir / "user" / user_id
        else:
            path = self.workdir / "guest"

        return str(path)

    def get_file_storage_path(self, user_id: str | None = None) -> str:
        """Get path to file storage.

        Args:
            user_id (str | None, optional): Id of user. Defaults to None.

        Returns:
            str: Path to users file storage if user_id is provided.
                Path to guest file storage if user_id is None.
        """
        if user_id is not None:
            path = self.workdir / "user" / user_id / "files"
        else:
            path = self.workdir / "guest" / "files"

        return str(path)

    def get_computations_path(self, user_id: str | None = None) -> str:
        """Get path to computations directory.

        Args:
            user_id (str | None, optional): Id of user. Defaults to None.

        Returns:
            str: Returns path to computations directory of a given (users/guest) user.
        """

        if user_id is not None:
            path = self.workdir / "user" / user_id / "computations"
        else:
            path = self.workdir / "guest" / "computations"

        return str(path)

    def get_computation_path(
        self, computation_id: str, user_id: str | None = None
    ) -> str:
        """Get path to computation directory.

        Args:
            computation_id (str): Id of computation.
            user_id (str | None, optional): Id of user. Defaults to None.

        Returns:
            str: Returns path to computation directory of a given (users/guest) computation.
        """

        if user_id is not None:
            path = self.workdir / "user" / user_id / "computations" / computation_id
        else:
            path = self.workdir / "guest" / "computations" / computation_id

        return str(path)

    def get_inputs_path(self, computation_id: str, user_id: str | None = None) -> str:
        """Get path to inputs of a provided computation.

        Args:
            computation_id (str): Id of computation.
            user_id (str | None, optional): Id of user. Defaults to None.

        Returns:
            str: Returns path to input of a given (users/guest) computation.
        """

        if user_id is not None:
            path = (
                self.workdir
                / "user"
                / user_id
                / "computations"
                / computation_id
                / "input"
            )
        else:
            path = self.workdir / "guest" / "computations" / computation_id / "input"

        return str(path)

    def get_charges_path(self, computation_id: str, user_id: str | None = None) -> str:
        """Get path to charges directory of a provided computation.

        Args:
            computation_id (str): Id of the computation.
            file (str): Name of the file.
            user_id (str | None, optional): Id of the user. Defaults to None.

        Returns:
            str: Path to charges directory of a given (users/guest) computation.
        """

        if user_id is not None:
            path = (
                self.workdir
                / "user"
                / user_id
                / "computations"
                / computation_id
                / "charges"
            )
        else:
            path = self.workdir / "guest" / "computations" / computation_id / "charges"

        return str(path)

    def get_example_path(self, example_id: str) -> str:
        """Get path to example directory."""
        path = self.examples_dir / example_id
        return str(path)

    def prepare_inputs(
        self, user_id: str | None, computation_id: str, file_hashes: list[str]
    ) -> None:
        """Prepare input files for computation."""

        inputs_path = self.get_inputs_path(computation_id, user_id)
        files_path = self.get_file_storage_path(user_id)
        self.create_dir(inputs_path)
        self.create_dir(files_path)

        for file_hash in file_hashes:
            file_name = next(
                (
                    file
                    for file in self.listdir(files_path)
                    if self.parse_filename(file)[0] == file_hash
                ),
                None,
            )

            if not file_name:
                self.logger.warn(
                    f"File with hash {file_hash} not found in {inputs_path}, skipping."
                )
                continue

            src_path = str(Path(files_path) / file_name)
            dst_path = str(Path(inputs_path) / file_name)
            try:
                self.io.symlink(src_path, dst_path)
            except Exception as e:
                self.logger.warn(
                    f"Unable to create symlink from {src_path} to {dst_path}: {str(e)}"
                )

        # The directory does not keep the order of the request, which decides the names
        # of molecules that several files have. Each input is recorded once.
        recorded = set(self._recorded_input_hashes(computation_id, user_id))
        new = [h for h in dict.fromkeys(file_hashes) if h not in recorded]
        if new:
            self.io.touch(
                self._input_order_path(computation_id, user_id),
                "".join(f"{file_hash}\n" for file_hash in new),
            )

    def _input_order_path(self, computation_id: str, user_id: str | None) -> str:
        return str(Path(self.get_computation_path(computation_id, user_id)) / ".inputs")

    def get_input_hashes(self, computation_id: str, user_id: str | None = None) -> list[str]:
        """Hashes of the inputs of a computation, in the order they were requested.

        Inputs of a computation prepared before ACC recorded the order follow, by hash, so
        that their order is always the same.
        """

        inputs_path = self.get_inputs_path(computation_id, user_id)
        present = {self.parse_filename(file)[0] for file in self.listdir(inputs_path)}

        recorded = self._recorded_input_hashes(computation_id, user_id)
        ordered = [file_hash for file_hash in recorded if file_hash in present]
        return ordered + sorted(present - set(ordered))

    def _recorded_input_hashes(self, computation_id: str, user_id: str | None) -> list[str]:
        order_path = self._input_order_path(computation_id, user_id)
        if not self.io.path_exists(order_path):
            return []
        return list(dict.fromkeys(self.io.read(order_path).split()))

    def ensure_file_hashes_exist(
        self, file_hashes: list[str], user_id: str | None = None
    ) -> None:
        """Ensure all provided file hashes exist in storage."""

        missing_hashes = [
            file_hash for file_hash in file_hashes if self.get_filepath(file_hash, user_id) is None
        ]

        if not missing_hashes:
            return

        if len(missing_hashes) == 1:
            detail = f"File '{missing_hashes[0]}' not found."
        else:
            hashes = ", ".join(f"'{file_hash}'" for file_hash in missing_hashes)
            detail = f"Files not found: {hashes}."

        raise BadRequestError(status_code=status.HTTP_404_NOT_FOUND, detail=detail)


    def change_computation_state(
        self,
        user_id: str | None,
        computation_id: str,
        state: CalculationState,
        note: str = "",
    ) -> None:
        """Changes the computation state by creating a marking file."""

        charges_path = self.get_charges_path(computation_id, user_id)

        for possible_state in CalculationState:
            try:
                self.io.rm(str(Path(charges_path) / possible_state.value))
            except Exception:
                # file not found
                pass

        self.io.touch(str(Path(charges_path) / state.value), note)

    def fail_interrupted_computations(self) -> int:
        """Marks the computations that are still calculating as failed; returns their count.

        For the start of the API process: its calculations run in the process itself, so a
        computation in this state then is one that a former process did not finish, such
        as when it was killed for running out of memory. Its page would wait for good.
        """

        owners: list[str | None] = [None]
        users_path = str(self.workdir / "user")
        if self.io.path_exists(users_path):
            owners += self.io.listdir(users_path)

        count = 0
        for user_id in owners:
            computations_path = self.get_computations_path(user_id)
            if not self.io.path_exists(computations_path):
                continue
            for computation_id in self.io.listdir(computations_path):
                marker = (
                    Path(self.get_charges_path(computation_id, user_id))
                    / CalculationState.CALCULATING.value
                )
                if self.io.path_exists(str(marker)):
                    self.change_computation_state(
                        user_id, computation_id, CalculationState.FAILED, INTERRUPTED
                    )
                    count += 1
        return count

    def get_computation_state(
        self, user_id: str | None, computation_id: str
    ) -> tuple[CalculationState, str]:
        """Returns the computation state and the content of the state file (e.g. error)."""

        charges_path = self.get_charges_path(computation_id, user_id)
        possible_values = {state.value for state in CalculationState}

        dotfiles = [f for f in self.io.listdir(charges_path) if f.startswith(".")]

        for dotfile in dotfiles:
            if dotfile in possible_values:
                note = self.io.read(str(Path(charges_path) / dotfile))
                return CalculationState(dotfile), note

        error_msg = f"No valid computation state found at {charges_path}"
        self.logger.error(error_msg)
        raise ValueError(error_msg)

    async def store_configs(
        self,
        computation_id: str,
        configs: list[CalculationConfigDto],
        user_id: str | None = None,
    ) -> None:
        """Store configs for computation to a json file."""

        self.logger.info(f"Storing configs for computation. {computation_id}")

        try:
            path = Path(self.get_computation_path(computation_id, user_id))
            config_path = str(path / "configs.json")
            await self.io.write_file(
                config_path,
                json.dumps([config.model_dump() for config in configs], indent=4),
            )
        except Exception as e:
            self.logger.error(f"Unable to store configs: {traceback.format_exc()}")
            raise e

    def get_filepath(self, file_hash: str, user_id: str | None = None) -> str | None:
        """Get path to file with provided hash.

        Args:
            file_hash (str): File hash.
            user_id (str | None): User id.

        Returns:
            str: Path to file.
        """

        try:
            path = Path(self.get_file_storage_path(user_id))
            for file in self.listdir(str(path)):
                curr_hash, _ = self.parse_filename(file)
                if curr_hash == file_hash:
                    return str(path / file)

            return None
        except Exception as e:
            self.logger.error(f"Unable to get file path: {traceback.format_exc()}")
            raise e

    def get_last_modification(
        self, file_hash: str, user_id: str | None = None
    ) -> datetime.datetime | None:
        """Get last modification time of file with provided hash.

        Args:
            file_hash (str): File hash.
            user_id (str | None): User id.

        Returns:
            datetime.datetime | None: Last modification time.
        """

        try:
            path = self.get_filepath(file_hash, user_id)
            return self.io.last_modified(path)
        except Exception as e:
            self.logger.error(
                f"Unable to get last modification time: {traceback.format_exc()}"
            )
            raise e

    def get_file_size(self, file_hash: str, user_id: str | None) -> int | None:
        """Get size of file with provided hash.

        Args:
            file_hash (str): File hash.
            user_id (str | None): User id.

        Returns:
            int | None: File size.
        """

        try:
            path = self.get_filepath(file_hash, user_id)
            return self.io.file_size(path)
        except Exception as e:
            self.logger.error(f"Unable to get file size: {traceback.format_exc()}")
            raise e

    def free_guest_file_space(self, amount_to_free: int) -> None:
        """Free guest file space.

        Args:
            amount_to_free (int): Amount to free in bytes.
        """

        path = self.get_file_storage_path()

        self.logger.info(f"Freeing {amount_to_free} bytes of guest file space.")

        available_to_free = self.io.dir_size(path)
        has_to_free = self.guest_file_quota - available_to_free < amount_to_free

        if not has_to_free:
            self.logger.info("Guest file space is sufficient. No need to free space.")
            return

        if available_to_free < amount_to_free:
            # This case should not happen as max allowed file size is checked beforehand
            self.logger.error(
                f"Unable to free {amount_to_free} bytes of guest file space. "
                + f"Only {available_to_free} bytes available."
            )
            raise ValueError("Not enough space to free.")

        files = sorted(
            self.listdir(path), key=lambda x: self.io.last_modified(str(Path(path) / x))
        )

        while amount_to_free > 0 and len(files) > 0:
            file = files.pop(0)
            file_path = str(Path(path) / file)

            try:
                amount_to_free -= self.io.file_size(file_path)
                self.io.rm(file_path)
            except Exception as e:
                self.logger.error(
                    f"Unable to delete file {file_path}: {traceback.format_exc()}"
                )
                raise e

    def free_guest_compute_space(self) -> None:
        """Removes old computations to free guest compute space, if it exceeds the quota."""

        path = self.get_computations_path()

        available_to_free = self.io.dir_size(path)
        amount_to_free = available_to_free - self.guest_compute_quota

        if amount_to_free <= 0:
            self.logger.info(
                "Guest compute space is sufficient. No need to free space."
            )
            return

        self.logger.info(f"Freeing {amount_to_free} bytes of guest compute space.")

        computations = sorted(
            self.listdir(path), key=lambda x: self.io.last_modified(str(Path(path) / x))
        )

        while amount_to_free > 0 and len(computations) > 0:
            computation = computations.pop(0)
            computation_path = str(Path(path) / computation)

            try:
                amount_to_free -= self.io.dir_size(computation_path)
                self.io.rmdir(computation_path)
            except Exception as e:
                self.logger.error(
                    f"Unable to delete computation {computation_path}: {traceback.format_exc()}"
                )
                raise e

    def delete_computation(self, computation_id: str, user_id: str) -> None:
        """Delete the provided computation from the filesystem.

        Args:
            computation_id (str): Computation id.
            user_id (str): User id.

        Raises:
            e: Error deleting computation.
        """
        try:
            self.io.rmdir(self.get_computation_path(computation_id, user_id))
        except Exception as e:
            self.logger(
                f"Error deleting computation {computation_id}: {traceback.format_exc()}"
            )
            raise e

    def parse_filename(self, filename: str) -> Tuple[str, str]:
        """Parse filename to get file hash and name.

        Args:
            filename (str): Filename in format <sha256_hash>_<file_name>.

        Raises:
            ValueError: If filename is not in the correct format.

        Returns:
            Tuple[str, str]: Tuple with file hash and name.
        """

        sha256_hash_length = 64
        parts = filename.split("_", 1)

        if (len(parts) != 2) or (len(parts[0]) != sha256_hash_length):
            self.logger.error(
                f"Invalid filename format (<file_hash>_<file_name>): {filename}"
            )
            raise ValueError("Invalid filename format.")

        file_hash, file_name = parts

        return file_hash, file_name

    def get_quota(self, user_id: str | None = None) -> Tuple[int, int, int]:
        """Get user storage quota.

        Args:
            user_id (str): User id.

        Returns:
            Tuple[int, int, int]: Tuple with used space, available space and quota.
        """

        storage_dir = Path(self.get_storage_path(user_id))
        quota = (
            self.user_quota
            if user_id
            else self.guest_file_quota + self.guest_compute_quota
        )

        used_space = self.io.dir_size(storage_dir)
        available_space = quota - used_space

        return used_space, available_space, quota

    def ensure_upload_files_provided(self, files: list[UploadFile]) -> None:
        if len(files) == 0:
            raise BadRequestError(
                status_code=status.HTTP_400_BAD_REQUEST, detail="No files provided."
            )

    def ensure_upload_files_sizes_valid(self, files: list[UploadFile]) -> None:
        if any((file.size or 0) > self.max_file_size for file in files):
            max_file_size_mb = self.max_file_size / 1024 / 1024
            raise BadRequestError(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail="Unable to upload files. One or more files are too large. "
                + f"Maximum allowed size is {max_file_size_mb} MB.",
            )

        upload_size_b = sum((file.size or 0) for file in files)

        if upload_size_b > self.max_upload_size:
            max_upload_size_mb = self.max_upload_size / 1024 / 1024
            raise BadRequestError(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail="Unable to upload files. Maximum upload size exceeded. "
                + f"Maximum upload size is {max_upload_size_mb} MB.",
            )

    def ensure_uploaded_file_types_valid(self, files: list[UploadFile]) -> None:
        if not all(self._is_ext_valid(file.filename or "") for file in files):
            raise BadRequestError(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid file type. Allowed file types are {', '.join(ALLOWED_FILE_TYPES)}",
            )

    def ensure_quota_not_exceeded(
        self, upload_size_b: int, user_id: str | None = None
    ) -> None:
        if user_id is not None:
            _, available_b, quota_b = self.get_quota(user_id)

            if upload_size_b > available_b:
                quota_mb = quota_b / 1024 / 1024
                raise BadRequestError(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="Unable to upload files. Quota exceeded. "
                    + f"Maximum storage space is {quota_mb} MB.",
                )
        else:
            _, available, _ = self.get_quota()
            if upload_size_b > available:
                self.free_guest_file_space(upload_size_b)

    def _is_ext_valid(self, filename: str) -> bool:
        return any(filename.endswith(f".{ext}") for ext in ALLOWED_FILE_TYPES)

    def _ensure_env_set(self) -> None:
        if not self.workdir.name:
            raise EnvironmentError("ACC_DATA_DIR environment variable is not set.")

        if not self.examples_dir.name:
            raise EnvironmentError("ACC_EXAMPLES_DIR environment variable is not set.")

        if not self.user_quota:
            raise EnvironmentError(
                "ACC_USER_STORAGE_QUOTA_BYTES environment variable is not set."
            )

        if not self.guest_file_quota:
            raise EnvironmentError(
                "ACC_GUEST_FILE_STORAGE_QUOTA_BYTES environment variable is not set."
            )

        if not self.guest_compute_quota:
            raise EnvironmentError(
                "ACC_GUEST_COMPUTE_STORAGE_QUOTA_BYTES environment variable is not set."
            )

        if not self.max_file_size:
            raise EnvironmentError(
                "ACC_MAX_FILE_SIZE_BYTES environment variable is not set."
            )

        if not self.max_upload_size:
            raise EnvironmentError(
                "ACC_MAX_UPLOAD_SIZE_BYTES environment variable is not set."
            )
