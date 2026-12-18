"""ASR fine-tune/distill contract boundary.

The pinned runtime checkpoint is CTranslate2 int8 for fast local inference and is
not directly trainable. A fine-tuning/distillation run must start from a
trainable Hugging Face Whisper checkpoint, produce a new pinned artifact, and
pass WER review before replacing this runtime checkpoint. No ASR training is
executed by the voice pipeline.
"""


def validate_transcript_sample(record):
    required = {'audio_ref', 'transcript_raw', 'language', 'review'}
    if not isinstance(record, dict) or not required <= set(record):
        raise ValueError('ASR sample requires audio_ref/transcript_raw/language/review')
    if record['review'].get('status') not in {'PENDING', 'ACCEPTED', 'REJECTED'}:
        raise ValueError('invalid ASR review status')
    if record['review']['status'] == 'ACCEPTED' and not record['review'].get('reviewer'):
        raise ValueError('accepted ASR sample requires reviewer')
    return True


def train(*args, **kwargs):
    raise NotImplementedError(
        'ASR fine-tune/distill requires a trainable Whisper HF source checkpoint and reviewed transcripts; '
        'runtime faster-whisper checkpoint is inference-only'
    )
