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

import multiprocessing

from django.test import SimpleTestCase

from grimoirelab.core.processes import mp_context, setup_child_process


def _report_child_state(queue):
    """Set up the child process and report its state to the parent."""

    import structlog
    from django.apps import apps

    before = apps.ready
    setup_child_process()
    queue.put((before, apps.ready, structlog.is_configured()))


class TestSetupChildProcess(SimpleTestCase):
    """Unit tests for setup_child_process"""

    def test_child_processes_are_spawned(self):
        """Test whether child processes don't depend on 'fork'"""

        self.assertEqual(mp_context.get_start_method(), "spawn")

    def test_setup_in_spawned_process(self):
        """Test whether Django and logging are set up in a spawned process"""

        self._assert_child_is_set_up(mp_context)

    def test_setup_in_forkserver_process(self):
        """Test whether Django and logging are set up with 'forkserver'"""

        self._assert_child_is_set_up(multiprocessing.get_context("forkserver"))

    def test_setup_in_forked_process(self):
        """Test whether the setup does nothing when Django is already loaded"""

        self._assert_child_is_set_up(multiprocessing.get_context("fork"), loaded=True)

    def _assert_child_is_set_up(self, context, loaded=False):
        queue = context.Queue()
        process = context.Process(target=_report_child_state, args=(queue,))
        process.start()
        before, ready, logging_configured = queue.get(timeout=60)
        process.join(timeout=60)

        self.assertEqual(process.exitcode, 0)
        self.assertEqual(before, loaded)
        self.assertTrue(ready)
        self.assertTrue(logging_configured)
