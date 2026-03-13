from brokers.base_broker import BaseBroker, BrokerConnectionError, BrokerOrderError
from brokers.paper_broker import PaperBroker

__all__ = [
    "BaseBroker",
    "BrokerConnectionError",
    "BrokerOrderError",
    "PaperBroker",
]

# MT5Broker is imported conditionally because MetaTrader5 is Windows-only
try:
    from brokers.mt5_broker import MT5Broker
    __all__.append("MT5Broker")
except ImportError:
    pass
