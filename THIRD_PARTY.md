# Сторонние компоненты

Версии пакетов зафиксированы в [requirements.txt](requirements.txt). Тексты лицензий и уведомления поставляются в папке `notices` архива для Windows.

- [Python](https://www.python.org/downloads/source/) и стандартная библиотека распространяются по условиям PSF.
- [Qt](https://download.qt.io/archive/qt/6.12/) и [Qt for Python / Shiboken](https://code.qt.io/cgit/pyside/pyside-setup.git/) используются как динамические библиотеки по LGPLv3. Заменяемые файлы находятся в папке `app`. См. также [исходный код Qt](https://code.qt.io/cgit/qt/qtbase.git/).
- [NumPy](https://github.com/numpy/numpy), [CFFI](https://github.com/python-cffi/cffi) и [typing-extensions](https://github.com/python/typing_extensions) поставляются с уведомлениями своих авторов.
- [python-sounddevice](https://github.com/spatialaudio/python-sounddevice) использует [PortAudio](https://github.com/PortAudio/portaudio). [SoundFile](https://github.com/bastibe/python-soundfile) использует [libsndfile](https://github.com/libsndfile/libsndfile/releases/tag/1.2.2). Дополнительные зависимости перечислены в `notices/soundfile/licensing/license_notes.md`.
- Для импорта видео вызывается отдельный процесс [FFmpeg](https://ffmpeg.org/). Неизменённый исполняемый файл из Windows-пакета [imageio-ffmpeg](https://github.com/imageio/imageio-ffmpeg/releases) находится в `app/tools/ffmpeg.exe`. Используется сборка [Gyan Essentials](https://www.gyan.dev/ffmpeg/builds/) версии 9.0.2, GPLv3 или новее. [Исходный код FFmpeg](https://ffmpeg.org/releases/ffmpeg-9.0.2.tar.xz) и [сценарии сборки](https://github.com/GyanD/codexffmpeg). Параметры сборки выводит `app\tools\ffmpeg.exe -buildconf`.
- Приложение собрано [PyInstaller](https://github.com/pyinstaller/pyinstaller), условия использования загрузчика приведены в уведомлениях PyInstaller.
- VB-CABLE и Discord не входят в комплект.
