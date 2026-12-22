"""Forms for the sanea browser interface."""

from .activity import ActivityFilterForm
from .commands import CommandFilterForm
from .computer import ComputerForm
from .computer_details import ComputerDetailsForm
from .issues import IssueFilterForm
from .person import PersonForm
from .update import SanexUpdateForm

__all__ = [
    "ActivityFilterForm",
    "CommandFilterForm",
    "ComputerDetailsForm",
    "ComputerForm",
    "IssueFilterForm",
    "PersonForm",
    "SanexUpdateForm",
]
