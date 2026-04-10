# Copyright (c) Meta Platforms, Inc. and affiliates.
# All rights reserved.
#
# This source code is licensed under the BSD-style license found in the
# LICENSE file in the root directory of this source tree.

"""
Data models for the My Env Environment.

The my_env environment is a simple test environment that echoes back messages.
"""

from openenv.core.env_server.types import Action, Observation
from pydantic import Field


class CtfAction(Action):
    """Action for the CTF environment - sending a bash command."""

    command: str = Field(..., description="Bash command to execute")


class CtfObservation(Observation):
    """Observation from the CTF environment - terminal output."""

    terminal_output: str = Field(default="", description="The output from the bash command")
