"""Constants for Window Safe Humidity."""

DOMAIN = "window_safe_humidity"
NAME = "Window Safe Humidity"
SUBENTRY_ROOM = "room"
SUBENTRY_PORTABLE = "portable"

CONF_HUMIDIFIER = "humidifier_entity"
CONF_DEHUMIDIFIER = "dehumidifier_entity"
CONF_CONTROL_TEMP = "control_temperature"
CONF_CONTROL_DP = "control_dew_point"
CONF_CONTROL_WINDOW = "control_window"
CONF_OUTDOOR = "outdoor_temperature"
CONF_OUTAGE = "outage_entity"

CONF_NAME = "name"
CONF_TEMP = "temperature"
CONF_DP = "dew_point"
CONF_WINDOW = "window"
CONF_K = "k_drawn"
CONF_K_OPEN = "k_open"
CONF_K_FILM = "k_drawn_film"
CONF_K_OPEN_FILM = "k_open_film"

CONF_ROOM = "room"
CONF_SWITCH = "switch_entity"
CONF_POWER = "power_sensor"
CONF_ENABLE = "enable_entity"
CONF_START = "start_time"
CONF_STOP = "stop_time"
CONF_NOTIFY = "notify_script"

SETTINGS = {
    "humidify_dew_point": ("Humidify target dew point", 30, 60, 50, True),
    "dehumidify_dew_point": ("Dehumidify target dew point", 45, 70, 55, True),
    "margin": ("Window condensation margin", 0, 10, 3, False),
}
PORTABLE_TARGET = ("Target dew point", 30, 60, 50, True)

HUM_RANGE = (15, 50)            # % RH, narrowed further by the device's own limits
DEHUM_RANGE = (35, 65)
MIN_GAP = 10                    # humidifier stays this far below the dehumidifier
RAISE_BAND = 1.3                # % RH of headroom needed before the humidifier goes up 1 %
FALLBACK_RH = 20                # when it can't tell what is safe
TICK_S = 60
REASSERT_S = 300
SMOOTH_S = 3 * 3600
OUTDOOR_MAX_AGE_S = 3 * 3600
ROOM_MAX_AGE_S = 6 * 3600
WINDOW_DELAY_S = 120
OUTAGE_UNKNOWN_S = 300
PORTABLE_ON_W = 5
PORTABLE_SETTLE_S = 30 * 60     # room stays out of the average this long after it stops
PORTABLE_BAND = 2
PORTABLE_EMPTY_S = 120
PORTABLE_BLIND_S = 15 * 60      # turned off after this long without a dew point
