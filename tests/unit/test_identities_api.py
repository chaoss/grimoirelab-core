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

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase


IDENTITIES_API_URL = "/api/v1/identities/"

TOKEN_AUTH_MUTATION = """
mutation tokenAuth($username: String!, $password: String!) {
  tokenAuth(username: $username, password: $password) {
    token
  }
}
"""

ORGANIZATIONS_QUERY = """
query {
  organizations {
    entities {
      name
    }
  }
}
"""

ADD_ORGANIZATION_MUTATION = """
mutation {
  addOrganization(name: "Example") {
    organization {
      name
    }
  }
}
"""


class IdentitiesAPIJWTAuthenticationTest(TestCase):
    """Unit tests for the identities API with JWT authentication"""

    def setUp(self):
        self.user = get_user_model().objects.create_user(username="test", password="secret")

    def _get_token(self):
        response = self.client.post(
            IDENTITIES_API_URL,
            {
                "query": TOKEN_AUTH_MUTATION,
                "variables": {"username": "test", "password": "secret"},
            },
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)

        result = response.json()
        self.assertNotIn("errors", result)

        return result["data"]["tokenAuth"]["token"]

    def _execute(self, query, token):
        return self.client.post(
            IDENTITIES_API_URL,
            {"query": query},
            content_type="application/json",
            HTTP_AUTHORIZATION=f"JWT {token}",
        )

    def test_query(self):
        """Test running a query authenticated with a JWT token"""

        token = self._get_token()

        response = self._execute(ORGANIZATIONS_QUERY, token)
        self.assertEqual(response.status_code, 200)

        result = response.json()
        self.assertNotIn("errors", result)
        self.assertEqual(result["data"]["organizations"]["entities"], [])

    def test_mutation(self):
        """Test running a mutation authenticated with a JWT token"""

        permission = Permission.objects.get(
            content_type__app_label="core",
            codename="add_organization",
        )
        self.user.user_permissions.add(permission)

        token = self._get_token()

        response = self._execute(ADD_ORGANIZATION_MUTATION, token)
        self.assertEqual(response.status_code, 200)

        result = response.json()
        self.assertNotIn("errors", result)
        self.assertEqual(result["data"]["addOrganization"]["organization"]["name"], "Example")

    def test_invalid_token(self):
        """Test whether a request with an invalid JWT token fails"""

        response = self._execute(ORGANIZATIONS_QUERY, "invalid-token")

        result = response.json()
        self.assertIsNone(result["data"]["organizations"])
        self.assertEqual(result["errors"][0]["message"], "Error decoding signature")
