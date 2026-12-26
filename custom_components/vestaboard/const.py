"""Constants for the Vestaboard integration."""

from typing import Final

DOMAIN: Final = "vestaboard"

# justify (horizontal) and align (vertical) values
ALIGN_BOTTOM: Final = "bottom"
ALIGN_CENTER: Final = "center"
ALIGN_JUSTIFIED: Final = "justified"
ALIGN_LEFT: Final = "left"
ALIGN_RIGHT: Final = "right"
ALIGN_TOP: Final = "top"
ALIGN_HORIZONTAL: Final = [ALIGN_LEFT, ALIGN_RIGHT, ALIGN_CENTER, ALIGN_JUSTIFIED]
ALIGN_VERTICAL: Final = [ALIGN_TOP, ALIGN_BOTTOM, ALIGN_CENTER, ALIGN_JUSTIFIED]

CONF_ADDRESSES: Final = "addresses"
CONF_ALIGN: Final = "align"
CONF_ARRANGEMENT: Final = "arrangement"
CONF_BOARD: Final = "board"
CONF_BOARD_MODEL: Final = "board_model"
CONF_BYPASS_QUIET_HOURS: Final = "bypass_quiet_hours"
CONF_DURATION: Final = "duration"
CONF_ENABLEMENT_TOKEN: Final = "enablement_token"
CONF_ENTRY_TYPE: Final = "entry_type"
CONF_HEART: Final = "heart"
CONF_IDENTIFY: Final = "identify"
CONF_JUSTIFY: Final = "justify"
CONF_LAYOUT: Final = "layout"
CONF_MESSAGE: Final = "message"
CONF_MODEL: Final = "model"
CONF_QUIET_END: Final = "quiet_end"
CONF_QUIET_HOURS: Final = "quiet_hours"
CONF_QUIET_START: Final = "quiet_start"
CONF_SHOW_FRAME: Final = "show_frame"
CONF_STEP_INTERVAL_MS: Final = "step_interval_ms"
CONF_STEP_SIZE: Final = "step_size"
CONF_STRATEGY: Final = "strategy"
CONF_TRANSITIONS: Final = (
    "classic",
    "column",
    "reverse-column",
    "edges-to-center",
    "row",
    "diagonal",
    "random",
)
CONF_VBML: Final = "vbml"

DATA_HASS_CONFIG: Final = "hass_config"

ENTRY_TYPE_ARRAY: Final = "array"
ENTRY_TYPE_DEVICE: Final = "device"
ENTRY_TYPE_VIRTUAL: Final = "virtual"

COLOR_BLACK: Final = "black"
COLOR_WHITE: Final = "white"

SERVICE_MESSAGE: Final = "message"
