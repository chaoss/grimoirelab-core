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

"""Consumer used by the tests that run consumers in spawned processes.

It's defined in its own module because a spawned process has to import
it, and the module imports Django models, which can only be loaded once
Django is set up in that process.
"""

from sortinghat.core.models import Individual  # noqa: F401

from grimoirelab.core.consumers.consumer import Consumer
from grimoirelab.core.consumers.consumer_pool import ConsumerPool


class MarkerConsumer(Consumer):
    """Consumer that writes to a file when it's created."""

    def __init__(self, marker_path: str, *args, **kwargs):
        super().__init__(*args, **kwargs)

        with open(marker_path, "w") as fd:
            fd.write(self.consumer_name)

    def process_entries(self, entries, recovery=False):
        self.ack_entries([entry.message_id for entry in entries])


class MarkerConsumerPool(ConsumerPool):
    CONSUMER_CLASS = MarkerConsumer

    def __init__(self, marker_path: str, **kwargs):
        super().__init__(**kwargs)
        self.marker_path = marker_path

    @property
    def extra_consumer_kwargs(self):
        return {"marker_path": self.marker_path}
