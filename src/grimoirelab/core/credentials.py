# -*- coding: utf-8 -*-
#
# Copyright (C) GrimoireLab Contributors
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program. If not, see <http://www.gnu.org/licenses/>.
#

from __future__ import annotations

import os
import typing

from django.conf import settings
from grimoirelab_toolkit.credential_manager import (
    available_managers,
    create_credential_manager,
)

if typing.TYPE_CHECKING:
    from typing import Any

    from grimoirelab_toolkit.credential_manager import (
        CredentialManager,
        ManagerParameter,
        ManagerSpec,
    )


ENV_VAR_PREFIX = "GRIMOIRELAB"

SECRET_ARGUMENTS = frozenset(
    [
        "access_token",
        "api_key",
        "api_token",
        "bot_token",
        "password",
    ]
)
"""Arguments of the Perceval backends with secret values."""


def get_credential_manager() -> CredentialManager:
    """Create the credential manager set for GrimoireLab.

    The manager is the one defined in the setting
    `GRIMOIRELAB_CREDENTIAL_MANAGER`. The values of its parameters
    are read from the environment variables named
    `GRIMOIRELAB_<PREFIX>_<PARAMETER>`, where `<PREFIX>` is the
    prefix of the manager (e.g. `GRIMOIRELAB_OPENBAO_TOKEN`). These
    values aren't part of the settings, so secrets like tokens are
    never stored in them.

    :returns: a credential manager instance

    :raises ValueError: when the manager is not available or any
        of its required parameters is not set
    :raises CredentialManagerError: when the dependencies of the
        manager are not installed
    """
    name = settings.GRIMOIRELAB_CREDENTIAL_MANAGER
    spec = available_managers().get(name)

    config = {}

    if spec:
        for param in spec.parameters:
            config[param.name] = os.environ.get(credential_manager_env_var(spec, param))

    return create_credential_manager(name, **config)


def credential_manager_env_var(spec: ManagerSpec, param: ManagerParameter) -> str:
    """Name of the environment variable that sets a parameter of a manager."""

    return f"{ENV_VAR_PREFIX}_{spec.prefix}_{param.name}".upper()


def find_secret_arguments(args: dict[str, Any]) -> list[str]:
    """Find the arguments with secret values.

    Secrets, like tokens or passwords, can't be given as arguments
    of the tasks because they would be stored in GrimoireLab.
    They must be stored in the credential manager instead.

    :param args: arguments to check

    :returns: sorted list with the names of the secret arguments
    """
    return sorted(arg for arg in args if arg in SECRET_ARGUMENTS)
