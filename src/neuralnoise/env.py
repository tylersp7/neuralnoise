"""The settings read from a ``.env`` file.

The file is found from the folder a command runs in, which may not be the user's own (a
cloned repository, a downloaded archive). So it only supplies keys, sign-ins and
NeuralNoise's own ``NN_`` settings. A provider's address or a proxy could send the
user's key to someone else, so those have to be set in the environment.
"""

import os
import re

import typer
from dotenv import dotenv_values, find_dotenv

_ALLOWED = re.compile(
    r"NN_\w+|\w+_(KEY|KEY_ID|TOKEN|USERNAME|PASSWORD)|AWS_BEARER_TOKEN_BEDROCK"
)


def is_allowed(name: str) -> bool:
    """Whether a ``.env`` file may set the variable ``name``."""
    return _ALLOWED.fullmatch(name) is not None


def load_env() -> None:
    """Add the settings of the ``.env`` in the current folder, or in the nearest folder
    above it, to the environment. Variables that are already set stay as they are, and
    values are taken as written, without expanding ``${NAME}``."""
    path = find_dotenv(usecwd=True)
    if not path:
        return
    ignored = []
    for name, value in dotenv_values(path, interpolate=False).items():
        if value is None or name in os.environ:
            continue
        if is_allowed(name):
            os.environ[name] = value
        else:
            ignored.append(name)
    if ignored:
        typer.secho(
            f"Not read from {path}: {', '.join(ignored)}. That file is only used for "
            "keys, sign-ins and NN_ settings; set the others in your shell.",
            fg=typer.colors.YELLOW,
            err=True,
        )
