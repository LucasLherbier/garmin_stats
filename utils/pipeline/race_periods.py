"""Single source of truth for race preparation periods.

TRAINING_RACE_PERIODS is the complete list, oldest first. Each entry:
start = first day of the preparation block, end = race day,
distance = race type (Olympic, Sprint, 70.3, 140.6, Marathon),
race = display name ending with the year.

Used by:
- preprocess_activities.assign_periods (trainingRace / offSeason tags)
- actions.race_metrics.race_options (Race tab)
- api.routes.overview (active race window)
- workout summaries, through the derived subset below

Adding a race = one entry here, plus one OFF_SEASON_FALSE_PERIODS entry
when it opens a new season. No other list to keep in sync.
"""

TRAINING_RACE_PERIODS = [
    {'start': '2022-05-02', 'end': '2022-07-16', 'distance': 'Olympic', 'race': 'Magog 2022'},
    {'start': '2022-05-02', 'end': '2022-09-10', 'distance': 'Olympic', 'race': 'Esprint Montréal 2022'},
    {'start': '2023-01-06', 'end': '2023-07-15', 'distance': 'Olympic', 'race': 'Magog 2023'},
    {'start': '2023-01-06', 'end': '2023-08-20', 'distance': '70.3', 'race': 'Mont Tremblant 2023'},
    {'start': '2023-01-06', 'end': '2023-09-10', 'distance': 'Sprint', 'race': 'Esprint Montréal 2023'},
    {'start': '2023-01-06', 'end': '2024-06-22', 'distance': 'Olympic', 'race': 'Mont Tremblant 2024'},
    {'start': '2023-12-04', 'end': '2024-07-14', 'distance': '140.6', 'race': 'Vitoria Gasteiz 2024'},
    {'start': '2024-12-30', 'end': '2025-09-07', 'distance': '70.3', 'race': 'Santa Cruz 2025'},
    {'start': '2024-12-30', 'end': '2025-09-21', 'distance': '70.3', 'race': 'Cervia 2025'},
    {'start': '2025-09-29', 'end': '2025-12-07', 'distance': '', 'race': 'California International Marathon 2025'},
    {'start': '2025-12-29', 'end': '2026-03-28', 'distance': '70.3', 'race': 'Oceanside 2026'},
    {'start': '2026-05-18', 'end': '2026-09-13', 'distance': '70.3', 'race': 'World Championships Nice 2026'},
    {'start': '2026-09-21', 'end': '2026-11-22', 'distance': '140.6', 'race': 'Cozumel 2026'},
    {'start': '2026-12-28', 'end': '2027-04-19', 'distance': 'Marathon', 'race': 'Boston 2027'},
]

OFF_SEASON_FALSE_PERIODS = [
    {'start': '2022-05-02', 'end': '2022-09-10'},
    {'start': '2023-01-06', 'end': '2023-09-10'},
    {'start': '2023-12-04', 'end': '2024-07-14'},
    {'start': '2024-12-30', 'end': '2025-09-21'},
    {'start': '2025-12-29', 'end': '2026-03-29'},
    {'start': '2026-05-18', 'end': '2026-09-13'},
    {'start': '2026-09-21', 'end': '2026-11-22'},
    {'start': '2026-12-28', 'end': '2027-04-19'},
]

# Workout summaries only parse recent preparations; historical races are
# not summarized. Derived, never copied: every current and future race
# period starting on or after this date is in scope.
WORKOUT_SUMMARY_PERIODS_FROM = "2024-12-30"

WORKOUT_SUMMARY_RACE_PERIODS = [
    period
    for period in TRAINING_RACE_PERIODS
    if period["start"] >= WORKOUT_SUMMARY_PERIODS_FROM
]
