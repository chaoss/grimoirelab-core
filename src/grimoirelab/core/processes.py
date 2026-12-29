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


# Child processes are started with 'spawn', so they don't inherit the
# state of the parent process (threads, locks, open connections). This
# avoids the deadlocks 'fork' can cause and gives the same behaviour on
# every platform and Python version.
mp_context = multiprocessing.get_context("spawn")


def setup_child_process():
    """Prepare a child process to run GrimoireLab code.

    A process started with 'spawn' or 'forkserver' doesn't have the
    Django apps loaded, and importing the settings is what configures
    the logging of GrimoireLab. This function sets up Django, which
    imports the settings module named by the 'DJANGO_SETTINGS_MODULE'
    environment variable inherited from the parent process. It does
    nothing when Django is already set up, as in a forked process.
    """
    import django
    from django.apps import apps

    if not apps.ready:
        django.setup()
