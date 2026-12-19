from __future__ import annotations

import os

OFFLINE = 0x1000
RECALL_ON_OPEN = 0x40000
RECALL_ON_DATA_ACCESS = 0x400000


def is_online_only(stat: os.stat_result) -> bool:
    attributes = getattr(stat, "st_file_attributes", 0)
    return bool(attributes & (OFFLINE | RECALL_ON_OPEN | RECALL_ON_DATA_ACCESS))
