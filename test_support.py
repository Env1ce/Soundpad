"""Synthetic, temporary fixtures for tests. No personal sound library is needed."""
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import soundfile as sf
from audio_engine import Device


def sample(owner):
    directory = TemporaryDirectory()
    owner.addClassCleanup(directory.cleanup)
    file = Path(directory.name)/'sample.wav'
    noise = np.random.default_rng(341).uniform(-.02,.02,8*44100).astype('float32')
    sf.write(file,noise,44100)
    return file


def devices():
    return ([Device(1,'Monitor',48000,2),
             Device(2,'CABLE Input (VB-Audio Virtual Cable)',48000,2)],
            [Device(3,'Test Mic',48000,2)])
