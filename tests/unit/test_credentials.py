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

import os
import unittest.mock

from typing import Annotated

from django.test import SimpleTestCase, override_settings

from grimoirelab_toolkit.credential_manager import (
    CredentialManager,
    OpenBaoManager,
    Secret,
)

from grimoirelab.core.credentials import find_secret_arguments, get_credential_manager


class MockedCredentialManager(CredentialManager):
    """Credential manager for testing"""

    NAME = "mocked"
    TITLE = "Mocked"
    PREFIX = "mocked"

    def __init__(
        self,
        url: Annotated[str, "Mocked URL"],
        token: Annotated[str, Secret("Mocked token")],
        region: Annotated[str, "Mocked region"] = "local",
    ):
        self.url = url
        self.token = token
        self.region = region

    def get_secret(self, secret_name):
        return {}

    def extract_field(self, secret, field_name):
        return None


@override_settings(GRIMOIRELAB_CREDENTIAL_MANAGER="mocked")
class TestGetCredentialManager(SimpleTestCase):
    """Unit tests for get_credential_manager"""

    @unittest.mock.patch.dict(
        os.environ,
        {
            "GRIMOIRELAB_MOCKED_URL": "https://example.com",
            "GRIMOIRELAB_MOCKED_TOKEN": "abcd",
            "GRIMOIRELAB_MOCKED_REGION": "europe",
        },
    )
    def test_manager(self):
        """Test if the manager is created with the values of the environment"""

        manager = get_credential_manager()

        self.assertIsInstance(manager, MockedCredentialManager)
        self.assertEqual(manager.url, "https://example.com")
        self.assertEqual(manager.token, "abcd")
        self.assertEqual(manager.region, "europe")

    @unittest.mock.patch.dict(
        os.environ,
        {
            "GRIMOIRELAB_MOCKED_URL": "https://example.com",
            "GRIMOIRELAB_MOCKED_TOKEN": "abcd",
        },
    )
    def test_default_values(self):
        """Test if the default values are used for parameters not set"""

        manager = get_credential_manager()

        self.assertEqual(manager.region, "local")

    @unittest.mock.patch.dict(os.environ, {"GRIMOIRELAB_MOCKED_URL": "https://example.com"})
    def test_missing_parameters(self):
        """Test if it fails when a required parameter is not set"""

        with self.assertRaisesRegex(ValueError, "Missing parameters .+: token"):
            get_credential_manager()

    @override_settings(GRIMOIRELAB_CREDENTIAL_MANAGER="openbao")
    @unittest.mock.patch.dict(
        os.environ,
        {
            "GRIMOIRELAB_OPENBAO_URL": "https://openbao.example.com",
            "GRIMOIRELAB_OPENBAO_TOKEN": "abcd",
            "GRIMOIRELAB_OPENBAO_MOUNT_POINT": "grimoirelab",
        },
    )
    @unittest.mock.patch("grimoirelab_toolkit.credential_manager.hc_manager.hvac")
    def test_openbao(self, mock_hvac):
        """Test if an OpenBao manager is created with its environment variables"""

        manager = get_credential_manager()

        self.assertIsInstance(manager, OpenBaoManager)
        self.assertEqual(manager.mount_point, "grimoirelab")
        mock_hvac.Client.assert_called_once_with(
            url="https://openbao.example.com", token="abcd", verify=None
        )

    @override_settings(GRIMOIRELAB_CREDENTIAL_MANAGER="unknown")
    def test_unknown_manager(self):
        """Test if it fails when the manager is not available"""

        with self.assertRaisesRegex(ValueError, "Unknown credential manager: 'unknown'"):
            get_credential_manager()


class TestFindSecretArguments(SimpleTestCase):
    """Unit tests for find_secret_arguments"""

    def test_secret_arguments(self):
        """Test if the arguments with secrets are found"""

        args = {
            "owner": "example",
            "password": "1234",
            "api_token": ["abcd", "efgh"],
            "user": "jdoe",
            "access_token": "ijkl",
            "api_key": "mnop",
            "bot_token": "qrst",
        }

        secrets = find_secret_arguments(args)

        self.assertListEqual(
            secrets, ["access_token", "api_key", "api_token", "bot_token", "password"]
        )

    def test_no_secret_arguments(self):
        """Test if no arguments are found when there are no secrets"""

        args = {
            "owner": "example",
            "repository": "repo",
            "user": "jdoe",
            "secret_name": "grimoirelab/github",
        }

        self.assertListEqual(find_secret_arguments(args), [])
