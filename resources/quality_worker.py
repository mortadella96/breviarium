"""Isolated, offline inference worker. Only protocol JSON reaches stdout.

One model family per process: exiting releases Metal/CPU allocations completely.
No transcripts, prompts, personal note contents or model replies are logged.
"""

import argparse
import contextlib
import json
import logging
import os
import sys
import threading
import time
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--aux")
    args = parser.parse_args()
    wire = sys.stdout
    diagnostics = sys.stderr
    null = open(os.devnull, "w")
    sys.stdout = null
    sys.stderr = null
    logging.disable(logging.CRITICAL)

    # Offline is enforced for every library, including source-separation dependencies.
    # Unix-domain IPC remains available to the local runtime.
    def offline(event, values):
        if event == "socket.connect" and isinstance(values[1], tuple):
            raise PermissionError("breviarium inference is offline")
        if event == "socket.getaddrinfo":
            raise PermissionError("breviarium inference is offline")

    sys.addaudithook(offline)
    parent = os.getppid()

    def watch_parent():
        while True:
            time.sleep(2)
            if os.getppid() != parent:
                os._exit(0)

    threading.Thread(target=watch_parent, daemon=True).start()

    def send(value):
        wire.write(json.dumps(value, ensure_ascii=False) + "\n")
        wire.flush()

    def debug():
        if os.environ.get("BREVIARIUM_DEBUG") == "1":
            import traceback

            traceback.print_exc(file=diagnostics)

    try:
        if args.mode in ("asr", "align"):
            from mlx_audio.stt.utils import load_model

            model = load_model(args.model)
        elif args.mode in ("vision", "ocr"):
            from mlx_vlm import load

            model, processor = load(args.model, trust_remote_code=False)
            if args.mode == "vision" and hasattr(processor, "image_processor"):
                # The original saved frame stays full size; the document specialist reads
                # its text separately. Bound the large VLM's image activation memory.
                reader = processor.image_processor
                reader.max_pixels = 1048576
                if isinstance(getattr(reader, "size", None), dict):
                    reader.size["longest_edge"] = 1048576
        elif args.mode == "embedding":
            from mlx_embeddings.utils import load

            model, tokenizer = load(args.model)
        elif args.mode == "rerank":
            from mlx_lm import load

            model, tokenizer = load(args.model)
        elif args.mode == "separate":
            from audio_separator.separator import Separator
            import tempfile

            model_path = Path(args.model)
            separator = Separator(
                model_file_dir=str(model_path.parent),
                output_dir=tempfile.gettempdir(),
                output_format="WAV",
                output_single_stem="Vocals",
                log_level=logging.ERROR,
                use_native_fp16=True,
                use_soundfile=True,
                mdxc_params={
                    "segment_size": 801,
                    "override_model_segment_size": False,
                    "batch_size": 1,
                    "overlap": 8,
                },
            )
            separator.load_model(model_filename=model_path.name)
        else:
            raise ValueError("Unknown worker")
        send({"ready": True})
    except Exception as error:
        debug()
        send({"error": "load", "type": type(error).__name__})
        return

    for line in sys.stdin:
        try:
            request = json.loads(line)
            if args.mode == "asr":
                result = model.generate(
                    request["audio"],
                    max_tokens=1024,
                    language=request.get("language"),
                    verbose=False,
                    prefill_step_size=512,
                )
                if getattr(result, "generation_tokens", 0) >= 1024:
                    raise ValueError("Incomplete transcription")
                answer = {
                    "text": result.text.strip(),
                    "language": getattr(result, "language", None),
                }
            elif args.mode == "align":
                result = model.generate(
                    request["audio"],
                    text=request["text"],
                    language=request.get("language") or "Italian",
                )
                values = getattr(result, "items", result)
                answer = {
                    "words": [
                        {"text": v.text, "start": float(v.start_time), "end": float(v.end_time)}
                        for v in values
                    ]
                }
            elif args.mode in ("vision", "ocr"):
                import mlx.core as mx
                from mlx_vlm import generate
                from mlx_vlm.prompt_utils import apply_chat_template

                images = request.get("images") or []
                if args.mode == "vision" and hasattr(processor, "image_processor"):
                    reader = processor.image_processor
                    pixels = max(196608, 1048576 // max(1, len(images)))
                    reader.max_pixels = pixels
                    if isinstance(getattr(reader, "size", None), dict):
                        reader.size["longest_edge"] = pixels
                messages = []
                if request.get("system"):
                    messages.append({"role": "system", "content": request["system"]})
                messages.append({"role": "user", "content": request["prompt"]})
                prompt = apply_chat_template(
                    processor, model.config, messages, num_images=len(images), enable_thinking=False
                )
                output = generate(
                    model,
                    processor,
                    prompt=prompt,
                    image=images or None,
                    max_tokens=request.get("max_tokens", 2600),
                    temperature=0,
                    verbose=False,
                    prefill_step_size=256,
                )
                answer = {
                    "text": output.text,
                    "truncated": output.finish_reason == "length",
                    "peak_memory_gb": output.peak_memory,
                    "generation_tokens": int(getattr(output, "generation_tokens", 0) or 0),
                    "generation_tps": float(getattr(output, "generation_tps", 0) or 0),
                }
                if request.get("schema"):
                    from jsonschema import validate, ValidationError

                    text = output.text.strip()
                    if "</think>" in text:
                        text = text.split("</think>", 1)[1].strip()
                    if text.startswith("```"):
                        text = text.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
                    try:
                        value = json.loads(text)
                        validate(value, request["schema"])
                        if answer["truncated"]:
                            raise ValueError("Incomplete generation")
                        answer["validated"] = value
                    except (ValueError, ValidationError):
                        answer["invalid_schema"] = True
                mx.clear_cache()
            elif args.mode == "embedding":
                import mlx.core as mx

                vectors = []
                for text in request["texts"]:
                    tokens = tokenizer.encode(text, add_special_tokens=True)
                    if len(tokens) > 2048:
                        raise ValueError("Embedding input too long")
                    hidden = model.model(mx.array([tokens]))
                    vector = hidden[0, -1, :].astype(mx.float32)
                    vector = vector / mx.maximum(mx.linalg.norm(vector), 1e-9)
                    mx.eval(vector)
                    vectors.append(vector.tolist())
                    del hidden, vector
                    mx.clear_cache()
                answer = {"vectors": vectors}
            elif args.mode == "rerank":
                import mlx.core as mx

                yes = tokenizer.encode("yes", add_special_tokens=False)[0]
                no = tokenizer.encode("no", add_special_tokens=False)[0]
                scores = []
                for document in request["documents"]:
                    prompt = '<|im_start|>system\nJudge whether the Document is relevant to the Query based on the Instruction provided. Note that the answer can only be "yes" or "no".<|im_end|>\n<|im_start|>user\n'
                    prompt += (
                        "<Instruct>: Find notes about the same concrete subject. Mere generic word overlap is insufficient.\n<Query>: "
                        + request["query"]
                        + "\n<Document>: "
                        + document
                    )
                    prompt += "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"
                    tokens = tokenizer.encode(prompt, add_special_tokens=False)
                    if len(tokens) > 4096:
                        raise ValueError("Ranking input too long")
                    hidden = model.model(mx.array([tokens]))[:, -1:, :]
                    logits = (
                        model.model.embed_tokens.as_linear(hidden)
                        if model.args.tie_word_embeddings
                        else model.lm_head(hidden)
                    )[0, -1, :]
                    prob = mx.softmax(mx.stack([logits[no], logits[yes]]).astype(mx.float32))
                    mx.eval(prob)
                    scores.append(float(prob[1]))
                    del hidden, logits, prob
                    mx.clear_cache()
                answer = {"scores": scores}
            else:
                separator.output_dir = request["directory"]
                separator.model_instance.output_dir = request["directory"]
                files = separator.separate(request["audio"])
                paths = [
                    str(Path(request["directory"]) / p) if not Path(p).is_absolute() else p
                    for p in files
                ]
                answer = {"files": paths}
            send({"result": answer})
        except Exception as error:
            debug()
            send({"error": "inference", "type": type(error).__name__})


if __name__ == "__main__":
    main()
