"""Audio device inspection helpers shared by robot conversation packages."""

import pyaudio
import sounddevice as sd


def list_audio_devices():
    """Print audio devices discovered through PyAudio."""
    audio = pyaudio.PyAudio()
    try:
        print("音频设备信息:")
        print("=" * 50)
        for index in range(audio.get_device_count()):
            info = audio.get_device_info_by_index(index)
            print(f"设备索引: {index}")
            print(f"  设备名称: {info['name']}")
            print(f"  最大输入通道: {info['maxInputChannels']}")
            print(f"  最大输出通道: {info['maxOutputChannels']}")
            print(f"  默认采样率: {info['defaultSampleRate']} Hz")
            print(f"  默认低输入延迟: {info['defaultLowInputLatency']}")
            print(f"  默认高输入延迟: {info['defaultHighInputLatency']}")
            print("-" * 30)
    finally:
        audio.terminate()


def list_audio_devices_sounddevice():
    """Print audio devices discovered through sounddevice."""
    print("音频设备列表:")
    print(sd.query_devices())

    print("\n默认输入设备:")
    print(sd.query_devices(kind="input"))

    print("\n默认输出设备:")
    print(sd.query_devices(kind="output"))

    print("\n常用采样率支持情况:")
    sample_rates = [8000, 11025, 16000, 22050, 32000, 44100, 48000, 88200, 96000, 192000]
    devices = sd.query_devices()

    for index, device in enumerate(devices):
        print(f"\n设备 {index}: {device['name']}")
        for rate in sample_rates:
            try:
                sd.check_input_settings(device=index, samplerate=rate)
                print(f"  {rate} Hz: 支持")
            except Exception:
                print(f"  {rate} Hz: 不支持")


def main():
    list_audio_devices()
    list_audio_devices_sounddevice()


if __name__ == "__main__":
    main()
