"""Pin local OpenCV Zoo assets. Only the explicit setup command uses the network."""
import hashlib
from importlib.util import find_spec
from pathlib import Path

MODEL_DIR = Path(__file__).resolve().parents[2] / "artifacts" / "grinch"
REVISION = "48b10fa505aeb51fbd127fc60a5c660040e823b7"
MODELS = {
    "palm_detection_mediapipe": "78ff51c38496b7fc8b8ebdb6cc8c1abb02fa6c38427c6848254cdaba57fcce7c",
    "handpose_estimation_mediapipe": "db0898ae717b76b075d9bf563af315b29562e11f8df5027a1ef07b02bef6d81c",
}


def models():
    """Keep the same filenames in setup, integrity checks and inference."""
    for name, digest in MODELS.items():
        yield name, MODEL_DIR / (name + "_2023feb.onnx"), digest


def installed():
    """A status poll should never import the optional native libraries."""
    return (find_spec("cv2") is not None and find_spec("numpy") is not None
            and all(path.is_file() for _, path, _ in models()))


def load():
    """Reject unexpected weights before passing them to a native parser."""
    from .hands import Detector
    for _, path, digest in models():
        if path.stat().st_size > 5_000_000 or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError("Unexpected hand model. Run Grinch setup again.")
    return Detector(MODEL_DIR)


if __name__ == "__main__":
    # Deliberate installation only. No credentials or camera data are involved.
    import httpx
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    for name, path, digest in models():
        if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == digest:
            continue
        url = f"https://media.githubusercontent.com/media/opencv/opencv_zoo/{REVISION}/models/{name}/{path.name}"
        content = httpx.get(url, timeout=45).raise_for_status().content
        if hashlib.sha256(content).hexdigest() != digest:
            raise SystemExit(f"Unexpected download for {name}. No model was installed for this step.")
        path.write_bytes(content)
    load().close()
    print("Both local Grinch models loaded successfully.")
