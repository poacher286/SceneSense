from mss import MSS

from config.loader import ConfigError  # config imports nothing from app — no cycle


class MonitorManager:
    # No held MSS instance: every method opens and closes its own, because a
    # held instance leaked one GDI-bearing MSS per MonitorManager construction
    # (the Settings UI constructs one per window).

    def get_primary_monitor(self):

        # monitors[0] = virtual monitor
        # monitors[1] = first physical monitor

        with MSS() as sct:
            return sct.monitors[1]

    def get_monitor(self, index=None):
        """Physical-monitor selection for the monitor_index config key.

        index None -> primary (today's behavior). int -> 0-based into PHYSICAL
        monitors (mss monitors[1:]); the virtual all-monitors entry at mss index 0
        is never selectable. Out-of-range raises ConfigError naming key, index,
        and the machine's physical monitor count.
        """
        if index is None:
            return self.get_primary_monitor()
        with MSS() as sct:
            monitors = sct.monitors
        physical = len(monitors) - 1
        if index < 0 or index >= physical:
            raise ConfigError(
                f"monitor_index: {index} out of range (this machine has "
                f"{physical} physical monitor(s)); set monitor_index to null for primary"
            )
        return monitors[index + 1]

    def list_monitors(self):

        with MSS() as sct:
            return sct.monitors
