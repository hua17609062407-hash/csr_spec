"""Generate unmasked Qwen text using one greedy completion per JSON request."""

from hashlib import sha256
import json
from pathlib import Path
import sys
from time import perf_counter_ns

def main():
    import torch
    import transformers
    from transformers import AutoModelForCausalLM, AutoTokenizer, GenerationConfig

    directory = Path(sys.argv[1])
    tokenizer = AutoTokenizer.from_pretrained(directory, local_files_only=True, trust_remote_code=False)
    model = AutoModelForCausalLM.from_pretrained(
        directory, local_files_only=True, trust_remote_code=False,
        torch_dtype=torch.float16, device_map={"": "cuda:0"},
    ).eval()
    generation = GenerationConfig(
        do_sample=False, max_new_tokens=int(sys.argv[2]),
        eos_token_id=model.generation_config.eos_token_id,
        pad_token_id=tokenizer.pad_token_id,
    )
    stops = generation.eos_token_id
    stop_ids = set(stops if isinstance(stops, list) else [stops])
    print(json.dumps({"ready": True, "gpu": torch.cuda.get_device_name(0), "torch": torch.__version__,
                      "transformers": transformers.__version__, "decoder": "greedy_builtin_do_sample_false"}), flush=True)
    for line in sys.stdin.buffer:
        payload = line.rstrip(b"\n")
        messages = json.loads(payload)
        template = tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
        encoded = tokenizer(template, add_special_tokens=False, return_tensors="pt").to("cuda:0")
        prompt_tokens = encoded.input_ids.shape[-1]
        torch.cuda.synchronize()
        started = perf_counter_ns()
        with torch.inference_mode():
            output = model.generate(**encoded, generation_config=generation)
        torch.cuda.synchronize()
        generation_ns = perf_counter_ns() - started
        completion = output[0, prompt_tokens:].tolist()
        stopped = bool(completion and completion[-1] in stop_ids)
        text = tokenizer.decode(completion, skip_special_tokens=True, clean_up_tokenization_spaces=False)
        print(json.dumps({
            "messages_sha256": sha256(payload).hexdigest(), "visible_text": text,
            "model_version": "Qwen2.5-7B-Instruct", "attempts": 1,
            "finish_reason": "stop" if stopped else "length", "generation_ns": generation_ns,
            "failure": None if stopped else "non_stop_completion",
            "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": len(completion),
                      "total_tokens": prompt_tokens + len(completion)},
        }, sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
