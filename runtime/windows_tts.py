"""Windows Vietnamese TTS; exact voice, no silent fallback."""
import asyncio
import io


class WindowsAnTTS:
    async def synthesize(self, text):
        from winrt.windows.media.speechsynthesis import SpeechSynthesizer
        from winrt.windows.storage.streams import DataReader
        synth = SpeechSynthesizer()
        try:
            voices = [v for v in SpeechSynthesizer.all_voices
                      if v.language.lower() == 'vi-vn' and v.display_name == 'Microsoft An']
            if len(voices) != 1:
                raise RuntimeError('Microsoft An voice unavailable')
            synth.voice = voices[0]
            stream = await synth.synthesize_text_to_stream_async(text)
            try:
                reader = DataReader(stream.get_input_stream_at(0))
                try:
                    size = await reader.load_async(stream.size)
                    data = bytearray(size)
                    reader.read_bytes(data)
                    return bytes(data)
                finally:
                    reader.close()
            finally:
                stream.close()
        finally:
            synth.close()

    def audio(self, text):
        return io.BytesIO(asyncio.run(self.synthesize(text)))
