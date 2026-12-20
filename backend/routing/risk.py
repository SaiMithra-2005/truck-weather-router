"""Weather risk classification: the thresholds and load rules from the brief.

Levels are ints so they can be compared, averaged and max()-ed.

Boundary handling (the brief's ranges touch at their edges):
  * Wind (mph) is lower-bound inclusive:  25-34 Moderate, 35-44 High, 45-54 Severe, >=55 No Travel.
  * Rain / snow (in/hr) are upper-bound inclusive, matching the "> x" wording of
    No Travel: rain 0.25 is Moderate, 1.00 is Severe, anything above 1.00 is No Travel.
"""
from dataclasses import dataclass

LOW, MODERATE, HIGH, SEVERE, NO_TRAVEL = range(5)
LEVEL_NAMES = ["Low", "Moderate", "High", "Severe", "No Travel"]

WIND_CUTS = (25, 35, 45, 55)
RAIN_CUTS = (0.10, 0.25, 0.50, 1.00)
SNOW_CUTS = (0.5, 1.0, 2.0, 3.0)

SEVERE_WIND_LOAD_LB = 40_000  # 35-44 mph and heavier than this -> Severe
NO_TRAVEL_WIND_LOAD_LB = 30_000  # 45-54 mph and heavier than this -> No Travel


def wind_level(mph: float) -> int:
    return sum(mph >= cut for cut in WIND_CUTS)


def precip_level(value: float, cuts: tuple) -> int:
    if value < cuts[0]:
        return LOW
    for level, cut in enumerate(cuts[1:], start=MODERATE):
        if value <= cut:
            return level
    return NO_TRAVEL


@dataclass(frozen=True)
class Assessment:
    level: int  # overall = worst of the three conditions
    wind: int
    rain: int
    snow: int
    load_rule: bool  # True when the load-weight rule raised the wind level


def assess(wind_mph: float, rain_in_hr: float, snow_in_hr: float, load_lbs: float) -> Assessment:
    wind = wind_level(wind_mph)
    load_rule = False
    if wind == SEVERE and load_lbs > NO_TRAVEL_WIND_LOAD_LB:  # 45-54 mph
        wind, load_rule = NO_TRAVEL, True
    elif wind == HIGH and load_lbs > SEVERE_WIND_LOAD_LB:  # 35-44 mph
        wind, load_rule = SEVERE, True
    rain = precip_level(rain_in_hr, RAIN_CUTS)
    snow = precip_level(snow_in_hr, SNOW_CUTS)
    return Assessment(max(wind, rain, snow), wind, rain, snow, load_rule)
