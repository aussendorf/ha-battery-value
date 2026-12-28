"""Constants for Battery Value."""
DOMAIN = "battery_value"

CONF_PRICE_ENTITY = "price_entity"

CONF_GRID_MODE = "grid_mode"  # combined | separate
CONF_GRID_ENTITY = "grid_entity"  # combined sensor (signed)
CONF_GRID_POSITIVE_IS_IMPORT = "grid_positive_is_import"
CONF_GRID_IMPORT_ENTITY = "grid_import_entity"  # separate import sensor

CONF_BATT_MODE = "batt_mode"  # combined | separate
CONF_BATT_ENTITY = "batt_entity"
CONF_BATT_POSITIVE_IS_CHARGE = "batt_positive_is_charge"
CONF_BATT_CHARGE_ENTITY = "batt_charge_entity"
CONF_BATT_DISCHARGE_ENTITY = "batt_discharge_entity"

CONF_FEED_IN_FIXED = "feed_in_fixed"  # EUR/kWh
CONF_FEED_IN_ENTITY = "feed_in_entity"
CONF_EFFICIENCY = "efficiency"  # round trip in %
CONF_CAPACITY = "capacity_kwh"
CONF_SOC_ENTITY = "soc_entity"
CONF_INITIAL_PRICE = "initial_price_ct"  # ct/kWh
CONF_PV_ENTITY = "pv_entity"  # optional PV generation sensor
CONF_USE_MEASURED_EFF = "use_measured_efficiency"

MODE_COMBINED = "combined"
MODE_SEPARATE = "separate"

DEFAULT_FEED_IN = 0.08
DEFAULT_EFFICIENCY = 92.0
TICK_SECONDS = 30
MAX_GAP_SECONDS = 600  # larger gaps in power sensors are not integrated
GRID_SHARE_WINDOW_TICKS = 10  # rolling window (10 x 30 s = 5 min) for the grid/PV split
GRID_SHARE_TOLERANCE = 0.9  # grid import >= 90 % of the charge energy counts as grid charging
EFF_WINDOW_DAYS = 30  # window for the measured efficiency
EFF_MIN_THROUGHPUT_KWH = 15.0  # minimum charged energy in the window before an estimate is shown
