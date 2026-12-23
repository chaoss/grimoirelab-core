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

from django.test import TestCase
from django.db.models import ProtectedError
from django.db.utils import IntegrityError

from grimoirelab.core.datasources.models import (
    Credential,
    Repository,
    Ecosystem,
    Project,
    DataSet,
)
from grimoirelab.core.scheduler.tasks.models import EventizerTask


class CredentialModelTest(TestCase):
    """Unit tests for Credential model"""

    def test_create_credential(self):
        """Test creating a credential"""

        credential = Credential.objects.create(secret_name="grimoirelab/github")
        self.assertEqual(credential.secret_name, "grimoirelab/github")

    def test_unique_secret_name(self):
        """Test that two credentials can't have the same secret name"""

        Credential.objects.create(secret_name="grimoirelab/github")
        with self.assertRaises(IntegrityError):
            Credential.objects.create(secret_name="grimoirelab/github")

    def test_repository_credential(self):
        """Test linking a credential to repositories"""

        credential = Credential.objects.create(secret_name="grimoirelab/github")
        repository = Repository.objects.create(
            uuid="ABCD",
            uri="https://github.com/example/repo",
            datasource_type="github",
            credential=credential,
        )

        self.assertEqual(repository.credential, credential)
        self.assertListEqual(list(credential.repositories.all()), [repository])

    def test_delete_credential_in_use(self):
        """Test that a credential used by a repository can't be deleted"""

        credential = Credential.objects.create(secret_name="grimoirelab/github")
        Repository.objects.create(
            uuid="ABCD",
            uri="https://github.com/example/repo",
            datasource_type="github",
            credential=credential,
        )

        with self.assertRaises(ProtectedError):
            credential.delete()


class RepositoryModelTest(TestCase):
    """Unit tests for Repository model"""

    def test_create_repository(self):
        """Test creating a repository"""

        repository = Repository.objects.create(
            uuid="ABCD", uri="http://example.com", datasource_type="type1"
        )
        self.assertEqual(repository.uuid, "ABCD")
        self.assertEqual(repository.uri, "http://example.com")
        self.assertEqual(repository.datasource_type, "type1")
        self.assertIsNone(repository.credential)

    def test_unique_together_constraint(self):
        """Test the unique_together constraint"""

        Repository.objects.create(uuid="ABCD", uri="http://example.com", datasource_type="type1")
        with self.assertRaises(IntegrityError):
            Repository.objects.create(
                uuid="EFGH", uri="http://example.com", datasource_type="type1"
            )


class EcosystemModelTest(TestCase):
    """Unit tests for the Ecosystem model"""

    def test_create_ecosystem(self):
        """Test creating an ecosystem"""
        ecosystem = Ecosystem.objects.create(
            name="example-ecosystem", title="Example Ecosystem", description="lorem ipsum"
        )
        self.assertEqual(ecosystem.name, "example-ecosystem")
        self.assertEqual(ecosystem.title, "Example Ecosystem")
        self.assertEqual(ecosystem.description, "lorem ipsum")

    def test_unique_name(self):
        """Test the unique contraint"""

        Ecosystem.objects.create(
            name="example-ecosystem", title="Example Ecosystem", description="lorem ipsum"
        )
        with self.assertRaises(IntegrityError):
            Ecosystem.objects.create(name="example-ecosystem")


class ProjectModelTest(TestCase):
    """Unit tests for the Project model"""

    def test_create_project(self):
        """Test creating a project"""

        ecosystem = Ecosystem.objects.create(name="example-ecosystem")
        project = Project.objects.create(
            name="example-project", title="Example Project", ecosystem=ecosystem
        )
        self.assertEqual(project.name, "example-project")
        self.assertEqual(project.title, "Example Project")
        self.assertEqual(project.ecosystem, ecosystem)
        self.assertEqual(project.parent_project, None)

    def test_parent_project(self):
        """Test creating a project with a parent project"""

        ecosystem = Ecosystem.objects.create(name="example-ecosystem")
        parent_project = Project.objects.create(name="example-project", ecosystem=ecosystem)
        project = Project.objects.create(
            name="child-project",
            title="Example Project",
            ecosystem=ecosystem,
            parent_project=parent_project,
        )
        self.assertEqual(project.name, "child-project")
        self.assertEqual(project.title, "Example Project")
        self.assertEqual(project.ecosystem, ecosystem)
        self.assertEqual(project.parent_project, parent_project)
        self.assertEqual(len(project.subprojects.all()), 0)

        self.assertEqual(parent_project.name, "example-project")
        self.assertEqual(parent_project.title, None)
        self.assertEqual(parent_project.ecosystem, ecosystem)
        self.assertEqual(parent_project.parent_project, None)
        self.assertEqual(len(parent_project.subprojects.all()), 1)
        self.assertEqual(parent_project.subprojects.get(), project)

    def test_unique_together(self):
        """Test the unique together constraint"""

        ecosystem = Ecosystem.objects.create(name="example-ecosystem")
        Project.objects.create(name="example-project", title="Example Project", ecosystem=ecosystem)
        with self.assertRaises(IntegrityError):
            Project.objects.create(name="example-project", ecosystem=ecosystem)


class DataSetModelTest(TestCase):
    """Unit tests for the DataSet model"""

    def setUp(self):
        ecosystem = Ecosystem.objects.create(
            name="example-ecosystem", title="Example Ecosystem", description="lorem ipsum"
        )
        self.project = Project.objects.create(name="example-project", ecosystem=ecosystem)
        self.repository = Repository.objects.create(
            uri="http://example.com", datasource_type="type1"
        )
        self.task = EventizerTask.create_task(
            task_args={"uri": "uri"},
            job_interval=86400,
            job_max_retries=3,
            datasource_type="git",
            datasource_category="commit",
        )

    def test_create_dataset(self):
        """Test creating a dataset"""

        dataset = DataSet.objects.create(
            project=self.project, repository=self.repository, category="category1", task=self.task
        )
        self.assertEqual(dataset.repository, self.repository)
        self.assertEqual(dataset.project, self.project)
        self.assertEqual(dataset.category, "category1")
        self.assertEqual(dataset.task, self.task)

    def test_unique_together_constraint(self):
        """Test the unique_together constraint"""

        DataSet.objects.create(
            project=self.project, repository=self.repository, category="category1", task=self.task
        )
        with self.assertRaises(IntegrityError):
            DataSet.objects.create(
                project=self.project,
                repository=self.repository,
                category="category1",
                task=self.task,
            )

    def test_dataset_without_task(self):
        """Test creating a dataset without a task"""

        dataset = DataSet.objects.create(
            project=self.project, repository=self.repository, category="category1", task=None
        )
        self.assertIsNone(dataset.task)
