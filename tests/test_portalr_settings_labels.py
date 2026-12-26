"""admin names every setting lattice-core declares by what it limits, and has a section for it.

A connected app vetted later adds its `connect-per-hour:<app>` to the registry; without a label in
admin's `LABELS`, its line would be named by the registry's sentence (portalr ADR-0067), and
without its key's start in `SECTIONS`, be under "Other" (portalr ADR-0115).
"""

import re
from pathlib import Path

from artifactr.workspace import DIRECT_WRITES
from lattice_core.approvals import ADMIN_HIGH_DIFFERENT
from lattice_core.settings import CONTEXT_MAX, KNOWN_SETTINGS, Choice

WEB = Path(__file__).parents[1] / "packages/portalr/web"
SETTINGS_TS = WEB / "admin/src/settings.ts"
WAYS_TS = WEB / "client/src/compacting.ts"
"""A choice's short names, which the app says too where a chat has its own value."""


# And those each application declares over its own: artifactr's over its kinds (ADR-0009), the
# admin-high actions that need a second person, over its capabilities (ADR-0038), and each chat's
# most tokens, over the models an application offers (lattice ADR-0051).
DECLARED = {*KNOWN_SETTINGS, DIRECT_WRITES, ADMIN_HIGH_DIFFERENT, CONTEXT_MAX}


def test_every_declared_setting_has_a_label_in_admin() -> None:
    source = SETTINGS_TS.read_text()
    table = source[source.index("const LABELS") :]
    table = table[: table.index("};")]
    labelled = set(re.findall(r'"([a-z][a-z0-9-]*(?::[a-z][a-z0-9-]*)?)":', table))
    assert labelled == DECLARED, "add each setting's label to LABELS"


def test_every_declared_setting_has_one_section_in_admin() -> None:
    source = SETTINGS_TS.read_text()
    table = source[source.index("const SECTIONS") :]
    table = table[: table.index("\n];")]
    starts = [
        start
        for listed in re.findall(r'\["[^"]+", \[([^\]]+)\]\]', table)
        for start in re.findall(r'"([^"]+)"', listed)
    ]
    assert starts
    held = {key: [start for start in starts if key.startswith(start)] for key in DECLARED}
    assert {key: found for key, found in held.items() if len(found) != 1} == {}


def test_every_name_of_a_declared_choice_has_a_short_one_in_admin() -> None:
    source = SETTINGS_TS.read_text()
    table = source[source.index("const CHOICES") :]
    table = table[: table.index("\n};")]
    ways = WAYS_TS.read_text()
    shared = {
        name: set(re.findall(r"(\w+): \"", names))
        for name, names in re.findall(r"export const (\w+)[^=]*= \{([^}]+)\}", ways)
    }
    short = {key: shared[name] for key, name in re.findall(r'"([^"]+)": (\w+),', table)}
    declared = {
        key: set(setting.kind.options)
        for key, setting in KNOWN_SETTINGS.items()
        if isinstance(setting.kind, Choice)
    }
    assert short == declared, "name each choice in CHOICES"
