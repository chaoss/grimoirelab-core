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

import unittest.mock

import datetime
import django.db
import django_rq.workers
import rq.executions
import rq.job

import grimoirelab_toolkit.datetime

from grimoirelab.core.scheduler.db import find_job
from grimoirelab.core.scheduler.errors import NotFoundError
from grimoirelab.core.scheduler.models import (
    Task,
    SchedulerStatus,
    register_task_model,
    GRIMOIRELAB_TASK_MODELS,
)
from grimoirelab.core.scheduler.scheduler import (
    schedule_task,
    cancel_task,
    maintain_tasks,
    reschedule_task,
    _enqueue_task,
    _on_success_callback,
    _on_failure_callback,
)

from ..base import GrimoireLabTestCase


class SchedulerTestTask(Task):
    """Class for testing purposes"""

    TASK_TYPE = "test_task"

    def prepare_job_parameters(self):
        return self.task_args

    def can_be_retried(self):
        return True

    @property
    def default_job_queue(self):
        return "testing"

    @staticmethod
    def job_function(*args, **kwargs):
        def add_numbers(a, b):
            return a + b

        return add_numbers(*args, **kwargs)

    @staticmethod
    def on_success_callback(*args, **kwargs):
        def on_success(job, connection, result, *args, **kwargs):
            job_db = find_job(job.id)
            job_db.save_run(SchedulerStatus.COMPLETED, progress=result)

        return on_success(*args, **kwargs)

    @staticmethod
    def on_failure_callback(*args, **kwargs):
        def on_failure(job, connection, t, value, traceback):
            job_db = find_job(job.id)
            job_db.save_run(SchedulerStatus.FAILED, progress=t)

        return on_failure(*args, **kwargs)


class OnSuccessCallbackTestTask(Task):
    """Class for testing on success callback calls"""

    TASK_TYPE = "callback_test_task"

    def prepare_job_parameters(self):
        return self.task_args

    def can_be_retried(self):
        return True

    @property
    def default_job_queue(self):
        return "testing"

    @staticmethod
    def job_function(*args, **kwargs):
        def add_numbers(a, b):
            return a + b

        return add_numbers(*args, **kwargs)

    @staticmethod
    def on_success_callback(*args, **kwargs):
        return _on_success_callback(*args, **kwargs)

    @staticmethod
    def on_failure_callback(*args, **kwargs):
        return _on_failure_callback(*args, **kwargs)


class OnFailureCallbackTestTask(Task):
    """Class for testing on failure callback calls"""

    TASK_TYPE = "failure_test_task"

    def prepare_job_parameters(self):
        return self.task_args

    def can_be_retried(self):
        return True

    @property
    def default_job_queue(self):
        return "testing"

    @staticmethod
    def job_function(*args, **kwargs):
        raise Exception("Error")

    @staticmethod
    def on_success_callback(*args, **kwargs):
        return _on_success_callback(*args, **kwargs)

    @staticmethod
    def on_failure_callback(job, connection, t, value, traceback, *args, **kwargs):
        job.progress = str(t)
        return _on_failure_callback(job, connection, t, value, traceback, *args, **kwargs)


class TestScheduleTask(GrimoireLabTestCase):
    """Unit tests for scheduling tasks"""

    def setUp(self):
        GRIMOIRELAB_TASK_MODELS.clear()
        task_class, job_class = register_task_model("test_task", SchedulerTestTask)

        def cleanup_test_model():
            GRIMOIRELAB_TASK_MODELS.clear()
            with django.db.connection.schema_editor() as schema_editor:
                schema_editor.delete_model(job_class)
                schema_editor.delete_model(task_class)

        with django.db.connection.schema_editor() as schema_editor:
            schema_editor.create_model(task_class)
            schema_editor.create_model(job_class)

        self.addCleanup(cleanup_test_model)
        super().setUp()

    def test_schedule_task(self):
        """A task is enqueued and a job is created and executed"""

        task_args = {
            "a": 1,
            "b": 2,
        }

        # Enqueue the task
        enqueued_at = grimoirelab_toolkit.datetime.datetime_utcnow()
        task = schedule_task("test_task", task_args)

        # Check if a new job is created and the task is enqueued
        self.assertEqual(task.status, SchedulerStatus.ENQUEUED)
        self.assertGreaterEqual(task.scheduled_at, enqueued_at)

        # Run the job
        before_run_call_dt = grimoirelab_toolkit.datetime.datetime_utcnow()
        worker = django_rq.workers.get_worker("testing")
        processed = worker.work(burst=True, with_scheduler=True)
        after_run_call_dt = grimoirelab_toolkit.datetime.datetime_utcnow()

        self.assertEqual(processed, True)

        # Check task and task state after execution
        task.refresh_from_db()
        self.assertEqual(task.status, SchedulerStatus.COMPLETED)
        self.assertEqual(task.runs, 1)
        self.assertEqual(task.failures, 0)
        self.assertGreater(task.last_run, before_run_call_dt)
        self.assertLess(task.last_run, after_run_call_dt)

    def test_schedule_task_parameters(self):
        """Task parameters are correctly set"""

        task_args = {
            "a": 1,
            "b": 2,
        }

        task = schedule_task(
            "test_task", task_args, job_interval=360, job_max_retries=10, burst=True
        )

        # Check initial state of the task
        self.assertEqual(task.task_id, f"grimoire:task:{task.uuid}")
        self.assertEqual(task.task_args, task_args)
        self.assertEqual(task.job_interval, 360)
        self.assertEqual(task.job_max_retries, 10)
        self.assertEqual(task.burst, True)

    def test_enqueue_task(self):
        """A task is enqueued and a job is created and executed using _enqueue_task"""

        task_args = {
            "a": 1,
            "b": 2,
        }
        task = SchedulerTestTask.create_task(task_args, 360, 10)

        # Check initial state of the task
        self.assertEqual(task.task_id, f"grimoire:task:{task.uuid}")
        self.assertEqual(task.status, SchedulerStatus.NEW)
        self.assertEqual(task.task_args, task_args)
        self.assertEqual(task.job_interval, 360)
        self.assertEqual(task.job_max_retries, 10)
        self.assertEqual(task.burst, False)

        # Enqueue the task
        enqueued_at = grimoirelab_toolkit.datetime.datetime_utcnow()
        job = _enqueue_task(task, scheduled_at=None)

        # Check if a new job is created and the task is enqueued
        self.assertEqual(task.status, SchedulerStatus.ENQUEUED)
        self.assertEqual(job.job_num, 1)
        self.assertEqual(job.queue, "testing")
        self.assertEqual(job.task, task)
        self.assertGreaterEqual(job.scheduled_at, enqueued_at)

        # Run the job
        before_run_call_dt = grimoirelab_toolkit.datetime.datetime_utcnow()
        worker = django_rq.workers.get_worker(job.queue)
        processed = worker.work(burst=True, with_scheduler=True)
        after_run_call_dt = grimoirelab_toolkit.datetime.datetime_utcnow()

        self.assertEqual(processed, True)

        # Check task and task state after execution
        task.refresh_from_db()
        self.assertEqual(task.status, SchedulerStatus.COMPLETED)
        self.assertEqual(task.runs, 1)
        self.assertEqual(task.failures, 0)
        self.assertGreater(task.last_run, before_run_call_dt)
        self.assertLess(task.last_run, after_run_call_dt)

        # Check job state after execution
        job.refresh_from_db()
        self.assertEqual(job.status, SchedulerStatus.COMPLETED)
        self.assertEqual(job.progress, 3)
        self.assertGreater(job.finished_at, before_run_call_dt)
        self.assertLess(job.finished_at, after_run_call_dt)
        self.assertGreater(job.started_at, before_run_call_dt)
        self.assertLess(job.started_at, job.finished_at)

    @unittest.mock.patch("django_rq.get_queue")
    def test_error_enqueuing_task(self, mock_get_queue):
        """An exception is raised when an error occurs enqueuing the task"""

        mock_get_queue.side_effect = Exception("Error getting queue")

        with self.assertRaisesRegex(Exception, "Error getting queue"):
            task_args = {
                "a": 1,
                "b": 2,
            }
            task = SchedulerTestTask.create_task(task_args, 360, 10)
            _enqueue_task(task, scheduled_at=None)

    def test_enqueue_task_now(self):
        """Jobs scheduled to run now are added to the queue directly"""

        task_args = {
            "a": 1,
            "b": 2,
        }
        task = SchedulerTestTask.create_task(task_args, 360, 10)
        job = _enqueue_task(task, scheduled_at=None)

        queue_rq = django_rq.get_queue(job.queue)

        self.assertIn(job.uuid, queue_rq.job_ids)
        self.assertNotIn(job.uuid, queue_rq.scheduled_job_registry.get_job_ids())

        job_rq = rq.job.Job.fetch(job.uuid, connection=queue_rq.connection)
        self.assertEqual(job_rq.get_status(), rq.job.JobStatus.QUEUED)

    def test_enqueue_task_future(self):
        """Jobs scheduled to run in the future are added to the scheduled registry"""

        task_args = {
            "a": 1,
            "b": 2,
        }
        scheduled_at = datetime.datetime(2100, 1, 1, tzinfo=datetime.timezone.utc)

        task = SchedulerTestTask.create_task(task_args, 360, 10)
        job = _enqueue_task(task, scheduled_at=scheduled_at)

        queue_rq = django_rq.get_queue(job.queue)

        self.assertNotIn(job.uuid, queue_rq.job_ids)
        self.assertIn(job.uuid, queue_rq.scheduled_job_registry.get_job_ids())

        job_rq = rq.job.Job.fetch(job.uuid, connection=queue_rq.connection)
        self.assertEqual(job_rq.get_status(), rq.job.JobStatus.SCHEDULED)


class TestMaintainTasks(GrimoireLabTestCase):
    """Class for testing the maintenance of tasks"""

    def setUp(self):
        GRIMOIRELAB_TASK_MODELS.clear()
        task_class_sched, job_class_sched = register_task_model("test_task", SchedulerTestTask)
        task_class_callback, job_class_callback = register_task_model(
            "callback_test_task", OnSuccessCallbackTestTask
        )

        def cleanup_test_model():
            GRIMOIRELAB_TASK_MODELS.clear()
            with django.db.connection.schema_editor() as schema_editor:
                schema_editor.delete_model(job_class_sched)
                schema_editor.delete_model(task_class_sched)
                schema_editor.delete_model(job_class_callback)
                schema_editor.delete_model(task_class_callback)

        with django.db.connection.schema_editor() as schema_editor:
            schema_editor.create_model(task_class_sched)
            schema_editor.create_model(job_class_sched)
            schema_editor.create_model(task_class_callback)
            schema_editor.create_model(job_class_callback)

        self.addCleanup(cleanup_test_model)
        super().setUp()

    def test_maintain_tasks_reschedule(self):
        """Tasks with inconsistent state are re-scheduled"""

        task_args = {
            "a": 1,
            "b": 2,
        }

        task1 = schedule_task("test_task", task_args)
        task2 = schedule_task("test_task", task_args)

        # Delete one of the jobs manually to create the inconsistent state
        job_db = task2.jobs.first()
        job_rq = rq.job.Job.fetch(job_db.uuid, connection=django_rq.get_connection())
        job_rq.delete()

        # Run the maintenance tasks
        before_dt = grimoirelab_toolkit.datetime.datetime_utcnow()
        maintain_tasks()
        after_dt = grimoirelab_toolkit.datetime.datetime_utcnow()

        # Check if jobs were re-scheduled

        # Task1 wasn't re-scheduled
        job_db = task1.jobs.first()
        self.assertLessEqual(job_db.last_modified, before_dt)
        self.assertLessEqual(job_db.last_modified, after_dt)

        # Task2 was re-scheduled
        job_db = task2.jobs.first()
        self.assertGreaterEqual(job_db.last_modified, before_dt)
        self.assertLessEqual(job_db.last_modified, after_dt)
        self.assertEqual(job_db.status, SchedulerStatus.CANCELED)

        # Task2 has a new job
        self.assertEqual(task2.jobs.count(), 2)
        job_db = task2.jobs.last()
        self.assertEqual(job_db.status, SchedulerStatus.ENQUEUED)

        job_rq = rq.job.Job.fetch(job_db.uuid, connection=django_rq.get_connection())
        self.assertEqual(job_rq.id, job_db.uuid)

    def test_maintain_tasks_reschedule_multiple_jobs(self):
        """Tasks with multiple finished jobs are re-scheduled

        The task uses 'job_interval=0', so every time a job finishes,
        the next job is added to the queue directly to run immediately.
        A burst worker only stops when the queue is empty, so it would
        run jobs forever. 'max_jobs' limits the number of jobs the
        worker runs.
        """

        task_args = {
            "a": 1,
            "b": 2,
        }

        # Limit the jobs to run because they are re-scheduled immediately
        task = schedule_task("callback_test_task", task_args, job_interval=0)
        worker = django_rq.workers.get_worker(task.default_job_queue)
        worker.work(burst=True, with_scheduler=True, max_jobs=3)

        # Three jobs were processed and one is still pending
        self.assertEqual(task.jobs.count(), 4)

        # Delete the last jobs manually to create the inconsistent state
        job_db = task.jobs.last()
        job_rq = rq.job.Job.fetch(job_db.uuid, connection=django_rq.get_connection())
        job_rq.delete()

        # Run the maintenance tasks
        before_dt = grimoirelab_toolkit.datetime.datetime_utcnow()
        maintain_tasks()
        after_dt = grimoirelab_toolkit.datetime.datetime_utcnow()

        # Task was re-scheduler
        job_db = task.jobs.last()
        self.assertGreaterEqual(job_db.last_modified, before_dt)
        self.assertLessEqual(job_db.last_modified, after_dt)

        # New job was created
        job_rq = rq.job.Job.fetch(job_db.uuid, connection=django_rq.get_connection())
        self.assertEqual(job_rq.id, job_db.uuid)

        worker.work(burst=True, with_scheduler=True, max_jobs=1)
        self.assertEqual(task.jobs.count(), 6)

    def test_maintain_tasks_reschedule_expired_scheduled_at(self):
        """Tasks with inconsistent state with expired scheduled time are re-scheduled with current time"""

        task_args = {
            "a": 1,
            "b": 2,
        }

        before_dt = grimoirelab_toolkit.datetime.datetime_utcnow()
        task = schedule_task("test_task", task_args)
        before_dt = grimoirelab_toolkit.datetime.datetime_utcnow()

        # Delete job manually to create the inconsistent state
        job_db = task.jobs.first()
        job_rq = rq.job.Job.fetch(job_db.uuid, connection=django_rq.get_connection())
        job_rq.delete()

        # Run the maintenance tasks
        before_dt = grimoirelab_toolkit.datetime.datetime_utcnow()
        maintain_tasks()
        after_dt = grimoirelab_toolkit.datetime.datetime_utcnow()

        # Check if jobs were re-scheduled with a different time
        job_db = task.jobs.last()
        self.assertLessEqual(task.scheduled_at, before_dt)
        self.assertLessEqual(task.scheduled_at, after_dt)

        job_rq = rq.job.Job.fetch(job_db.uuid, connection=django_rq.get_connection())
        self.assertEqual(job_rq.id, job_db.uuid)

    def test_maintain_tasks_reschedule_non_expired_scheduled_at(self):
        """Tasks with inconsistent state are re-scheduled keeping the same scheduled time"""

        task_args = {
            "a": 1,
            "b": 2,
        }
        schedule_time = datetime.datetime(2100, 1, 1, tzinfo=datetime.timezone.utc)

        task = SchedulerTestTask.create_task(task_args, 360, 10)
        job_db = _enqueue_task(task, scheduled_at=schedule_time)

        # Delete job manually to create the inconsistent state
        job_rq = rq.job.Job.fetch(job_db.uuid, connection=django_rq.get_connection())
        job_rq.delete()

        # Run the maintenance tasks
        maintain_tasks()

        # Check if jobs were re-scheduled with a different time
        job_db = task.jobs.last()
        self.assertLessEqual(task.scheduled_at, schedule_time)

        job_rq = rq.job.Job.fetch(job_db.uuid, connection=django_rq.get_connection())
        self.assertEqual(job_rq.id, job_db.uuid)

    def test_maintain_tasks_reschedule_no_scheduled_at(self):
        """Tasks with inconsistent state and no scheduled time are re-scheduled"""

        task_args = {
            "a": 1,
            "b": 2,
        }

        task = SchedulerTestTask.create_task(task_args, 360, 10)
        job_db = _enqueue_task(task)

        # Delete job manually and remove the scheduled time
        job_rq = rq.job.Job.fetch(job_db.uuid, connection=django_rq.get_connection())
        job_rq.delete()
        task.scheduled_at = None
        task.save()

        # Run the maintenance tasks
        before_dt = grimoirelab_toolkit.datetime.datetime_utcnow()
        maintain_tasks()

        # The task was re-scheduled with the current time
        task.refresh_from_db()
        self.assertGreaterEqual(task.scheduled_at, before_dt)
        self.assertEqual(task.jobs.count(), 2)

    def test_maintain_tasks_running_job(self):
        """Jobs running on a worker are not re-scheduled"""

        task_args = {
            "a": 1,
            "b": 2,
        }

        task = schedule_task("test_task", task_args)
        job_db = task.jobs.first()

        # Start the job as a worker does
        connection = django_rq.get_connection()

        job_rq = rq.job.Job.fetch(job_db.uuid, connection=connection)
        with connection.pipeline() as pipeline:
            rq.executions.Execution.create(job_rq, ttl=600, pipeline=pipeline)
            job_rq.set_status(rq.job.JobStatus.STARTED, pipeline=pipeline)
            pipeline.execute()

        # Run the maintenance tasks
        maintain_tasks()

        # The job wasn't canceled and no new jobs were created
        job_db.refresh_from_db()
        self.assertEqual(job_db.status, SchedulerStatus.ENQUEUED)
        self.assertEqual(task.jobs.count(), 1)

    def test_maintain_tasks_started_job_no_executions(self):
        """Jobs started without any execution are re-scheduled"""

        task_args = {
            "a": 1,
            "b": 2,
        }

        task = schedule_task("test_task", task_args)
        job_db = task.jobs.first()

        # Set the job as started but without executions
        connection = django_rq.get_connection()

        job_rq = rq.job.Job.fetch(job_db.uuid, connection=connection)
        job_rq.set_status(rq.job.JobStatus.STARTED)

        # Run the maintenance tasks
        maintain_tasks()

        # The job was canceled and a new one was created
        job_db.refresh_from_db()
        self.assertEqual(job_db.status, SchedulerStatus.CANCELED)
        self.assertEqual(task.jobs.count(), 2)

    def test_maintain_tasks_abandoned_job(self):
        """Jobs that stopped sending heartbeats are re-scheduled"""

        task_args = {
            "a": 1,
            "b": 2,
        }

        task = schedule_task("test_task", task_args)
        job_db = task.jobs.first()

        # Start the job with an execution that is already expired
        connection = django_rq.get_connection()

        job_rq = rq.job.Job.fetch(job_db.uuid, connection=connection)
        with connection.pipeline() as pipeline:
            rq.executions.Execution.create(job_rq, ttl=0, pipeline=pipeline)
            job_rq.set_status(rq.job.JobStatus.STARTED, pipeline=pipeline)
            pipeline.execute()

        # Run the maintenance tasks
        maintain_tasks()

        # The job was canceled and a new one was created
        job_db.refresh_from_db()
        self.assertEqual(job_db.status, SchedulerStatus.CANCELED)
        self.assertEqual(task.jobs.count(), 2)

    def test_maintain_tasks_abandoned_job_registry_cleanup(self):
        """Abandoned jobs are not re-scheduled again when RQ cleans them up"""

        task_args = {
            "a": 1,
            "b": 2,
        }

        task = schedule_task("callback_test_task", task_args)
        job_db = task.jobs.first()

        # Start the job with an execution that is already expired
        connection = django_rq.get_connection()

        job_rq = rq.job.Job.fetch(job_db.uuid, connection=connection)
        job_rq.meta["progress"] = None
        job_rq.save_meta()
        with connection.pipeline() as pipeline:
            rq.executions.Execution.create(job_rq, ttl=0, pipeline=pipeline)
            job_rq.set_status(rq.job.JobStatus.STARTED, pipeline=pipeline)
            pipeline.execute()

        # Run the maintenance tasks
        maintain_tasks()

        # The job was canceled and a new one was created
        job_db.refresh_from_db()
        self.assertEqual(job_db.status, SchedulerStatus.CANCELED)
        self.assertEqual(task.jobs.count(), 2)

        # RQ cleans up the abandoned job running its failure callback
        job_rq.started_job_registry.cleanup()

        # The job is still canceled and no new jobs were created
        job_db.refresh_from_db()
        self.assertEqual(job_db.status, SchedulerStatus.CANCELED)

        task.refresh_from_db()
        self.assertEqual(task.status, SchedulerStatus.ENQUEUED)
        self.assertEqual(task.failures, 0)
        self.assertEqual(task.jobs.count(), 2)

    def test_maintain_tasks_running_job_multiple_executions(self):
        """Jobs with at least one alive execution are not re-scheduled"""

        task_args = {
            "a": 1,
            "b": 2,
        }

        task = schedule_task("test_task", task_args)
        job_db = task.jobs.first()

        # Start the job with an expired execution and an alive one
        connection = django_rq.get_connection()

        job_rq = rq.job.Job.fetch(job_db.uuid, connection=connection)
        with connection.pipeline() as pipeline:
            rq.executions.Execution.create(job_rq, ttl=0, pipeline=pipeline)
            rq.executions.Execution.create(job_rq, ttl=600, pipeline=pipeline)
            job_rq.set_status(rq.job.JobStatus.STARTED, pipeline=pipeline)
            pipeline.execute()

        # Run the maintenance tasks
        maintain_tasks()

        # The job wasn't canceled and no new jobs were created
        job_db.refresh_from_db()
        self.assertEqual(job_db.status, SchedulerStatus.ENQUEUED)
        self.assertEqual(task.jobs.count(), 1)


class TestCancelTask(GrimoireLabTestCase):
    """Unit tests for canceling tasks"""

    def setUp(self):
        GRIMOIRELAB_TASK_MODELS.clear()
        self.task_class, self.job_class = register_task_model(
            "callback_test_task", OnSuccessCallbackTestTask
        )

        def cleanup_test_model():
            GRIMOIRELAB_TASK_MODELS.clear()
            with django.db.connection.schema_editor() as schema_editor:
                schema_editor.delete_model(self.job_class)
                schema_editor.delete_model(self.task_class)

        with django.db.connection.schema_editor() as schema_editor:
            schema_editor.create_model(self.task_class)
            schema_editor.create_model(self.job_class)

        self.addCleanup(cleanup_test_model)
        super().setUp()

    def test_cancel_task(self):
        """A task is correctly canceled, including jobs"""

        task_args = {
            "a": 1,
            "b": 2,
        }
        task1 = schedule_task("callback_test_task", task_args)
        schedule_task("callback_test_task", task_args)

        # Run the job
        worker = django_rq.workers.get_worker("testing")
        worker.work(burst=True, with_scheduler=True)

        # Check jobs after execution
        self.assertEqual(self.job_class.objects.count(), 4)

        # Two jobs were created for task1:
        # one finished and other is scheduled
        uuids = [job.uuid for job in self.job_class.objects.filter(task=task1).all()]
        self.assertEqual(len(uuids), 2)

        for job_uuid in uuids:
            rq.job.Job.fetch(job_uuid, connection=django_rq.get_connection())

        # Cancel task
        cancel_task(task1.uuid)

        # All the jobs are available
        self.assertEqual(self.job_class.objects.count(), 4)

        # Scheduled job from task2 is now canceled
        jobs_canceled = self.job_class.objects.filter(task=task1, status=SchedulerStatus.CANCELED)
        self.assertEqual(len(jobs_canceled), 1)

        # Jobs are removed from rq
        for job_uuid in uuids:
            with self.assertRaises(rq.exceptions.NoSuchJobError):
                rq.job.Job.fetch(job_uuid, connection=django_rq.get_connection())

        # Task is canceled
        task1.refresh_from_db()
        self.assertEqual(task1.status, SchedulerStatus.CANCELED)

    @unittest.mock.patch("grimoirelab.core.scheduler.scheduler.send_stop_job_command")
    def test_cancel_task_running_job(self, mock_stop_job):
        """Running jobs are canceled before they are stopped"""

        task = schedule_task("callback_test_task", {"a": 1, "b": 2})
        job_db = task.jobs.first()

        # Start the job as a worker does
        connection = django_rq.get_connection()

        job_rq = rq.job.Job.fetch(job_db.uuid, connection=connection)
        job_rq.set_status(rq.job.JobStatus.STARTED)

        # The task had some runs and failures before
        last_run = datetime.datetime(2020, 1, 1, tzinfo=datetime.timezone.utc)
        task.runs = 3
        task.failures = 2
        task.last_run = last_run
        task.save()

        # When the job is stopped, it must be already canceled,
        # so its callbacks don't re-schedule the task
        def check_job_canceled(connection, job_id):
            self.assertEqual(find_job(job_id).status, SchedulerStatus.CANCELED)

        mock_stop_job.side_effect = check_job_canceled

        # Cancel task
        cancel_task(task.uuid)

        # The job was stopped, removed and canceled
        mock_stop_job.assert_called_once_with(connection, job_db.uuid)

        with self.assertRaises(rq.exceptions.NoSuchJobError):
            rq.job.Job.fetch(job_db.uuid, connection=connection)

        job_db.refresh_from_db()
        self.assertEqual(job_db.status, SchedulerStatus.CANCELED)

        # The cancellation doesn't count as a run, but failures are reset
        task.refresh_from_db()
        self.assertEqual(task.status, SchedulerStatus.CANCELED)
        self.assertEqual(task.runs, 3)
        self.assertEqual(task.failures, 0)
        self.assertEqual(task.last_run, last_run)

    def test_cancel_task_started_job_no_worker(self):
        """Started jobs without a worker are canceled"""

        task = schedule_task("callback_test_task", {"a": 1, "b": 2})
        job_db = task.jobs.first()

        # Set the job as started but without a worker
        connection = django_rq.get_connection()

        job_rq = rq.job.Job.fetch(job_db.uuid, connection=connection)
        job_rq.set_status(rq.job.JobStatus.STARTED)

        # Cancel task
        cancel_task(task.uuid)

        # The job was removed and canceled
        with self.assertRaises(rq.exceptions.NoSuchJobError):
            rq.job.Job.fetch(job_db.uuid, connection=connection)

        job_db.refresh_from_db()
        self.assertEqual(job_db.status, SchedulerStatus.CANCELED)

        task.refresh_from_db()
        self.assertEqual(task.status, SchedulerStatus.CANCELED)

    def test_cancel_task_job_not_in_rq(self):
        """Active jobs that no longer exist in RQ are canceled"""

        task = schedule_task("callback_test_task", {"a": 1, "b": 2})
        job_db = task.jobs.first()
        self.assertEqual(job_db.status, SchedulerStatus.ENQUEUED)

        # Delete the job from RQ to create an inconsistent state
        connection = django_rq.get_connection()

        job_rq = rq.job.Job.fetch(job_db.uuid, connection=connection)
        job_rq.delete()

        # Cancel task
        cancel_task(task.uuid)

        # The job is canceled even if it wasn't in RQ
        job_db.refresh_from_db()
        self.assertEqual(job_db.status, SchedulerStatus.CANCELED)

        task.refresh_from_db()
        self.assertEqual(task.status, SchedulerStatus.CANCELED)

    def test_no_task_found(self):
        """An exception is raised when the task doesn't exist"""

        schedule_task("callback_test_task", {})

        with self.assertRaises(NotFoundError):
            cancel_task("non-existent-task-uuid")


class TestRescheduleTask(GrimoireLabTestCase):
    def setUp(self):
        GRIMOIRELAB_TASK_MODELS.clear()
        task_class, job_class = register_task_model("test_task", SchedulerTestTask)

        def cleanup_test_model():
            GRIMOIRELAB_TASK_MODELS.clear()
            with django.db.connection.schema_editor() as schema_editor:
                schema_editor.delete_model(job_class)
                schema_editor.delete_model(task_class)

        with django.db.connection.schema_editor() as schema_editor:
            schema_editor.create_model(task_class)
            schema_editor.create_model(job_class)

        self.addCleanup(cleanup_test_model)
        super().setUp()

    def test_reschedule_task_completed(self):
        """Test a task is rescheduled correctly"""

        task_args = {
            "a": 1,
            "b": 2,
        }

        # Enqueue the task
        enqueued_at = grimoirelab_toolkit.datetime.datetime_utcnow()
        task = schedule_task("test_task", task_args)

        # Check if a new job is created and the task is enqueued
        self.assertEqual(task.status, SchedulerStatus.ENQUEUED)
        self.assertGreaterEqual(task.scheduled_at, enqueued_at)

        # Run the job
        before_run_call_dt = grimoirelab_toolkit.datetime.datetime_utcnow()
        worker = django_rq.workers.get_worker("testing")
        processed = worker.work(burst=True, with_scheduler=True)
        after_run_call_dt = grimoirelab_toolkit.datetime.datetime_utcnow()

        self.assertEqual(processed, True)

        # Check task and task state after execution
        task.refresh_from_db()
        self.assertEqual(task.status, SchedulerStatus.COMPLETED)
        self.assertEqual(task.runs, 1)
        self.assertEqual(task.failures, 0)
        self.assertGreater(task.last_run, before_run_call_dt)
        self.assertLess(task.last_run, after_run_call_dt)

        # Reschedule the completed task
        enqueued_at = grimoirelab_toolkit.datetime.datetime_utcnow()
        reschedule_task(task.uuid)

        # Check if the task is rescheduled
        task.refresh_from_db()
        self.assertEqual(task.status, SchedulerStatus.ENQUEUED)
        self.assertGreater(task.scheduled_at, enqueued_at)

        # Run the job
        before_run_call_dt = grimoirelab_toolkit.datetime.datetime_utcnow()
        worker = django_rq.workers.get_worker("testing")
        processed = worker.work(burst=True, with_scheduler=True)
        after_run_call_dt = grimoirelab_toolkit.datetime.datetime_utcnow()

        self.assertEqual(processed, True)

        # Check task and task state after execution
        task.refresh_from_db()
        self.assertEqual(task.status, SchedulerStatus.COMPLETED)
        self.assertEqual(task.runs, 2)
        self.assertEqual(task.failures, 0)
        self.assertGreater(task.last_run, before_run_call_dt)
        self.assertLess(task.last_run, after_run_call_dt)

    def test_reschedule_task_enqueued(self):
        """Test if rescheduling a task enqueued change the scheduled time"""

        # Enqueue the task
        task_args = {
            "a": 1,
            "b": 2,
        }
        first_schedule_time = datetime.datetime(2100, 1, 1, tzinfo=datetime.timezone.utc)

        task = SchedulerTestTask.create_task(task_args, 360, 10)
        _enqueue_task(task, scheduled_at=first_schedule_time)

        # The task had some failures before
        task.failures = 2
        task.save()

        # Check initial state of the task
        self.assertEqual(task.task_id, f"grimoire:task:{task.uuid}")
        self.assertEqual(task.status, SchedulerStatus.ENQUEUED)
        self.assertEqual(task.scheduled_at, first_schedule_time)

        # Reschedule the task
        reschedule_task(task.uuid)
        second_schedule_time = grimoirelab_toolkit.datetime.datetime_utcnow()

        # Check if the task is rescheduled and failures are reset
        task.refresh_from_db()
        self.assertEqual(task.status, SchedulerStatus.ENQUEUED)
        self.assertLess(task.scheduled_at, second_schedule_time)
        self.assertEqual(task.failures, 0)

    def test_reschedule_task_failed(self):
        """A failed task gets all its retries back when it is rescheduled"""

        task_args = {
            "a": 1,
            "b": 2,
        }
        last_run = datetime.datetime(2020, 1, 1, tzinfo=datetime.timezone.utc)

        task = SchedulerTestTask.create_task(task_args, 360, 3)
        task.status = SchedulerStatus.FAILED
        task.runs = 3
        task.failures = 3
        task.last_run = last_run
        task.save()

        # Reschedule the task
        reschedule_task(task.uuid)

        # The task is rescheduled with no failures and the same runs
        task.refresh_from_db()
        self.assertEqual(task.status, SchedulerStatus.ENQUEUED)
        self.assertEqual(task.runs, 3)
        self.assertEqual(task.failures, 0)
        self.assertEqual(task.last_run, last_run)

    @unittest.mock.patch("grimoirelab.core.scheduler.scheduler.send_stop_job_command")
    def test_reschedule_task_running(self, mock_stop_job):
        """A running task is canceled and re-scheduled"""

        task_args = {
            "a": 1,
            "b": 2,
        }

        task = schedule_task("test_task", task_args)
        job_db = task.jobs.first()

        # Start the job as a worker does
        connection = django_rq.get_connection()

        job_rq = rq.job.Job.fetch(job_db.uuid, connection=connection)
        with connection.pipeline() as pipeline:
            rq.executions.Execution.create(job_rq, ttl=600, pipeline=pipeline)
            job_rq.set_status(rq.job.JobStatus.STARTED, pipeline=pipeline)
            pipeline.execute()

        job_db.status = SchedulerStatus.RUNNING
        job_db.save()

        # The task had some runs and failures before
        last_run = datetime.datetime(2020, 1, 1, tzinfo=datetime.timezone.utc)
        task.status = SchedulerStatus.RUNNING
        task.runs = 3
        task.failures = 2
        task.last_run = last_run
        task.save()

        # Reschedule the task
        reschedule_task(task.uuid)

        # The running job was stopped, removed and canceled
        mock_stop_job.assert_called_once_with(connection, job_db.uuid)

        with self.assertRaises(rq.exceptions.NoSuchJobError):
            rq.job.Job.fetch(job_db.uuid, connection=connection)

        job_db.refresh_from_db()
        self.assertEqual(job_db.status, SchedulerStatus.CANCELED)

        # A new job was created. The cancellation doesn't count
        # as a run, but failures are reset
        task.refresh_from_db()
        self.assertEqual(task.status, SchedulerStatus.ENQUEUED)
        self.assertEqual(task.runs, 3)
        self.assertEqual(task.failures, 0)
        self.assertEqual(task.last_run, last_run)
        self.assertEqual(task.jobs.count(), 2)

        new_job_db = task.jobs.exclude(uuid=job_db.uuid).get()
        self.assertEqual(new_job_db.status, SchedulerStatus.ENQUEUED)

    def test_reschedule_inconsistent_task(self):
        """Test if reschedules a task with an inconsistent state"""

        # Enqueue the task
        task_args = {
            "a": 1,
            "b": 2,
        }

        task = SchedulerTestTask.create_task(task_args, 360, 10)
        job_db = _enqueue_task(task)

        # Check initial state of the task
        self.assertEqual(task.status, SchedulerStatus.ENQUEUED)

        # Delete job manually to create the inconsistent state
        job_rq = rq.job.Job.fetch(job_db.uuid, connection=django_rq.get_connection())
        job_rq.delete()

        # Make sure the job was deleted
        with self.assertRaises(rq.exceptions.NoSuchJobError):
            rq.job.Job.fetch(job_db.uuid, connection=django_rq.get_connection())

        # Reschedule the task
        scheduled_date = grimoirelab_toolkit.datetime.datetime_utcnow()
        reschedule_task(task.uuid)

        # Check if the task is rescheduled
        task.refresh_from_db()
        job_db = task.jobs.order_by("-scheduled_at").first()

        self.assertEqual(task.status, SchedulerStatus.ENQUEUED)
        self.assertEqual(job_db.status, SchedulerStatus.ENQUEUED)
        self.assertGreater(task.scheduled_at, scheduled_date)

        # Run the job
        worker = django_rq.workers.get_worker("testing")
        processed = worker.work(burst=True, with_scheduler=True)

        self.assertEqual(processed, True)

        # Check task and task state after execution
        task.refresh_from_db()
        self.assertEqual(task.status, SchedulerStatus.COMPLETED)
        self.assertEqual(task.runs, 1)
        self.assertEqual(task.failures, 0)
        self.assertGreater(task.last_run, scheduled_date)


class TestOnSuccessCallback(GrimoireLabTestCase):
    """Unit tests for the default on_success_callback function"""

    def setUp(self):
        GRIMOIRELAB_TASK_MODELS.clear()
        self.task_class, self.job_class = register_task_model(
            "callback_test_task", OnSuccessCallbackTestTask
        )

        def cleanup_test_model():
            GRIMOIRELAB_TASK_MODELS.clear()
            with django.db.connection.schema_editor() as schema_editor:
                schema_editor.delete_model(self.job_class)
                schema_editor.delete_model(self.task_class)

        with django.db.connection.schema_editor() as schema_editor:
            schema_editor.create_model(self.task_class)
            schema_editor.create_model(self.job_class)

        self.addCleanup(cleanup_test_model)
        super().setUp()

    def test_on_success_callback(self):
        """The success callback re-schedules the task"""

        task_args = {
            "a": 1,
            "b": 2,
        }
        task = OnSuccessCallbackTestTask.create_task(task_args, 360, 10)
        job = _enqueue_task(task, scheduled_at=None)

        # Run the job
        before_run_call_dt = grimoirelab_toolkit.datetime.datetime_utcnow()
        worker = django_rq.workers.get_worker(job.queue)
        processed = worker.work(burst=True, with_scheduler=True)
        after_run_call_dt = grimoirelab_toolkit.datetime.datetime_utcnow()

        self.assertEqual(processed, True)

        # Check job state after execution
        job.refresh_from_db()
        self.assertEqual(job.status, SchedulerStatus.COMPLETED)
        self.assertGreater(job.finished_at, before_run_call_dt)
        self.assertLess(job.finished_at, after_run_call_dt)
        self.assertGreater(job.started_at, before_run_call_dt)
        self.assertLess(job.started_at, job.finished_at)

        # The callback was called and the task was scheduled again
        task.refresh_from_db()
        self.assertEqual(task.status, SchedulerStatus.ENQUEUED)
        self.assertEqual(task.runs, 1)
        self.assertEqual(task.failures, 0)
        self.assertGreater(task.last_run, before_run_call_dt)
        self.assertLess(task.last_run, after_run_call_dt)

        # A new job was created
        self.assertEqual(self.job_class.objects.count(), 2)

    def test_burst_mode(self):
        """Task is not re-scheduled when burst mode is on"""

        task_args = {
            "a": 1,
            "b": 2,
        }
        task = OnSuccessCallbackTestTask.create_task(task_args, 360, 10, burst=True)
        job = _enqueue_task(task, scheduled_at=None)

        # Run the job
        worker = django_rq.workers.get_worker(job.queue)
        processed = worker.work(burst=True, with_scheduler=True)
        self.assertEqual(processed, True)

        # The callback was called and the task was scheduled again
        task.refresh_from_db()
        self.assertEqual(task.status, SchedulerStatus.COMPLETED)

        # No new job was created
        self.assertEqual(self.job_class.objects.count(), 1)

    def test_canceled_job(self):
        """Task is not re-scheduled when the job was canceled"""

        task_args = {
            "a": 1,
            "b": 2,
        }
        task = OnSuccessCallbackTestTask.create_task(task_args, 360, 10)
        job_db = _enqueue_task(task, scheduled_at=None)

        # Cancel the job before it finishes
        job_db.save_run(SchedulerStatus.CANCELED)

        # Run the callback as the job finished
        job_rq = rq.job.Job.fetch(job_db.uuid, connection=django_rq.get_connection())
        _on_success_callback(job_rq, job_rq.connection, 3)

        # The job is still canceled and no new jobs were created
        job_db.refresh_from_db()
        self.assertEqual(job_db.status, SchedulerStatus.CANCELED)
        self.assertEqual(self.job_class.objects.count(), 1)

    @unittest.mock.patch("grimoirelab.core.scheduler.scheduler.datetime_utcnow")
    def test_interval_between_jobs(self, mock_utcnow):
        """Task is re-scheduled to run after the given interval"""

        dt = grimoirelab_toolkit.datetime.datetime_utcnow()
        mock_utcnow.return_value = dt

        task_args = {
            "a": 1,
            "b": 2,
        }
        job_interval = 3600

        task = OnSuccessCallbackTestTask.create_task(task_args, job_interval, 10)
        job = _enqueue_task(task, scheduled_at=None)

        # Run the job
        worker = django_rq.workers.get_worker(job.queue)
        processed = worker.work(burst=True, with_scheduler=True)
        self.assertEqual(processed, True)

        # The callback was called and the task was scheduled again
        # with a new time
        expected = dt + datetime.timedelta(seconds=job_interval)

        task.refresh_from_db()
        self.assertEqual(task.scheduled_at, expected)
        self.assertEqual(task.status, SchedulerStatus.ENQUEUED)
        self.assertEqual(task.failures, 0)

        # New job was created
        self.assertEqual(self.job_class.objects.count(), 2)


class OnFailureNoRetryTestTask(Task):
    """Class for testing on failure callback calls with no retry"""

    TASK_TYPE = "no_retry_test_task"

    def prepare_job_parameters(self):
        return self.task_args

    def can_be_retried(self):
        return False

    @property
    def default_job_queue(self):
        return "testing"

    @staticmethod
    def job_function(*args, **kwargs):
        raise Exception("Error")

    @staticmethod
    def on_success_callback(*args, **kwargs):
        return _on_success_callback(*args, **kwargs)

    @staticmethod
    def on_failure_callback(job, connection, t, value, traceback, *args, **kwargs):
        job.progress = str(t)
        return _on_failure_callback(job, connection, t, value, traceback, *args, **kwargs)


class TestOnFailureCallback(GrimoireLabTestCase):
    """Unit tests for the default on_failure_callback function"""

    def setUp(self):
        GRIMOIRELAB_TASK_MODELS.clear()
        self.task_class, self.job_class = register_task_model(
            "failure_test_task", OnFailureCallbackTestTask
        )

        def cleanup_test_model():
            GRIMOIRELAB_TASK_MODELS.clear()
            with django.db.connection.schema_editor() as schema_editor:
                schema_editor.delete_model(self.job_class)
                schema_editor.delete_model(self.task_class)

        with django.db.connection.schema_editor() as schema_editor:
            schema_editor.create_model(self.task_class)
            schema_editor.create_model(self.job_class)

        self.addCleanup(cleanup_test_model)
        super().setUp()

    def test_on_failure_callback(self):
        """The failure callback re-schedules the task"""

        task_args = {
            "a": 1,
            "b": 2,
        }
        task = OnFailureCallbackTestTask.create_task(task_args, 360, 10)
        job = _enqueue_task(task, scheduled_at=None)

        # Run the job
        before_run_call_dt = grimoirelab_toolkit.datetime.datetime_utcnow()
        worker = django_rq.workers.get_worker(job.queue)
        processed = worker.work(burst=True, with_scheduler=True)
        after_run_call_dt = grimoirelab_toolkit.datetime.datetime_utcnow()

        self.assertEqual(processed, True)

        # The callback was called and the task was scheduled again
        task.refresh_from_db()
        self.assertEqual(task.status, SchedulerStatus.ENQUEUED)
        self.assertEqual(task.runs, 1)
        self.assertEqual(task.failures, 1)
        self.assertGreater(task.last_run, before_run_call_dt)
        self.assertLess(task.last_run, after_run_call_dt)

        # Check job state after execution
        job.refresh_from_db()
        self.assertEqual(job.status, SchedulerStatus.FAILED)
        self.assertEqual(job.progress, "<class 'Exception'>")
        self.assertGreater(job.finished_at, before_run_call_dt)
        self.assertLess(job.finished_at, after_run_call_dt)
        self.assertGreater(job.started_at, before_run_call_dt)
        self.assertLess(job.started_at, job.finished_at)

        # A new job was created
        self.assertEqual(self.job_class.objects.count(), 2)

    def test_maximum_tries(self):
        """The task is not re-scheduled after a number of tries"""

        task_args = {
            "a": 1,
            "b": 2,
        }
        max_tries = 3
        task = OnFailureCallbackTestTask.create_task(task_args, 0, max_tries)
        job = _enqueue_task(task, scheduled_at=None)

        # Update failures data to make it stop
        task.failures = 2
        task.runs = 2
        task.save()

        worker = django_rq.workers.get_worker(job.queue)
        worker.work(burst=True, with_scheduler=True)

        # The callback was called and the task was scheduled again
        task.refresh_from_db()
        self.assertEqual(task.status, SchedulerStatus.FAILED)
        self.assertEqual(task.runs, 3)
        self.assertEqual(task.failures, 3)

    def test_no_retry(self):
        """The task can't be retried"""

        # Register the class to test retrying
        task_class, job_class = register_task_model("no_retry_test_task", OnFailureNoRetryTestTask)

        with django.db.connection.schema_editor() as schema_editor:
            schema_editor.create_model(task_class)
            schema_editor.create_model(job_class)

        # Schedule the task
        task_args = {
            "a": 1,
            "b": 2,
        }
        max_tries = 3
        task = OnFailureNoRetryTestTask.create_task(task_args, 0, max_tries)
        job = _enqueue_task(task, scheduled_at=None)

        worker = django_rq.workers.get_worker(job.queue)
        worker.work(burst=True, with_scheduler=True)

        # The callback was called and the task was scheduled again
        task.refresh_from_db()
        self.assertEqual(task.status, SchedulerStatus.FAILED)
        self.assertEqual(task.runs, 1)
        self.assertEqual(task.failures, 1)

        # Check job state after execution
        job.refresh_from_db()
        self.assertEqual(job.status, SchedulerStatus.FAILED)
        self.assertEqual(job.progress, "<class 'Exception'>")

        # Only one job was created
        self.assertEqual(job_class.objects.count(), 1)

        with django.db.connection.schema_editor() as schema_editor:
            schema_editor.delete_model(job_class)
            schema_editor.delete_model(task_class)
