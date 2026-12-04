class WakeEngine:
    def process(self, frame) -> bool:
        """Feed one int16 mono 16 kHz frame; True when the wake word is heard."""
        raise NotImplementedError

    def reset(self):
        pass
