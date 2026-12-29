"""The desk boxes' programs, so boB can update a box over Wi-Fi. box/tools/release.sh puts them in releases/VERSION."""

import logging
import re
from pathlib import Path

from buddy import VERSION

log = logging.getLogger("buddy.firmware")

_FOLDER = Path(__file__).parent.parent / "releases"
_BEFORE = 8192  # bytes in the file ahead of the program itself. They only matter when loading it by USB


#: What people call each kind of box.
MODELS = {"freenove_esp32-s3_black_3-5in": 'Freenove 3.5", black', "freenove_esp32-s3_black_2-8in": 'Freenove 2.8", black'}


def _path(model: str) -> Path | None:
    path = _FOLDER / VERSION / f"boB-{VERSION}-{model}-update-0xe000.bin"
    return path if re.fullmatch(r"[\w-]{1,60}", model, re.ASCII) and path.is_file() else None


def exists(model: str) -> bool:
    return _path(model) is not None


def program(model: str) -> bytes | None:
    """The program for this kind of box, if there is one and it's the server's own version."""
    path = _path(model)
    if path is None:
        return None
    data = path.read_bytes()[_BEFORE:]
    # The program says this when it starts. Checked so an old or mixed-up file is never sent, over and over.
    if data[:1] != b"\xe9" or f"boB's box, {model}, version {VERSION}. ".encode() not in data:
        log.warning("%s isn't version %s for that box, so it can't be updated from here. Run box/tools/release.sh", path.name, VERSION)
        return None
    return data
