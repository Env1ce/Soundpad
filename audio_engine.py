"""Soundpad playback and optional independent monitor / mixer buses."""
from collections import deque
from dataclasses import dataclass
from pathlib import Path
import numpy as np
import sounddevice as sd
import soundfile as sf

FORMATS = {'.mp3', '.wav', '.ogg', '.flac', '.aiff', '.aif'}
CACHE_SECONDS = 30


@dataclass(frozen=True)
class Device:
    id: int
    name: str
    rate: int
    channels: int


def endpoints():
    devices = sd.query_devices()
    api = next(a for a in sd.query_hostapis() if 'WASAPI' in a['name'])
    def by_direction(kind):
        result = []
        for i in api['devices']:
            d = devices[i]
            channels = d[f'max_{kind}_channels']
            if channels:
                result.append(Device(i, d['name'], int(d['default_samplerate']), min(2, channels)))
        return sorted(result, key=lambda d: d.id != api[f'default_{kind}_device'])
    return by_direction('output'), by_direction('input')


def inspect(path):
    if Path(path).suffix.lower() not in FORMATS:
        raise ValueError('Выбери MP3, WAV, FLAC, AIFF или OGG.')
    info = sf.info(path)
    if not 0 < info.duration or not 1 <= info.channels <= 2:
        raise ValueError('Нужен непустой моно- или стереофайл.')
    return info.duration


def decode(path):
    inspect(path)
    data, rate = sf.read(path, dtype='float32', always_2d=True)
    if not data.size:
        raise ValueError('Запись пустая.')
    np.nan_to_num(data, copy=False)
    return np.clip(data, -1, 1, out=data), rate


def convert(data, rate, target, channels=2):
    if channels != data.shape[1]:
        data = data.mean(axis=1, keepdims=True) if channels == 1 else np.repeat(data, 2, axis=1)
    if target == rate:
        return data
    n = max(1, round(len(data) * target / rate))
    out = np.empty((n, channels), dtype='float32')
    for start in range(0, n, 65536):
        pos = np.arange(start, min(n, start+65536)) * (rate / target)
        left = pos.astype(np.int64).clip(0, len(data)-1)
        right = np.minimum(left+1, len(data)-1)
        f = (pos-left).astype('float32')[:, None]
        out[start:start+len(left)] = data[left]*(1-f) + data[right]*f
    return out


def peaks(data, size=150):
    mono = np.max(np.abs(data), axis=1)
    bounds = np.linspace(0, len(mono)-1, min(size, len(mono)), dtype=int)
    result = np.maximum.reduceat(mono, bounds)
    return (result / max(0.01, result.max())).tolist()


def file_peaks(path, size=150):
    with sf.SoundFile(path) as f:
        if len(f) <= CACHE_SECONDS * f.samplerate:
            return peaks(f.read(dtype='float32',always_2d=True),size)
        result = []
        for pos in np.linspace(0,len(f)-4096,size,dtype=int):
            f.seek(int(pos))
            result.append(float(np.abs(f.read(4096,dtype='float32')).max()))
        scale=max(.01,max(result))
        return [v/scale for v in result]


class StreamClip:
    """Per-output cursor, buffering a tenth of a second at device rate."""
    def __init__(self,path,device):
        self.source=sf.SoundFile(path)
        self.device=device
        self.total=round(len(self.source)*device.rate/self.source.samplerate)
        self.base=-1
        self.data=None

    def __len__(self):
        return self.total

    def __getitem__(self,sl):
        start,stop=sl.start, min(sl.stop,self.total)
        if start>=stop:
            return np.empty((0,self.device.channels),np.float32)
        if self.data is None or start<self.base or stop>self.base+len(self.data):
            f=self.source
            ratio=f.samplerate/self.device.rate
            end=min(self.total,max(stop,start+self.device.rate//10))
            offset=int(start*ratio)
            count=int((end-1)*ratio)+2-offset
            if f.tell()!=offset:
                f.seek(offset)
            raw=f.read(count,dtype='float32',always_2d=True)
            if not len(raw):
                return np.zeros((stop-start,self.device.channels),np.float32)
            raw=convert(raw,f.samplerate,f.samplerate,self.device.channels)
            pos=np.arange(start,end)*ratio-offset
            ix=pos.astype(np.int64).clip(0,len(raw)-1)
            frac=(pos-ix).astype(np.float32)[:,None]
            self.data=raw[ix]*(1-frac)+raw[np.minimum(ix+1,len(raw)-1)]*frac
            self.base=start
        return self.data[start-self.base:stop-self.base]


class Bus:
    def __init__(self, device, volume):
        self.device = device
        self.volume = volume
        self.stream = None
        self.clip = None
        self.frames = deque(maxlen=6)
        self.level = 0
        self.mic_gain = 1.
        self.silenced = False

    def silence(self, muted):
        if muted != self.silenced:
            self.silenced = muted
            # Discard queued speech, including callbacks still filling the previous queue.
            self.frames = deque(maxlen=6)

    def start(self):
        if self.stream is None:
            self.stream = sd.OutputStream(device=self.device.id, samplerate=self.device.rate,
                channels=self.device.channels, dtype='float32', callback=self.render,
                latency='low', blocksize=480)
            self.stream.start()

    def feed(self, audio, count, timing, status):
        queue = self.frames
        if not self.silenced:
            queue.append(audio.mean(axis=1, keepdims=True))

    def render(self, out, count, timing, status):
        out.fill(0)
        current = self.clip
        if current:
            audio, pos = current
            block = audio[pos:pos+count]
            out[:len(block)] = block * self.volume
            if self.clip is current:
                current[1] += len(block)
        try:
            mic = self.frames.popleft()
        except IndexError:
            pass
        else:
            if not self.silenced:
                out[:len(mic)] += mic[:count] * self.mic_gain
        np.clip(out, -1., 1., out=out)
        self.level = float(np.max(np.abs(out)))

    def close(self):
        self.clip = None
        if self.stream:
            self.stream.abort()
            self.stream.close()
            self.stream = None
        self.frames.clear()


class Engine:
    def __init__(self):
        self.buses = []
        self.mic = None

        self.auto_mute = False
        self.manual_mute = False
        self.effect_active = False

    def update_voice(self):
        if len(self.buses) == 2:
            self.buses[1].silence(self.manual_mute or (self.auto_mute and self.effect_active))

    def effect(self, active):
        self.effect_active = active
        self.update_voice()

    def connect(self, monitor, second, mic, gains, auto_mute=False, manual_mute=False):
        self.close()
        self.auto_mute = auto_mute
        self.manual_mute = manual_mute
        self.effect_active = False
        if not monitor:
            raise ValueError('Устройство вывода не найдено.')
        if second and second.id == monitor.id:
            raise ValueError('Выбери разные выходы, чтобы звук не дублировался.')
        self.buses = [Bus(monitor, gains[0])]
        if second:
            self.buses.append(Bus(second, gains[1]))
        self.update_voice()
        if mic:
            if not second:
                raise ValueError('Для голоса нужен второй выход.')
            try:
                bus = self.buses[1]
                bus.start()
                self.mic = sd.InputStream(device=mic.id, samplerate=second.rate, channels=mic.channels,
                    dtype='float32', callback=bus.feed, latency='low', blocksize=480)
                self.mic.start()
            except Exception:
                self.close()
                raise

    def stream_file(self,path,fraction=0):
        if not self.buses:
            raise ValueError('Проверь настройки звука.')
        clips=[]
        for bus in self.buses:
            source=StreamClip(path,bus.device)
            start=int(fraction*len(source))
            source[start:start+480]
            clips.append([source,start])
        for bus in self.buses:
            bus.start()
        self.effect(True)
        for bus,clip in zip(self.buses,clips):
            bus.clip=clip

    def play(self, data, rate, fraction=0):
        if not self.buses:
            raise ValueError('Проверь настройки звука.')
        prepared = {}
        for bus in self.buses:
            key = bus.device.rate, bus.device.channels
            if key not in prepared:
                prepared[key] = convert(data, rate, *key)
        for bus in self.buses:
            bus.start()
        self.effect(True)
        for bus in self.buses:
            clip = prepared[bus.device.rate, bus.device.channels]
            bus.clip = [clip, int(fraction * len(clip))]

    def seek(self, fraction):
        for bus in self.buses:
            if bus.clip:
                bus.clip = [bus.clip[0], int(len(bus.clip[0]) * fraction)]

    def progress(self):
        clips = [b.clip for b in self.buses if b.clip]
        return min((x[1]/len(x[0]) for x in clips), default=1.)

    def stop(self, switching=False):
        if switching:
            self.effect(True)
        for bus in self.buses:
            bus.clip = None
        if not switching:
            self.effect(False)

    def close(self):
        if self.mic:
            self.mic.abort()
            self.mic.close()
            self.mic = None
        for bus in self.buses:
            bus.close()
        self.buses.clear()
