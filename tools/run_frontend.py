"""Run: python -m tools.run_frontend --sandbox [--tts]. No real OS tool dispatch."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from queue import Queue, Empty
import tempfile

COLORS = {'IDLE': (70, 75, 85), 'LISTENING': (170, 40, 40),
          'TRANSCRIBING': (160, 95, 20), 'ANALYZING': (140, 120, 20),
          'CALLING_TOOL': (110, 50, 150), 'WAITING_USER': (30, 90, 145),
          'COMPLETED': (30, 120, 65), 'ERROR': (110, 20, 25)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--sandbox', action='store_true')
    parser.add_argument('--tts', action='store_true')
    args = parser.parse_args()
    import pygame
    from runtime.microphone import Microphone
    from runtime.windows_tts import WindowsAnTTS
    from tools.voice_session import VoiceSession
    pygame.init()
    window = pygame.display.set_mode((850, 650))
    pygame.display.set_caption('JackAgent — fake executors only')
    font = pygame.font.SysFont('segoeui', 21)
    tick = pygame.time.Clock()
    messages = Queue()
    state, text, questions = 'ANALYZING', 'Đang nạp agent...', []
    target = None
    mic = Microphone()
    temporary = tempfile.TemporaryDirectory(prefix='jackagent-mic-')
    path = Path(temporary.name) / 'utterance.wav'
    executor = ThreadPoolExecutor(max_workers=1)
    def emit(s, t, q):
        messages.put((s, t, q))
    future = executor.submit(VoiceSession, Path(__file__).resolve().parents[1], sandbox=args.sandbox)
    session = None
    busy = True
    recording = False
    sound = None
    def process(binding):
        try:
            reply = session.process(path, binding, emit)
            if args.tts and reply:
                messages.put(('AUDIO', WindowsAnTTS().audio(reply), []))
        except Exception as exc:
            emit('ERROR', f'{type(exc).__name__}: xử lý thất bại; chưa xác nhận hoàn tất.', [])
    button = pygame.Rect(20, 70, 810, 60)
    running = True
    try:
        while running:
            if future and future.done():
                try:
                    value = future.result()
                    if session is None:
                        session = value
                        state, text = 'IDLE', 'Agent sẵn sàng (sandbox/fake tools).'
                except Exception:
                    state, text = 'ERROR', 'Không khởi động được: kiểm checkpoint và bootstrap skill; dùng --sandbox để thử cách ly.'
                future, busy = None, False
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    running = False
                elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                    if button.collidepoint(event.pos) and session and not busy and not recording:
                        try:
                            if sound:
                                sound.stop()
                            mic.start()
                            recording, state = True, 'LISTENING'
                        except Exception:
                            state, text = 'ERROR', 'Không mở được microphone.'
                    elif not busy and not recording:
                        index = (event.pos[1] - 420) // 40
                        if 0 <= index < len(questions):
                            q = questions[index]
                            target = {'source': 'ui', 'task_id': q['task_id'],
                                      'question_id': q['question_id'], 'surface': q['text']}
                elif event.type == pygame.MOUSEBUTTONUP and event.button == 1 and recording:
                    recording = False
                    try:
                        mic.stop(path)
                        future = executor.submit(process, target)
                        target, busy = None, True
                    except Exception:
                        state, text = 'ERROR', 'Audio quá ngắn/quá dài hoặc lỗi thiết bị; hãy thu lại.'
            try:
                while True:
                    s, t, q = messages.get_nowait()
                    if s == 'AUDIO':
                        try:
                            sound = pygame.mixer.Sound(file=t)
                            if not recording:
                                sound.play()
                        except Exception:
                            state = 'ERROR'  # Retain text on playback failure.
                    else:
                        state, text, questions = s, t, q
            except Empty:
                pass
            window.fill(COLORS[state])
            window.blit(font.render(state, True, 'white'), (20, 20))
            pygame.draw.rect(window, (35, 35, 40), button)
            window.blit(font.render('Giữ chuột để nói — thả để gửi', True, 'white'), (40, 85))
            # Wrap presentation only; never truncate or modify submitted text.
            lines = []
            for paragraph in str(text).splitlines():
                line = ''
                for word in paragraph.split():
                    if font.size(line + ' ' + word)[0] > 800:
                        lines.append(line)
                        line = word
                    else:
                        line = (line + ' ' + word).strip()
                lines.append(line)
            for i, line in enumerate(lines[:9]):
                window.blit(font.render(line, True, 'white'), (20, 150 + i * 27))
            for i, q in enumerate(questions[:5]):
                label = ('> ' if target and target['question_id'] == q['question_id'] else '') + q['question_id']
                window.blit(font.render(label, True, 'white'), (20, 420 + i * 40))
            pygame.display.flip()
            tick.tick(30)
    finally:
        mic.close()
        # Queue teardown on the same single worker that owns SQLite.
        if session:
            executor.submit(session.close).result()
        elif future:
            try:
                loaded = future.result()
                if loaded is not None:
                    executor.submit(loaded.close).result()
            except Exception:
                pass
        executor.shutdown(wait=True, cancel_futures=True)
        temporary.cleanup()
        pygame.quit()


if __name__ == '__main__':
    main()
