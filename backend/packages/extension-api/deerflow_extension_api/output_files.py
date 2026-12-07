"""Create-only files in the current authenticated model-tool thread."""

from collections.abc import Mapping
from typing import Protocol


class OutputFiles(Protocol):
    async def publish(self, files: Mapping[str, bytes]) -> Mapping[str, str]:
        """Publish up to eight files/8 MiB in a fresh outputs directory.

        Keys are plain filenames, values exact bytes; returned values are sandbox
        virtual paths. The host binds owner/thread/run, checks write_file policy,
        synchronizes remote sandboxes, drains cancellation and revokes this handle
        when the tool returns. No caller-selected identity, directory or overwrite.
        Failed publication returns no receipt; partial unreferenced files may remain.
        """
        ...
