"""Make PM4Py's Petri-net algorithms give the same answer on every run.

PM4Py hashes places and transitions by memory address and names visible transitions with random UUIDs.
Token-based replay and alignments iterate over sets of these objects, so whenever several moves are equally
good, the one chosen changes from run to run. On this log that moved token-replay fitness between 0.970 and
0.981 across restarts of the same app. Two changes make the order reproducible:

* transitions created while converting a process tree get sequential names instead of random UUIDs;
* places and transitions hash by name (equality is still identity, so behaviour is otherwise unchanged).

``ensure()`` must run before the first net is built, so every PM4Py entry point in this package calls it.
"""
from __future__ import annotations

import itertools
import threading
import zlib

_done = False
_lock = threading.Lock()
convert_lock = threading.Lock()  # held while a process tree is converted, so the name counter is not shared


def _stable_hash(self) -> int:
    name = self.name
    return zlib.crc32(name.encode()) if isinstance(name, str) else zlib.crc32(repr(name).encode())


def ensure():
    """Patch PM4Py once per process; returns the pm4py module."""
    global _done
    import pm4py
    if _done:
        return pm4py
    with _lock:
        if not _done:
            from pm4py.objects.petri_net.obj import PetriNet
            PetriNet.Place.__hash__ = _stable_hash
            PetriNet.Transition.__hash__ = _stable_hash
            _done = True
    return pm4py


class _Counter:
    def __init__(self):
        self._it = itertools.count()

    def uuid4(self):
        return f"t{next(self._it)}"


def convert_tree(tree):
    """``pm4py.convert_to_petri_net`` with sequential transition names (deterministic)."""
    pm4py = ensure()
    from pm4py.objects.conversion.process_tree.variants import to_petri_net as mod
    with convert_lock:
        original = mod.uuid
        mod.uuid = _Counter()
        try:
            return pm4py.convert_to_petri_net(tree)
        finally:
            mod.uuid = original
