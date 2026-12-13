"""The manual check this engine replaces: a trial-balance diff by account x
month. It flags cells but points at no entry, so the accountant inspects
every entry that posts to a flagged cell, on both sides."""
from __future__ import annotations

from .model import Entry
from .tb import variance


def tb_diff(src: list[Entry], tgt: list[Entry]) -> dict:
    var = variance(src, tgt)
    flagged = set(var)
    s_hits, t_hits = set(), set()
    for e in src:
        m = e.month()
        if any((a, m) in flagged for a in e.vec()):
            s_hits.add(e.id)
    for e in tgt:
        m = e.month()
        if any((a, m) in flagged for a in e.vec()):
            t_hits.add(e.id)
    return {"flagged_cells": sorted(flagged), "variance": var,
            "entries_to_inspect": len(s_hits) + len(t_hits),
            "source_entries": len(s_hits), "target_entries": len(t_hits)}


def detects(fault_cells: dict, flagged: set) -> bool:
    """A fault is visible to the TB diff if any cell it touches is flagged."""
    return any(tuple(k.split("|")) in flagged for k in fault_cells)
