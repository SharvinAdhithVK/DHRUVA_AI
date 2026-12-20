"""
Export and INT8-quantize the already-downloaded BAAI/bge-reranker-v2-m3 model
from local HF cache to data/models/bge-reranker-v2-m3-onnx-int8/model_int8.onnx.
Preserves the original PyTorch model and HF cache untouched.
"""

import os
import sys
import time
from pathlib import Path

os.environ.setdefault("APP_ENV", "dev")
_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT / "backend"))

from app.core.config import settings

import torch
from onnxruntime.quantization import QuantType, quantize_dynamic
from transformers import AutoModelForSequenceClassification, AutoTokenizer


def main() -> None:
    t0 = time.perf_counter()
    out_dir = _ROOT / "data" / "models" / "bge-reranker-v2-m3-onnx-int8"
    out_dir.mkdir(parents=True, exist_ok=True)
    fp32_path = out_dir / "model_fp32.onnx"
    int8_path = out_dir / "model_int8.onnx"

    print(f"Loading PyTorch {settings.RERANK_MODEL} from local cache...")
    tok = AutoTokenizer.from_pretrained(settings.RERANK_MODEL, local_files_only=True)
    model = AutoModelForSequenceClassification.from_pretrained(settings.RERANK_MODEL, local_files_only=True)
    model.eval()

    # Save tokenizer locally alongside INT8 model for zero-network loading
    tok.save_pretrained(str(out_dir))

    dummy = tok(
        [("AU Bank savings account", "AU Small Finance Bank offers savings accounts.")],
        padding=True,
        truncation=True,
        max_length=512,
        return_tensors="pt",
    )

    print("Exporting to ONNX FP32...")
    with torch.inference_mode():
        torch.onnx.export(
            model,
            (dummy["input_ids"], dummy["attention_mask"]),
            str(fp32_path),
            input_names=["input_ids", "attention_mask"],
            output_names=["logits"],
            dynamic_axes={
                "input_ids": {0: "batch", 1: "seq"},
                "attention_mask": {0: "batch", 1: "seq"},
                "logits": {0: "batch"},
            },
            opset_version=17,
            dynamo=False,
        )

    print("Quantizing to ONNX INT8...")
    quantize_dynamic(
        model_input=str(fp32_path),
        model_output=str(int8_path),
        weight_type=QuantType.QInt8,
    )

    # Remove intermediate FP32 ONNX files (keep INT8 only; PyTorch stays in HF cache)
    for f in out_dir.glob("model_fp32.onnx*"):
        f.unlink(missing_ok=True)

    size_mb = round(int8_path.stat().st_size / (1024 * 1024), 1)
    elapsed = round(time.perf_counter() - t0, 2)
    print(f"Done in {elapsed}s -> {int8_path} ({size_mb} MB)")


if __name__ == "__main__":
    main()
