"""CLI entry point for git-overlay."""

import click

from git_overlay.init import init_command
from git_overlay.core import sync_command
from git_overlay.add import add_command, add_module_command, map_module_command
from git_overlay.status import status_command
from git_overlay.manpage import ensure_manpage

CONTEXT_SETTINGS = dict(help_option_names=["-h", "--help"])


@click.group(context_settings=CONTEXT_SETTINGS)
def _cli() -> None:
    """Personal overlay manager for git worktrees.

    Manages a secondary git repo inside .git/overlay/ that symlinks personal
    untracked files (configs, skills, ignore files) across all worktrees.
    """


_cli.add_command(init_command, "init")
_cli.add_command(sync_command, "sync")
_cli.add_command(add_command, "add")
_cli.add_command(add_module_command, "add-module")
_cli.add_command(map_module_command, "map-module")
_cli.add_command(status_command, "status")


def main() -> None:
    ensure_manpage()
    _cli()
