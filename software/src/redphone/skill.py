"""Turn the skill `call-user` on and off. It is on if each agent has a link to it."""

from pathlib import Path

SOURCE = Path(__file__).parents[2] / "skill/call-user"
FOLDERS = (".claude/skills", ".agents/skills")  # Claude Code and Codex


class SkillError(Exception):
    """Another skill has this name."""


def links(home=None):
    return [(home or Path.home()) / folder / SOURCE.name for folder in FOLDERS]


def is_on(home=None):
    return all(link.is_symlink() and link.resolve() == SOURCE for link in links(home))


def switch(on, home=None):
    for link in links(home):
        if link.exists() and not link.is_symlink():
            raise SkillError(f"{link} is not a link to RedPhone. Move it first.")
    for link in links(home):
        link.unlink(missing_ok=True)
        if on:
            link.parent.mkdir(parents=True, exist_ok=True)
            link.symlink_to(SOURCE)
