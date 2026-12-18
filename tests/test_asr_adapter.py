import hashlib
import sys
import types

import pytest

from model.asr.config import ASRConfig
from model.asr.model import LocalWhisperASR
from model.asr.train import train, validate_transcript_sample


def _config(tmp_path, digest):
    return ASRConfig(
        model_id="test/whisper",
        revision="rev-1",
        local_path="ckpt",
        weights_sha256=digest,
        device="cpu",
        compute_type="int8",
        beam_size=1,
    )


def test_asr_config_hash_is_pinned(tmp_path):
    ckpt = tmp_path / "ckpt"
    ckpt.mkdir()
    payload = b"fake-ctranslate2-model"
    (ckpt / "model.bin").write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()
    config = _config(tmp_path, digest)
    assert config.verify_weights(tmp_path) is True
    with pytest.raises(ValueError, match="hash mismatch"):
        _config(tmp_path, "0" * 64).verify_weights(tmp_path)


def test_local_asr_adapter_returns_raw_transcript(tmp_path, monkeypatch):
    ckpt = tmp_path / "ckpt"
    ckpt.mkdir()
    payload = b"fake-ctranslate2-model"
    (ckpt / "model.bin").write_bytes(payload)
    audio = tmp_path / "sample.wav"
    audio.write_bytes(b"RIFFfake")

    class FakeSegment:
        start = 0.0
        end = 1.0
        text = " Hãy kiểm tra trạng thái máy."

    class FakeInfo:
        language = "vi"
        language_probability = 0.99
        duration = 1.0

    class FakeWhisperModel:
        def __init__(self, path, **kwargs):
            assert path.endswith("ckpt")

        def transcribe(self, path, **kwargs):
            return [FakeSegment()], FakeInfo()

    fake_module = types.ModuleType("faster_whisper")
    fake_module.WhisperModel = FakeWhisperModel
    monkeypatch.setitem(sys.modules, "faster_whisper", fake_module)

    adapter = LocalWhisperASR(_config(tmp_path, hashlib.sha256(payload).hexdigest()), tmp_path)
    result = adapter.transcribe(audio)
    assert result["text_raw"] == " Hãy kiểm tra trạng thái máy."
    assert result["language"] == "vi"
    assert result["segments"][0]["text"] == " Hãy kiểm tra trạng thái máy."
    assert result["device"] == "cpu" and result["compute_type"] == "int8"


def test_asr_training_boundary_requires_reviewed_contract():
    sample = {"audio_ref": "a.wav", "transcript_raw": "xin chào", "language": "vi",
              "review": {"status": "PENDING"}}
    assert validate_transcript_sample(sample) is True
    sample["review"] = {"status": "ACCEPTED"}
    with pytest.raises(ValueError, match="reviewer"):
        validate_transcript_sample(sample)
    with pytest.raises(NotImplementedError):
        train()
