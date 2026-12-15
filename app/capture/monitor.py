from mss import mss

from config.loader import ConfigError  # config imports nothing from app — no cycle


class MonitorManager:
    def __init__(self):

        self.sct = mss()

    def get_primary_monitor(self):

        # monitors[0] = virtual monitor
        # monitors[1] = first physical monitor

        return self.sct.monitors[1]

    def get_monitor(self, index=None):
        """Physical-monitor selection for the monitor_index config key.

        index None -> primary (today's behavior). int -> 0-based into PHYSICAL
        monitors (mss monitors[1:]); the virtual all-monitors entry at mss index 0
        is never selectable. Out-of-range raises ConfigError naming key, index,
        and the machine's physical monitor count.
        """
        if index is None:
            return self.get_primary_monitor()
        physical = len(self.sct.monitors) - 1
        if index < 0 or index >= physical:
            raise ConfigError(
                f"monitor_index: {index} out of range (this machine has "
                f"{physical} physical monitor(s)); set monitor_index to null for primary"
            )
        return self.sct.monitors[index + 1]

    def list_monitors(self):

        return self.sct.monitors
