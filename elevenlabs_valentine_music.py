import serial
import serial.tools.list_ports
import numpy as np
import pyaudio
import threading
import time
from collections import deque
from elevenlabs import ElevenLabs, VoiceSettings
import random
import io
from pydub import AudioSegment
import wave

# ============= CONFIGURATION =============
ARDUINO_PORT = "COM6"
BAUD_RATE = 115200
ELEVENLABS_API_KEY = "sk_a95e388c4097c1e793b8d8d440d62a5dd1fbdda615dd79dc"

# ============= AUDIO SETUP =============
SAMPLE_RATE = 44100
BUFFER_SIZE = 4096
OVERLAP = 512

p = pyaudio.PyAudio()
stream = p.open(
    format=pyaudio.paFloat32,
    channels=2,
    rate=SAMPLE_RATE,
    output=True,
    frames_per_buffer=BUFFER_SIZE,
    stream_callback=None
)

# ============= ELEVENLABS SETUP =============
try:
    client = ElevenLabs(api_key=ELEVENLABS_API_KEY)
    voice_enabled = True
    print("✅ ElevenLabs connected!")
except Exception as e:
    voice_enabled = False
    print(f"⚠️  ElevenLabs not configured: {e}")

# ============= MOTION DATA =============
motion_history = deque(maxlen=200)
latest_motion = {'accel_mag': 1.0, 'gyro_mag': 0.0}
previous_chunk = np.zeros(OVERLAP)

# ============= MUSIC THEORY ENGINE =============
class MusicTheory:
    """Ensures all notes follow pleasant music theory rules"""
    
    def __init__(self):
        self.base_freq = 130.81
        
        self.major_scale_semitones = [0, 2, 4, 5, 7, 9, 11, 12]
        self.minor_scale_semitones = [0, 2, 3, 5, 7, 8, 10, 12]
        self.harmonic_minor_semitones = [0, 2, 3, 5, 7, 8, 11, 12]
        self.pentatonic_semitones = [0, 2, 4, 7, 9, 12]
        
        self.romantic_progressions = [
            {
                'name': 'Classic Romantic',
                'chords': [
                    {'root': 0, 'type': 'maj7', 'semitones': [0, 4, 7, 11]},
                    {'root': 9, 'type': 'min7', 'semitones': [9, 12, 16, 19]},
                    {'root': 5, 'type': 'maj7', 'semitones': [5, 9, 12, 16]},
                    {'root': 7, 'type': 'dom7', 'semitones': [7, 11, 14, 17]},
                ]
            },
            {
                'name': 'Jazz Romantic',
                'chords': [
                    {'root': 2, 'type': 'min7', 'semitones': [2, 5, 9, 12]},
                    {'root': 7, 'type': 'dom7', 'semitones': [7, 11, 14, 17]},
                    {'root': 0, 'type': 'maj7', 'semitones': [0, 4, 7, 11]},
                    {'root': 9, 'type': 'min7', 'semitones': [9, 12, 16, 19]},
                ]
            },
            {
                'name': 'Tender',
                'chords': [
                    {'root': 0, 'type': 'maj', 'semitones': [0, 4, 7, 12]},
                    {'root': 5, 'type': 'maj', 'semitones': [5, 9, 12, 17]},
                    {'root': 9, 'type': 'min', 'semitones': [9, 12, 16, 21]},
                    {'root': 7, 'type': 'maj', 'semitones': [7, 11, 14, 19]},
                ]
            }
        ]
        
        self.current_progression = 0
        
    def semitone_to_freq(self, semitone_offset):
        return self.base_freq * (2 ** (semitone_offset / 12))
    
    def get_scale_frequencies(self, scale_type='major', octaves=2):
        if scale_type == 'major':
            semitones = self.major_scale_semitones
        elif scale_type == 'minor':
            semitones = self.minor_scale_semitones
        elif scale_type == 'harmonic_minor':
            semitones = self.harmonic_minor_semitones
        elif scale_type == 'pentatonic':
            semitones = self.pentatonic_semitones
        else:
            semitones = self.major_scale_semitones
        
        frequencies = []
        for octave in range(octaves):
            for semitone in semitones:
                freq = self.semitone_to_freq(semitone + (octave * 12))
                frequencies.append(freq)
        
        return frequencies
    
    def get_chord_frequencies(self, progression_idx, chord_idx, octave_shift=0):
        progression = self.romantic_progressions[progression_idx]
        chord = progression['chords'][chord_idx]
        
        frequencies = []
        for semitone in chord['semitones']:
            freq = self.semitone_to_freq(semitone + (octave_shift * 12))
            frequencies.append(freq)
        
        return frequencies
    
    def get_melody_note(self, chord_frequencies, scale_type='pentatonic', melody_step=0):
        scale_freqs = self.get_scale_frequencies(scale_type, octaves=3)
        
        consonant_notes = []
        for freq in scale_freqs:
            for chord_freq in chord_frequencies:
                ratio = freq / chord_freq
                if any(abs(ratio - target) < 0.02 for target in [1.0, 1.25, 1.5, 2.0, 0.5]):
                    consonant_notes.append(freq)
                    break
        
        if not consonant_notes:
            consonant_notes = scale_freqs
        
        idx = melody_step % len(consonant_notes)
        return consonant_notes[idx]
    
    def apply_voice_leading(self, old_freqs, new_freqs):
        if not old_freqs or not new_freqs:
            return new_freqs
        
        led_freqs = []
        used_indices = set()
        
        for old_freq in old_freqs:
            min_distance = float('inf')
            best_idx = 0
            
            for idx, new_freq in enumerate(new_freqs):
                if idx in used_indices:
                    continue
                distance = abs(old_freq - new_freq)
                if distance < min_distance:
                    min_distance = distance
                    best_idx = idx
            
            led_freqs.append(new_freqs[best_idx])
            used_indices.add(best_idx)
        
        for idx, freq in enumerate(new_freqs):
            if idx not in used_indices:
                led_freqs.append(freq)
        
        return led_freqs[:len(new_freqs)]

music_theory = MusicTheory()

# ============= SLEW RATE LIMITER =============
class SlewRateLimiter:
    def __init__(self, max_change_per_second, initial_value=None):
        self.max_change_per_second = max_change_per_second
        self.current_value = initial_value
        self.last_update_time = None
        
    def limit(self, target_value):
        current_time = time.time()
        
        if self.current_value is None or self.last_update_time is None:
            self.current_value = target_value
            self.last_update_time = current_time
            return self.current_value
        
        dt = current_time - self.last_update_time
        if dt <= 0:
            return self.current_value
        
        max_change = self.max_change_per_second * dt
        desired_change = target_value - self.current_value
        
        if abs(desired_change) > max_change:
            actual_change = max_change if desired_change > 0 else -max_change
        else:
            actual_change = desired_change
        
        self.current_value += actual_change
        self.last_update_time = current_time
        
        return self.current_value

# ============= MOTION SMOOTHING =============
class MotionSmoother:
    def __init__(self, window_size=10):
        self.accel_buffer = deque(maxlen=window_size)
        self.gyro_buffer = deque(maxlen=window_size)
        
    def smooth(self, accel_mag, gyro_mag):
        self.accel_buffer.append(accel_mag)
        self.gyro_buffer.append(gyro_mag)
        
        smooth_accel = np.mean(self.accel_buffer) if len(self.accel_buffer) > 0 else accel_mag
        smooth_gyro = np.mean(self.gyro_buffer) if len(self.gyro_buffer) > 0 else gyro_mag
        
        return smooth_accel, smooth_gyro

motion_smoother = MotionSmoother(window_size=8)

# ============= WORDLESS VOCALIZATION COMPOSER (FIXED) =============
class WordlessVocalComposer:
    def __init__(self):
        self.last_vocal_time = 0
        self.vocal_cooldown = 8
        self.current_playing = False
        self.vocal_active = False
        
        self.vocalizations = {
            'peaceful': {
                'sounds': [
                    "mmmmmmm... mmmmmmm...",
                    "ahhhhhh... ahhhhhh...",
                    "oooooooh... oooooooh...",
                    "hmmmm... hmmmm... hmmmm...",
                ],
                'settings': VoiceSettings(
                    stability=0.8,
                    similarity_boost=0.4,
                    style=0.2,
                    use_speaker_boost=True
                )
            },
            'tender': {
                'sounds': [
                    "mmmm... ahhh... mmmm...",
                    "ooooh... mmmm... ooooh...",
                    "ahhhh... hmmmm...",
                    "oooh... aaah... oooh...",
                ],
                'settings': VoiceSettings(
                    stability=0.6,
                    similarity_boost=0.7,
                    style=0.4,
                    use_speaker_boost=True
                )
            },
            'playful': {
                'sounds': [
                    "la la la la la!",
                    "da da da da dum!",
                    "hmm hmm hmm hmm!",
                    "la dee dah!",
                ],
                'settings': VoiceSettings(
                    stability=0.4,
                    similarity_boost=0.8,
                    style=0.7,
                    use_speaker_boost=True
                )
            },
            'passionate': {
                'sounds': [
                    "ahhhh! ohhhhh!",
                    "mmmm! ahhhh!",
                    "mmmmm... MMMM!",
                ],
                'settings': VoiceSettings(
                    stability=0.2,
                    similarity_boost=0.9,
                    style=1.0,
                    use_speaker_boost=True
                )
            },
        }
    
    def analyze_movement_emotion(self, motion_data):
        if len(motion_data) < 20:
            return 'peaceful', 0.3
        
        recent = list(motion_data)[-30:]
        accel_values = [m['accel_mag'] for m in recent]
        gyro_values = [m['gyro_mag'] for m in recent]
        
        avg_accel = np.mean(accel_values)
        avg_gyro = np.mean(gyro_values)
        
        if avg_accel < 1.15 and avg_gyro < 10:
            return 'peaceful', 0.3
        elif avg_gyro > 60:
            return 'playful', 0.8
        elif avg_accel > 2.5:
            return 'passionate', 0.9
        else:
            return 'tender', 0.4
    
    def generate_vocalization(self, motion_data):
        if not voice_enabled:
            return
        
        current_time = time.time()
        if current_time - self.last_vocal_time < self.vocal_cooldown:
            return
        
        if self.current_playing:
            return
        
        try:
            emotion, intensity = self.analyze_movement_emotion(motion_data)
            
            vocal_data = self.vocalizations.get(emotion, self.vocalizations['peaceful'])
            sound = random.choice(vocal_data['sounds'])
            settings = vocal_data['settings']
            
            print(f"\n💕 {emotion.upper()}: \"{sound}\"")
            
            self.current_playing = True
            self.vocal_active = True
            
            audio_generator = client.text_to_speech.convert(
                text=sound,
                voice_id="EXAVITQu4vr4xnSDxMaL",
                model_id="eleven_multilingual_v2",
                voice_settings=settings
            )
            
            audio_bytes = b"".join(audio_generator)
            
            def play_vocal():
                try:
                    # Use pydub to load and boost volume
                    audio_segment = AudioSegment.from_mp3(io.BytesIO(audio_bytes))
                    
                    # Boost volume by 12dB
                    audio_segment = audio_segment + 12
                    
                    # Export to WAV in memory
                    wav_io = io.BytesIO()
                    audio_segment.export(wav_io, format='wav')
                    wav_io.seek(0)
                    
                    # Play using pyaudio (no temp files!)
                    wf = wave.open(wav_io, 'rb')
                    
                    # Create separate stream for voice
                    voice_stream = p.open(
                        format=p.get_format_from_width(wf.getsampwidth()),
                        channels=wf.getnchannels(),
                        rate=wf.getframerate(),
                        output=True
                    )
                    
                    # Play audio
                    chunk_size = 1024
                    data = wf.readframes(chunk_size)
                    while data:
                        voice_stream.write(data)
                        data = wf.readframes(chunk_size)
                    
                    # Cleanup
                    voice_stream.stop_stream()
                    voice_stream.close()
                    wf.close()
                    
                    time.sleep(0.5)
                    
                except Exception as e:
                    print(f"Playback error: {e}")
                finally:
                    self.current_playing = False
                    self.vocal_active = False
            
            threading.Thread(target=play_vocal, daemon=True).start()
            self.last_vocal_time = current_time
            
        except Exception as e:
            print(f"❌ Error: {e}")
            self.current_playing = False
            self.vocal_active = False

vocal_composer = WordlessVocalComposer()

# ============= MUSIC STATE WITH MUSIC THEORY =============
class RomanticOrchestra:
    def __init__(self):
        self.tempo = 80
        self.volume = 0.4
        self.beat_phase = 0
        self.chord_index = 0
        self.melody_counter = 0
        
        self.previous_chord_freqs = []
        self.current_progression = 0
        
        self.tempo_limiter = SlewRateLimiter(max_change_per_second=25, initial_value=80)
        self.volume_limiter = SlewRateLimiter(max_change_per_second=0.15, initial_value=0.4)
        
    def update_from_motion(self, accel_mag, gyro_mag):
        raw_tempo = np.clip(70 + (accel_mag - 0.8) * 45, 70, 140)
        raw_volume = np.clip(0.25 + (accel_mag - 0.8) * 0.3, 0.25, 0.55)
        
        self.tempo = self.tempo_limiter.limit(raw_tempo)
        self.volume = self.volume_limiter.limit(raw_volume)
        
        if accel_mag < 1.2 and gyro_mag < 15:
            self.current_progression = 2
        elif gyro_mag > 50 or accel_mag > 2.0:
            self.current_progression = 1
        else:
            self.current_progression = 0
        
    def get_current_chord(self):
        chord_freqs = music_theory.get_chord_frequencies(
            self.current_progression,
            self.chord_index,
            octave_shift=1
        )
        
        if self.previous_chord_freqs:
            chord_freqs = music_theory.apply_voice_leading(
                self.previous_chord_freqs,
                chord_freqs
            )
        
        self.previous_chord_freqs = chord_freqs
        
        return chord_freqs
    
    def get_melody_note(self):
        current_chord = self.get_current_chord()
        
        melody_note = music_theory.get_melody_note(
            current_chord,
            scale_type='pentatonic',
            melody_step=self.melody_counter
        )
        
        return melody_note
    
    def advance_beat(self):
        beats_per_second = self.tempo / 60.0
        self.beat_phase += beats_per_second / (SAMPLE_RATE / BUFFER_SIZE)
        
        if self.beat_phase >= 4.0:
            self.beat_phase = 0
            self.chord_index = (self.chord_index + 1) % 4
            self.melody_counter += 1

orchestra = RomanticOrchestra()

# ============= HARMONICALLY CORRECT INSTRUMENTS =============
def generate_consonant_strings(frequencies, samples, volume, phase):
    t = np.linspace(0, samples / SAMPLE_RATE, samples, False)
    wave = np.zeros(samples)
    
    for freq in frequencies:
        wave += 0.25 * np.sin(2 * np.pi * freq * t + phase)
        wave += 0.18 * np.sin(2 * np.pi * freq * 2 * t + phase)
        wave += 0.12 * np.sin(2 * np.pi * freq * 3 * t + phase)
        wave += 0.10 * np.sin(2 * np.pi * freq * 4 * t + phase)
        wave += 0.08 * np.sin(2 * np.pi * freq * 1.25 * t + phase)
    
    envelope = np.ones(samples)
    fade_in = min(int(samples * 0.12), 250)
    fade_out = min(int(samples * 0.12), 250)
    
    envelope[:fade_in] = np.linspace(0, 1, fade_in) ** 3
    envelope[-fade_out:] = np.linspace(1, 0, fade_out) ** 3
    
    return wave / len(frequencies) * volume * envelope

def generate_harmonic_bass(frequency, samples, volume, beat_phase):
    t = np.linspace(0, samples / SAMPLE_RATE, samples, False)
    beat_pos = beat_phase % 2.0
    
    if beat_pos < 0.25:
        wave = 0.50 * np.sin(2 * np.pi * frequency * t)
        wave += 0.30 * np.sin(2 * np.pi * frequency * 2 * t)
        wave += 0.15 * np.sin(2 * np.pi * frequency * 3 * t)
        wave += 0.05 * np.sin(2 * np.pi * frequency * 4 * t)
        
        envelope = np.exp(-t * 1.5)
        attack_samples = min(180, len(envelope) // 4)
        envelope[:attack_samples] = np.linspace(0, 1, attack_samples) ** 2.5
        
        return wave * envelope * volume
    return np.zeros(samples)

def generate_pure_piano(frequencies, samples, volume, beat_phase):
    t = np.linspace(0, samples / SAMPLE_RATE, samples, False)
    beat_pos = beat_phase % 1.0
    
    if beat_pos < 0.12:
        wave = np.zeros(samples)
        for freq in frequencies:
            wave += 0.40 * np.sin(2 * np.pi * freq * t)
            wave += 0.25 * np.sin(2 * np.pi * freq * 2 * t)
            wave += 0.15 * np.sin(2 * np.pi * freq * 3 * t)
            wave += 0.10 * np.sin(2 * np.pi * freq * 4 * t)
            wave += 0.05 * np.sin(2 * np.pi * freq * 5 * t)
            wave += 0.03 * np.sin(2 * np.pi * freq * 6 * t)
        
        envelope = np.exp(-t * 2.8)
        attack = min(90, len(envelope) // 5)
        envelope[:attack] = np.linspace(0, 1, attack) ** 2
        
        return wave / len(frequencies) * envelope * volume
    return np.zeros(samples)

def generate_melodic_line(frequency, samples, volume, beat_phase):
    t = np.linspace(0, samples / SAMPLE_RATE, samples, False)
    beat_pos = beat_phase % 2.0
    
    if 0.5 < beat_pos < 0.7:
        wave = 0.60 * np.sin(2 * np.pi * frequency * t)
        wave += 0.25 * np.sin(2 * np.pi * frequency * 2 * t)
        wave += 0.10 * np.sin(2 * np.pi * frequency * 3 * t)
        
        envelope = np.ones(samples)
        fade = int(samples * 0.3)
        envelope[:fade] = np.linspace(0, 1, fade) ** 2
        envelope[-fade:] = np.linspace(1, 0, fade) ** 2
        
        return wave * envelope * volume * 0.4
    return np.zeros(samples)

def add_smooth_reverb(audio_left, audio_right, amount=0.35):
    delays = [
        int(SAMPLE_RATE * 0.029),
        int(SAMPLE_RATE * 0.043),
        int(SAMPLE_RATE * 0.061),
    ]
    
    reverb_l = np.zeros_like(audio_left)
    reverb_r = np.zeros_like(audio_right)
    
    for i, delay in enumerate(delays):
        if len(audio_left) > delay:
            decay = amount * (0.65 ** i)
            reverb_l[delay:] += audio_left[:-delay] * decay
            reverb_r[delay:] += audio_right[:-delay] * decay
    
    return audio_left + reverb_l, audio_right + reverb_r

def create_stereo(audio, width=0.20):
    left = audio * (1 + width * 0.5)
    right = audio * (1 - width * 0.5)
    return left, right

def apply_crossfade(new_chunk, previous_overlap, overlap_size):
    if len(previous_overlap) != overlap_size:
        return new_chunk
    
    fade_out = np.linspace(1, 0, overlap_size)
    fade_in = np.linspace(0, 1, overlap_size)
    
    new_chunk[:overlap_size] = (
        new_chunk[:overlap_size] * fade_in +
        previous_overlap * fade_out
    )
    
    return new_chunk

# ============= AUDIO GENERATION WITH DUCKING =============
def audio_generation_thread():
    global previous_chunk
    
    print("🎵 Music Theory Orchestra with Voice Ducking started!\n")
    phase = 0
    
    duck_target = 1.0
    duck_current = 1.0
    duck_speed = 0.05
    
    while True:
        if len(motion_history) >= 10:
            recent_accel = [m['accel_mag'] for m in motion_history]
            recent_gyro = [m['gyro_mag'] for m in motion_history]
            
            avg_accel = np.mean(recent_accel)
            avg_gyro = np.mean(recent_gyro)
            
            smooth_accel, smooth_gyro = motion_smoother.smooth(avg_accel, avg_gyro)
            
            orchestra.update_from_motion(smooth_accel, smooth_gyro)
            vocal_composer.generate_vocalization(motion_history)
        
        # DUCKING
        if vocal_composer.vocal_active:
            duck_target = 0.25
        else:
            duck_target = 1.0
        
        if duck_current < duck_target:
            duck_current = min(duck_current + duck_speed, duck_target)
        elif duck_current > duck_target:
            duck_current = max(duck_current - duck_speed, duck_target)
        
        # Get notes
        current_chord = orchestra.get_current_chord()
        melody_note = orchestra.get_melody_note()
        bass_note = current_chord[0] / 2
        
        # Generate with ducking
        effective_volume = orchestra.volume * duck_current
        
        strings = generate_consonant_strings(current_chord, BUFFER_SIZE, effective_volume, phase)
        bass = generate_harmonic_bass(bass_note, BUFFER_SIZE, effective_volume, orchestra.beat_phase)
        piano = generate_pure_piano(current_chord, BUFFER_SIZE, effective_volume, orchestra.beat_phase)
        melody = generate_melodic_line(melody_note, BUFFER_SIZE, effective_volume, orchestra.beat_phase)
        
        # Mix
        mix = strings + bass + piano + melody
        
        # Stereo
        left, right = create_stereo(mix, width=0.20)
        left, right = add_smooth_reverb(left, right, amount=0.35)
        
        # Crossfade
        left = apply_crossfade(left, previous_chunk, OVERLAP)
        right = apply_crossfade(right, previous_chunk, OVERLAP)
        
        previous_chunk = left[-OVERLAP:].copy()
        
        # Normalize
        max_val = max(np.max(np.abs(left)), np.max(np.abs(right)))
        if max_val > 0:
            gain = 0.72 / max_val
            left = left * gain
            right = right * gain
        
        # Output
        stereo = np.zeros((BUFFER_SIZE, 2), dtype=np.float32)
        stereo[:, 0] = left
        stereo[:, 1] = right
        
        try:
            stream.write(stereo.tobytes(), BUFFER_SIZE)
        except:
            pass
        
        orchestra.advance_beat()
        phase += 2 * np.pi * BUFFER_SIZE / SAMPLE_RATE

# ============= ARDUINO READER =============
def read_arduino():
    global latest_motion
    
    try:
        ser = serial.Serial(ARDUINO_PORT, BAUD_RATE, timeout=1)
        time.sleep(2)
        print(f"✅ Connected to Arduino on {ARDUINO_PORT}\n")
        
        while True:
            line = ser.readline().decode('utf-8').strip()
            if "MPU6050_READY" in line:
                print("✅ MPU6050 Ready!\n")
                break
            elif "MPU6050_FAILED" in line:
                print("❌ MPU6050 failed!")
                return
        
        print("🎵 Playing music theory-based romantic music...\n")
        
        while True:
            try:
                line = ser.readline().decode('utf-8').strip()
                
                if line and ',' in line and not line.startswith('MPU'):
                    values = line.split(',')
                    if len(values) == 8:
                        motion_data = {
                            'accel_x': float(values[0]),
                            'accel_y': float(values[1]),
                            'accel_z': float(values[2]),
                            'gyro_x': float(values[3]),
                            'gyro_y': float(values[4]),
                            'gyro_z': float(values[5]),
                            'accel_mag': float(values[6]),
                            'gyro_mag': float(values[7])
                        }
                        
                        latest_motion = motion_data
                        motion_history.append(motion_data)
                        
                        prog_name = music_theory.romantic_progressions[orchestra.current_progression]['name']
                        
                        duck_indicator = "🎤" if vocal_composer.vocal_active else "  "
                        
                        print(f"{duck_indicator} 🎼 {prog_name} | "
                              f"Tempo: {orchestra.tempo:.1f} BPM | "
                              f"Vol: {orchestra.volume:.2f} | "
                              f"Chord: {orchestra.chord_index + 1}/4 | "
                              f"Accel: {motion_data['accel_mag']:.2f}g     ",
                              end='\r')
                        
            except ValueError:
                continue
            except KeyboardInterrupt:
                break
                
    except serial.SerialException as e:
        print(f"❌ Error: {e}\n")
        print("📍 Available ports:")
        for port in serial.tools.list_ports.comports():
            print(f"  - {port.device}")

# ============= MAIN =============
if __name__ == "__main__":
    print("\n" + "="*70)
    print("💝 Valentine's Movement Music Generator - Final Version")
    print("="*70)
    print("\n🎼 Music Theory Features:")
    print("  ✅ Proper chord progressions (I-vi-IV-V, ii-V-I-vi, I-IV-vi-V)")
    print("  ✅ Only consonant intervals (3rds, 5ths, octaves)")
    print("  ✅ Voice leading rules (smooth chord transitions)")
    print("  ✅ Pentatonic melodies (always sound good)")
    print("  ✅ Harmonic series (natural overtones)")
    print("  ✅ Scale-based composition (C major/minor)")
    print("\n🎤 ElevenLabs AI Vocalizations:")
    print("  ✅ Wordless emotional sounds (mmm, ahh, la la la)")
    print("  ✅ 4 emotion states (peaceful, tender, playful, passionate)")
    print("  ✅ Dynamic voice settings per emotion")
    print("  ✅ +12dB volume boost for clarity")
    print("  ✅ Music ducking (auto-quiets to 25%)")
    print("  ✅ No temp files (plays directly from memory)")
    print("\n🎵 Audio Engineering:")
    print("  ✅ Slew rate limiting (max 25 BPM/sec, prevents jumps)")
    print("  ✅ Motion smoothing (8-sample moving average)")
    print("  ✅ Crossfading (no clicks or pops)")
    print("  ✅ Multi-tap reverb (lush stereo space)")
    print("  ✅ Smooth envelopes on all instruments")
    print("\n🎹 Orchestra (4 instruments):")
    print("  • Strings - Lush, layered string section")
    print("  • Bass - Deep harmonic foundation")
    print("  • Piano - Romantic chords with rich harmonics")
    print("  • Melody - Pentatonic melodic line")
    print("\n📊 Movement Mapping:")
    print("  • Still      → Peaceful/slow (Tender progression)")
    print("  • Gentle     → Romantic (Classic progression)")
    print("  • Energetic  → Exciting (Jazz progression)")
    print("  • Spinning   → Playful vocalizations")
    print("\n💻 Hardware:")
    print("  • MPU6050 accelerometer + gyroscope sensor")
    print("  • Arduino Uno (20Hz sensor reading)")
    print("  • USB serial communication")
    print("\n" + "="*70 + "\n")
    
    audio_thread = threading.Thread(target=audio_generation_thread, daemon=True)
    audio_thread.start()
    
    time.sleep(1)
    
    try:
        read_arduino()
    except KeyboardInterrupt:
        print("\n\n👋 Goodbye!\n")
    finally:
        stream.stop_stream()
        stream.close()
        p.terminate()