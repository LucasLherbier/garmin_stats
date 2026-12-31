import os
import pandas as pd
from datetime import timedelta
import logging
from utils.utils_gcp import bucket, upload_to_gcs, upload_to_bigquery, log_to_bigquery

# Configure logging
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
if not logger.handlers:
    console_handler = logging.StreamHandler()
    console_handler.setFormatter(logging.Formatter('%(message)s'))
    logger.addHandler(console_handler)
logger.propagate = False

script_dir = os.path.dirname(os.path.abspath(__file__))


def load_and_clean_data(df):
    """Load and clean data from a raw DataFrame."""
    # Ensure string columns are strings to avoid .str accessor errors
    for col in ['activityType', 'activityName', 'locationName']:
        if col in df.columns:
            df[col] = df[col].astype(str).replace('nan', '')

    numeric_cols = [
        'averageHR', 'maxHR', 'minHR', 'distance', 'calories', 'averageTemperature',
        'maxTemperature', 'minTemperature', 'waterEstimated', 'elevationGain',
        'elevationLoss', 'maxElevation', 'minElevation', 'averageSpeed', 'maxSpeed',
        'averageRunCadence', 'maxRunCadence', 'totalNumberOfStrokes', 'averageStrokeDistance',
        'averageSwolf', 'averageSwimCadence', 'maxSwimCadence', 'trainingEffect',
        'moderateIntensityMinutes', 'vigorousIntensityMinutes', 'steps', 'differenceBodyBattery'
    ]
    for col in numeric_cols:
        if col in df.columns:
            df[col] = df[col].astype(str).str.replace(',', '.').str.replace('--', '0')
            df[col] = pd.to_numeric(df[col], errors='coerce')
    df['distance'] = df['distance'] / 1000  # Convert distance to kilometers
    if 'startTimeLocal' in df.columns:
        df['startTimeLocal'] = pd.to_datetime(df['startTimeLocal'])
        df['Day'] = df['startTimeLocal'].dt.date
        df['Week'] = df['startTimeLocal'].apply(lambda x: (x - timedelta(days=x.dayofweek))).dt.date
        df['Month'] = df['startTimeLocal'].to_numpy().astype('datetime64[M]')
    if 'duration' in df.columns:
        df['durationFormatted'] = df['duration'].apply(
            lambda x: f"{int(x // 3600):02d}:{int((x % 3600) // 60):02d}:{int(x % 60):02d}"
        )
    return df

def split_biking_musculation_activities_2023(df):
    """Split activities containing 'Bike Indoor & Musculation' into two separate activities."""
    if 'activityName' not in df.columns:
        return df
    mask = df['activityName'].str.contains('&')
    if not mask.any():
        return df
    df['duration_seconds'] = df['duration']
    split_rows = df[mask].copy()
    new_rows = pd.concat([
        split_rows.assign(
            activityType='virtual_cycling',
            activityName='Bike Indoor',
            distance=30,
            calories=split_rows['calories'] // 2,
            duration=split_rows['duration_seconds'] / 2
        ),
        split_rows.assign(
            activityType='gym_fitness',
            activityName='Muscular Reinforcement',
            distance=30,
            calories=split_rows['calories'] // 2,
            duration=split_rows['duration_seconds'] / 2
        )
    ])
    df = pd.concat([df[~mask], new_rows]).reset_index(drop=True)
    return df

def harmonize_zwift_activities(df):
    """Harmonize heart rate values for Zwift activities."""
    # Guard: check for required columns
    if not all(col in df.columns for col in ['startTimeLocal', 'activityName', 'averageHR', 'maxHR', 'Day']):
        return df
        
    # User's guard: If no null HR values exist in the entire dataframe, skip merging but still filter Cardio Zwift
    if df[['averageHR', 'maxHR']].isna().any().any():
        unique_days = df['Day'].unique()
        for day in unique_days:
            # Find the HR from the watch (Cardio Zwift) for this day
            cardio_mask = (df['Day'] == day) & (df['activityName'] == "Cardio Zwift")
            if cardio_mask.any():
                max_avg_hr = df.loc[cardio_mask, 'averageHR'].max()
                max_max_hr = df.loc[cardio_mask, 'maxHR'].max()
                
                # Fill ONLY the Zwift activities on this day that are missing HR
                zwift_mask = (df['Day'] == day) & (df['activityName'].str.startswith('Zwift', na=False))
                df.loc[zwift_mask & df['averageHR'].isna(), 'averageHR'] = max_avg_hr
                df.loc[zwift_mask & df['maxHR'].isna(), 'maxHR'] = max_max_hr
                
    df = df.loc[df['activityName'] != "Cardio Zwift"]
    return df


def standardize_activity_types(df):
    """Standardize activity types for better categorization."""
    if 'activityType' not in df.columns:
        return df

    activity_mapping = {
        'cycling': 'cycling',
        'biking': 'cycling',
        'virtual_ride': 'cycling',
        'running': 'running',
        'swimming': 'swimming',
        'rowing': 'rowing',
        'walking': 'hiking',
        'hiking': 'hiking',
        'strength_training': 'musculation',
        'backcountry_skiing': 'backcountry_skiing',
        'cross_country_skiing_ws': 'cross_country_skiing',
        'skate_skiing_ws': 'cross_country_skiing',
        'resort_skiing': 'skiing',
        'fitness_equipment': 'physical_reinforcement',
        'indoor_cardio': 'physical_reinforcement',
    }

    df['activityTypeGrouped'] = None  # Initialize the column

    for old, new in activity_mapping.items():
        df.loc[df['activityType'].str.contains(old, case=False, na=False), 'activityTypeGrouped'] = new

    # Handle gym activities
    df.loc[df['activityType'].str.contains('gym', case=False, na=False), 'activityTypeGrouped'] = 'gym_fitness'

    # Handle swimming distance
    df.loc[(df['activityType'].str.contains('swim', case=False, na=False)) & (df['distance'] > 100), 'distance'] /= 1000

    return df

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
    {'start': '2026-12-28', 'end': '2027-04-19', 'distance': '', 'race': 'Boston Marathon 2027'},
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

def assign_periods(row):
    """Assign training periods and off-season status."""
    date = row['startTimeLocal']
    races = []
    off_season = True
    for period in TRAINING_RACE_PERIODS:
        if pd.to_datetime(period['start']) <= date < pd.to_datetime(period['end']):
            races.append(period['race'])
    for period in OFF_SEASON_FALSE_PERIODS:
        if pd.to_datetime(period['start']) <= date <= pd.to_datetime(period['end']):
            off_season = False
    return pd.Series({'trainingRace': races, 'offSeason': off_season})

def save_processed_data(df, last_week_date):
    """Save processed data to GCS and BigQuery."""
    output_columns = [
        'activityId', 'activityName', 'activityType', 'activityTypeGrouped',
        'startTimeLocal', 'Day', 'Week', 'Month', 'duration', 'durationFormatted',
        'distance', 'calories', 'averageHR', 'maxHR', 'minHR', 'averageTemperature',
        'maxTemperature', 'minTemperature', 'waterEstimated', 'elevationGain',
        'elevationLoss', 'maxElevation', 'minElevation', 'averageSpeed', 'maxSpeed',
        'averageRunCadence', 'maxRunCadence', 'totalNumberOfStrokes', 'averageStrokeDistance',
        'averageSwolf', 'averageSwimCadence', 'maxSwimCadence', 'trainingEffect',
        'trainingEffectLabel', 'moderateIntensityMinutes', 'vigorousIntensityMinutes',
        'steps', 'locationName', 'differenceBodyBattery', 'trainingRace', 'offSeason',
        'processed_at'
    ]
    
    # 1. Prepare the data (Ensure all columns exist)
    for col in output_columns:
        if col not in df.columns:
            df[col] = None
    
    # Format lists as strings for database compatibility (BQ)
    final_df = df[output_columns].copy()
    final_df['processed_at'] = pd.Timestamp.now()
    final_df['trainingRace'] = final_df['trainingRace'].apply(lambda x: ', '.join(x) if isinstance(x, list) else '')


    # 2. Save to GCS (Backup)
    month_str = pd.to_datetime(last_week_date).strftime("%Y-%m")
    gcs_path = f"data/processed/{month_str}/{last_week_date}_activities_processed_.csv"
    upload_to_gcs(final_df, gcs_path, f"{last_week_date}_processed")
    
    # 3. Save to BigQuery (GCP Database with Deduplication)
    success_bq = upload_to_bigquery(final_df, "activities")
        
    return final_df



def main_preprocess(last_week_date, df_weekly_raw):
    """Main preprocessing function."""
    df = load_and_clean_data(df_weekly_raw)
    df = split_biking_musculation_activities_2023(df)
    df = harmonize_zwift_activities(df)
    df = standardize_activity_types(df)
    df[['trainingRace', 'offSeason']] = df.apply(assign_periods, axis=1)
    processed_df = save_processed_data(df, last_week_date)
    return processed_df
