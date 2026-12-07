"""ccds-guard attended path: the full hook matrix."""

from guard_case import GuardCase
from guard_path_cases import GuardPathCases
from guard_command_cases import GuardCommandCases


class TestGuardPaths(GuardPathCases, GuardCase):
    pass


class TestGuardCommands(GuardCommandCases, GuardCase):
    pass
