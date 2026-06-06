import argparse
import math
import queue
import sys
import time
import uuid
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import resample_poly

try:
    import tritonclient.grpc as grpcclient_sync
    from tritonclient.utils import InferenceServerException, np_to_triton_dtype
except Exception as exc:
    grpcclient_sync = None
    InferenceServerException = Exception
    np_to_triton_dtype = None
    _TRITON_IMPORT_ERROR = exc
else:
    _TRITON_IMPORT_ERROR = None


class StreamCollector:
    def __init__(self):
        self.completed_requests = queue.Queue()


def stream_callback(user_data_map, result, error):
    request_id = None
    if error is None:
        request_id = result.get_response().id

    if not request_id:
        return

    user_data = user_data_map.get(request_id)
    if user_data is None:
        return

    user_data.completed_requests.put(error if error else result)


def resolve_reference_audio_path(configured_path: str) -> Path:
    path = Path((configured_path or "").strip())
    if path.is_file():
        return path

    package_dir = Path(__file__).resolve().parent
    repo_dir = package_dir.parent
    default_name = "zy_aigei_com.mp3"
    candidate_names = [path] if configured_path else []
    if not candidate_names:
        candidate_names = [Path("utils") / default_name, Path(default_name)]

    candidates = []
    for name in candidate_names:
        candidates.extend(
            [
                name,
                package_dir / name,
                repo_dir / name,
                package_dir / "utils" / name.name,
                repo_dir / "robot_tts_node" / "utils" / name.name,
            ]
        )

    for candidate in candidates:
        if candidate.is_file():
            return candidate

    raise FileNotFoundError(f"reference audio not found: {configured_path or default_name}")


def load_audio(wav_path: Path, target_sample_rate: int = 16000) -> np.ndarray:
    try:
        waveform, sample_rate = sf.read(str(wav_path))
    except Exception as sf_err:
        try:
            import torchaudio

            audio_tensor, sample_rate = torchaudio.load(str(wav_path))
            waveform = audio_tensor.numpy().T
        except Exception as ta_err:
            raise RuntimeError(
                f"failed to load audio '{wav_path}' with both soundfile and torchaudio; "
                f"soundfile error: {sf_err}; torchaudio error: {ta_err}"
            ) from ta_err

    waveform = np.asarray(waveform)
    if waveform.ndim == 2:
        if waveform.shape[0] < waveform.shape[1]:
            waveform = waveform.T
        waveform = waveform.mean(axis=1)
    elif waveform.ndim != 1:
        waveform = waveform.reshape(-1)

    if sample_rate != target_sample_rate:
        gcd_value = math.gcd(sample_rate, target_sample_rate)
        up = target_sample_rate // gcd_value
        down = sample_rate // gcd_value
        waveform = resample_poly(waveform.astype(np.float32), up, down)

    return waveform.astype(np.float32)


def waveform_to_target(waveform: np.ndarray, src_sr: int, target_sr: int) -> np.ndarray:
    audio = np.asarray(waveform, dtype=np.float32).reshape(-1)
    if src_sr != target_sr and audio.size:
        gcd_value = math.gcd(src_sr, target_sr)
        up = target_sr // gcd_value
        down = src_sr // gcd_value
        audio = resample_poly(audio, up, down).astype(np.float32)
    return np.clip(audio, -1.0, 1.0)


def build_grpc_inputs(reference_waveform, reference_text: str, target_text: str, use_spk2info_cache: bool):
    lengths = np.array([[len(reference_waveform)]], dtype=np.int32)
    samples = reference_waveform.reshape(1, -1).astype(np.float32)

    inputs = [
        grpcclient_sync.InferInput("reference_wav", samples.shape, np_to_triton_dtype(samples.dtype)),
        grpcclient_sync.InferInput("reference_wav_len", lengths.shape, np_to_triton_dtype(lengths.dtype)),
        grpcclient_sync.InferInput("reference_text", [1, 1], "BYTES"),
        grpcclient_sync.InferInput("target_text", [1, 1], "BYTES"),
    ]
    inputs[0].set_data_from_numpy(samples)
    inputs[1].set_data_from_numpy(lengths)
    inputs[2].set_data_from_numpy(np.array([reference_text], dtype=object).reshape((1, 1)))
    inputs[3].set_data_from_numpy(np.array([target_text], dtype=object).reshape((1, 1)))

    if use_spk2info_cache:
        inputs = inputs[-1:]

    outputs = [grpcclient_sync.InferRequestedOutput("waveform")]
    return inputs, outputs


def run_tts(args) -> Path:
    if grpcclient_sync is None:
        raise RuntimeError(f"tritonclient.grpc import failed: {_TRITON_IMPORT_ERROR}")

    reference_audio = resolve_reference_audio_path(args.reference_audio)
    reference_waveform = load_audio(reference_audio, target_sample_rate=16000)

    client = grpcclient_sync.InferenceServerClient(url=f"{args.server_addr}:{args.server_port}", verbose=False)
    user_data_map = {}
    client.start_stream(callback=lambda result, error: stream_callback(user_data_map, result, error))

    request_id = str(uuid.uuid4())
    user_data = StreamCollector()
    user_data_map[request_id] = user_data

    inputs, outputs = build_grpc_inputs(
        reference_waveform=reference_waveform,
        reference_text=args.reference_text,
        target_text=args.text,
        use_spk2info_cache=args.use_spk2info_cache,
    )

    start_time = time.perf_counter()
    first_packet_delay_ms = None
    chunks = []

    try:
        client.async_stream_infer(
            args.model_name,
            inputs,
            request_id=request_id,
            outputs=outputs,
            enable_empty_final_response=True,
        )

        while True:
            elapsed = time.perf_counter() - start_time
            if elapsed > args.grpc_timeout_s:
                raise TimeoutError(f"gRPC stream timeout after {args.grpc_timeout_s:.1f}s")

            try:
                result = user_data.completed_requests.get(timeout=0.2)
            except queue.Empty:
                continue

            if isinstance(result, InferenceServerException):
                raise RuntimeError(f"InferenceServerException: {result}")

            response = result.get_response()
            final_param = response.parameters.get("triton_final_response")
            final = bool(final_param.bool_param) if final_param else False
            if final:
                break

            audio_chunk_np = result.as_numpy("waveform")
            if audio_chunk_np is None:
                continue

            audio_chunk = audio_chunk_np.reshape(-1)
            if audio_chunk.size == 0:
                continue

            if first_packet_delay_ms is None:
                first_packet_delay_ms = (time.perf_counter() - start_time) * 1000.0

            chunks.append(
                waveform_to_target(
                    audio_chunk,
                    src_sr=args.grpc_output_sr,
                    target_sr=args.target_sr,
                )
            )
    finally:
        user_data_map.pop(request_id, None)
        try:
            client.stop_stream()
        finally:
            client.close()

    if not chunks:
        raise RuntimeError("TTS stream completed but returned no audio")

    merged_audio = np.concatenate(chunks)
    output_path = Path(args.output).expanduser().resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(output_path), merged_audio, args.target_sr, subtype="PCM_16")

    total_ms = (time.perf_counter() - start_time) * 1000.0
    audio_sec = len(merged_audio) / float(args.target_sr)
    rtf = (total_ms / 1000.0) / audio_sec if audio_sec > 1e-6 else 0.0

    print(f"Connected to Triton gRPC: {args.server_addr}:{args.server_port}")
    print(f"Model: {args.model_name}")
    print(f"Reference audio: {reference_audio}")
    print(f"Output: {output_path}")
    print(f"First packet delay: {first_packet_delay_ms:.2f} ms" if first_packet_delay_ms is not None else "First packet delay: N/A")
    print(f"Audio duration: {audio_sec:.3f} s")
    print(f"End-to-end latency: {total_ms:.2f} ms")
    print(f"RTF: {rtf:.3f}")

    return output_path


def build_arg_parser():
    parser = argparse.ArgumentParser(description="Standalone Triton gRPC TTS smoke test")
    parser.add_argument("--server-addr", default="118.196.49.251")
    parser.add_argument("--server-port", type=int, default=18001)
    parser.add_argument("--model-name", default="cosyvoice3")
    parser.add_argument("--reference-audio", default="")
    parser.add_argument(
        "--reference-text",
        default=(
            "主播是真人驱动的数字人，对数字人感兴趣的朋友可以点击右下方的小风车预约咨询。"
            "我们数字人是可以根据你的形状来克隆生成一个一模一样的你的数字分身的。"
        ),
    )
    parser.add_argument("--text", required=True, help="text to synthesize")
    parser.add_argument("--grpc-output-sr", type=int, default=24000)
    parser.add_argument("--target-sr", type=int, default=16000)
    parser.add_argument("--grpc-timeout-s", type=float, default=120.0)
    parser.add_argument("--use-spk2info-cache", action="store_true")
    parser.add_argument("--output", default="tts_grpc_test_output.wav")
    return parser


def main():
    parser = build_arg_parser()
    args = parser.parse_args()
    try:
        run_tts(args)
    except Exception as exc:
        print(f"TTS gRPC smoke test failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
