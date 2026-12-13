"""Compatibility entry point for the recorded development regressions."""

from evidence import DATASET
from main import solve as production_solve


def solve(request, dataset=DATASET, *, reviewed_media=True, **options):
    return production_solve(request, dataset, reviewed_media=reviewed_media, **options)
