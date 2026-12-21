"""Integration constants."""

DOMAIN = "temperature_collector"

CONF_MODEL = "model"
CONF_SLAVE = "slave"
CONF_TRANSPORT = "transport"
CONF_SERIAL_PORT = "serial_port"
CONF_BAUDRATE = "baudrate"

TRANSPORT_SERIAL = "serial"
TRANSPORT_TCP = "tcp"
TRANSPORT_RTU_TCP = "rtu_tcp"
TRANSPORTS = (TRANSPORT_SERIAL, TRANSPORT_TCP, TRANSPORT_RTU_TCP)

BAUDRATES = (1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200)
DEFAULT_BAUDRATE = 9600
DEFAULT_PORT = 502

OPT_INTERVAL = "interval"
DEFAULT_INTERVAL = 30

# Low-pass (EMA) time constant in seconds applied to every channel; 0 = off.
OPT_FILTER = "filter_time_constant"
FILTER_MAX = 3600

# How each NTC channel is read: {"1": {"source": "beta", "r25": 20.0, "beta": 4230.0}, ...}
OPT_PROBES = "probes"
PROBE_SOURCE = "source"
PROBE_R25 = "r25"
PROBE_BETA = "beta"
DEFAULT_R25 = 10.0
DEFAULT_BETA = 3950.0

# Consecutive failed reads before a repair issue is raised.
FAILURES_BEFORE_ISSUE = 5
ISSUE_NOT_RESPONDING = "not_responding"
ISSUE_REFUSED = "read_refused"

# Offsets rarely change: they are re-read every N update cycles and after every write.
OFFSET_REFRESH_EVERY = 10
