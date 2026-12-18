"""Bounded push-to-talk capture; explicit start only, no microphone on import."""
import threading
import wave


class Microphone:
    def __init__(self, sample_rate=16000, max_seconds=30, device=None):
        self.sample_rate = sample_rate
        self.limit = sample_rate * max_seconds * 2
        self.device = device
        self.stream = None
        self.frames = bytearray()
        self.error = None
        self.lock = threading.Lock()

    def start(self):
        import sounddevice as sd
        if self.stream is not None:
            raise RuntimeError('already recording')
        self.frames = bytearray()
        self.error = None
        def capture(data, frames, time, status):
            with self.lock:
                if status:
                    self.error = 'audio capture overflow or device error'
                if len(self.frames) + len(data) > self.limit:
                    self.error = 'recording duration exceeded'
                    raise sd.CallbackStop()
                self.frames.extend(bytes(data))
        stream = sd.RawInputStream(samplerate=self.sample_rate, channels=1,
            dtype='int16', device=self.device, callback=capture)
        try:
            stream.start()
        except Exception:
            stream.close()
            raise
        self.stream = stream

    def stop(self, path):
        stream, self.stream = self.stream, None
        if stream is None:
            raise RuntimeError('not recording')
        stream.stop()
        stream.close()
        if self.error:
            raise RuntimeError(self.error)
        if len(self.frames) < self.sample_rate // 5 * 2:
            raise ValueError('recording too short')
        with wave.open(str(path), 'wb') as output:
            output.setnchannels(1)
            output.setsampwidth(2)
            output.setframerate(self.sample_rate)
            output.writeframes(self.frames)

    def close(self):
        if self.stream is not None:
            self.stream.abort()
            self.stream.close()
            self.stream = None
