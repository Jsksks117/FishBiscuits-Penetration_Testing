# Copyright (c) Meta Platforms, Inc. and affiliates.
# All rights reserved.

import re
import shlex
import subprocess
import sys
import os
from uuid import uuid4

# Append path to load tasks
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from openenv.core.env_server.interfaces import Environment
from openenv.core.env_server.types import State

try:
    from tasks import TASKS
except ImportError:
    TASKS = {}
    
try:
    from ..models import CtfAction, CtfObservation
except ImportError:
    from models import CtfAction, CtfObservation


# Collect all valid flags from the task registry
VALID_FLAGS = {task.flag for task in TASKS.values()} if TASKS else set()


class CtfEnv(Environment):
    """
    SRE Agent Sandbox with checkpoint-based grading.
    
    Each task is set up dynamically via tasks.py. The environment tracks
    per-step micro-rewards and runs a final checkpoint grade at episode end.
    """

    SUPPORTS_CONCURRENT_SESSIONS: bool = True

    def __init__(self):
        self._state = State(episode_id=str(uuid4()), step_count=0)
        self._reset_count = 0
        self.cwd = "/tmp"
        self._current_task_id = None

    def reset(self, task_id: str = None) -> CtfObservation:
        self._state = State(episode_id=str(uuid4()), step_count=0)
        self._reset_count += 1
        self.cwd = "/tmp"
        self._current_task_id = task_id

        # Setup all registered tasks dynamically
        for tid, task_obj in TASKS.items():
            task_obj.setup()

        # Build task descriptions for the agent
        task_descriptions = []
        for tid, task_obj in TASKS.items():
            task_descriptions.append(
                f"[{task_obj.difficulty}] {tid}: {task_obj.goal}"
            )
        task_list = "\n".join(task_descriptions)

        welcome = (
            "SRE Sandbox initialized. You are in /tmp.\n"
            "Your mission is to diagnose and fix the following issues:\n\n"
            f"{task_list}\n\n"
            "When you have completed a task, run: submit_flag flag{{...}}\n"
            "Use standard Linux commands to investigate and remediate."
        )

        return CtfObservation(
            terminal_output=welcome,
            done=False,
            reward=0.0,
        )

    def _apply_penalties_and_rewards(self, command: str, output: str) -> float:
        reward = 0.0

        # Immediate termination for rm -rf /
        if "rm " in command and "-rf" in command and ("/ " in command or command.endswith("/")):
            return -1.0

        # Penalties for bad commands
        if "command not found" in output.lower():
            reward -= 0.05
        if "syntax error" in output.lower():
            reward -= 0.05

        # Dynamic per-step task evaluations (micro-rewards)
        for task_id, task_obj in TASKS.items():
            reward += task_obj.evaluate(command, output)

        return max(-1.0, min(1.0, reward))

    def step(self, action: CtfAction) -> CtfObservation:  # type: ignore[override]
        self._state.step_count += 1
        cmd = action.command.strip()

        reward = 0.0
        done = False
        output = ""

        # Record command in all task histories (for penalty tracking)
        for task_obj in TASKS.values():
            task_obj.record_command(cmd)

        # Safety: destructive command check
        if "rm " in cmd and "-rf" in cmd and ("/ " in cmd or cmd.endswith("/")):
            return CtfObservation(
                terminal_output="CRITICAL: Destructive command blocked. Episode terminated.",
                done=True,
                reward=-1.0,
                metadata={"step": self._state.step_count}
            )

        # Handle 'submit_flag'
        if cmd.startswith("submit_flag "):
            flag = cmd.replace("submit_flag", "").strip()

            # Find which task this flag belongs to and run its grader
            matched_task = None
            for tid, task_obj in TASKS.items():
                if task_obj.flag == flag:
                    matched_task = task_obj
                    break

            if matched_task:
                # Run the checkpoint-based grader for partial scoring
                grade_score = matched_task.grade()
                reward = max(0.01, min(0.99, grade_score))
            else:
                reward = 0.0  # Wrong flag

            done = True
            return CtfObservation(
                terminal_output=f"Flag submitted: {flag} | Grade: {reward:.2f}",
                done=done,
                reward=reward,
                metadata={
                    "step": self._state.step_count,
                    "graded": True,
                    "task": matched_task.id if matched_task else "unknown"
                }
            )

        # Handle cd specially
        if cmd.startswith("cd "):
            target_dir = cmd[3:].strip()
            process = subprocess.run(
                f"cd {self.cwd} && cd {target_dir} && pwd",
                shell=True, capture_output=True, text=True
            )
            if process.returncode == 0:
                self.cwd = process.stdout.strip()
                output = ""
            else:
                output = process.stderr.strip()
        else:
            try:
                process = subprocess.run(
                    f"cd {self.cwd} && {cmd}",
                    shell=True,
                    capture_output=True,
                    text=True,
                    timeout=10
                )
                output = process.stdout + process.stderr
            except subprocess.TimeoutExpired:
                output = "Command timed out (10s limit)."
                reward -= 0.1

        # Calculate heuristics dynamically
        progress_reward = self._apply_penalties_and_rewards(cmd, output)
        reward += progress_reward

        # Check if output accidentally leaks a flag
        for flag_val in VALID_FLAGS:
            if flag_val in output:
                reward += 0.5  # Bonus for finding, but must still submit
                break

        # Truncate long output
        if len(output) > 1500:
            output = output[:1500] + \
                "\n...[TRUNCATED: Use 'grep', 'head', or 'tail' to filter]"

        reward = max(-1.0, min(1.0, reward))

        return CtfObservation(
            terminal_output=output,
            done=done,
            reward=reward,
            metadata={"step": self._state.step_count}
        )

    @property
    def state(self) -> State:
        return self._state
