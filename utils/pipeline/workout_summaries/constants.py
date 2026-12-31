"""Scope and constants for workout summary parsing."""

from utils.pipeline.race_periods import WORKOUT_SUMMARY_RACE_PERIODS  # noqa: F401  (re-exported for process.py)

PARSER_VERSION = "1.9"

SUPPORTED_SPORTS = {"swimming", "cycling", "running"}
