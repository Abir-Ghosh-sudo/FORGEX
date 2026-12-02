# FORGEX Model Setup

FORGEX 1.0 is local-first. No mandatory paid API or hosted inference service.

## Supported Providers

### Ollama (Recommended)

Ollama provides easy local model management. FORGEX defaults to the small
`qwen2.5-coder:1.5b` model to reduce laptop resource usage, but the model must
be downloaded once before the first task.

```bash
# Install Ollama: https://ollama.com
ollama pull qwen2.5-coder:1.5b
forgex model use ollama qwen2.5-coder:1.5b
forgex model status
```

If you already have another Ollama model installed, list it and select it instead:

```bash
forgex model list
forgex model use ollama <installed-model-name>
```

FORGEX does not silently download models on startup. If a configured model is
missing, the CLI reports the exact pull command and available-model commands.

### Specialist models (multi-model workflow)

The Planner, Coder, Reviewer, and Tester can use separate Ollama model tags. The
current defaults are `qwen2.5:3b` for planning, `qwen2.5-coder:1.5b` for coding
and testing, and `qwen2.5-coder:3b` for review. Install the optional specialist
models once; otherwise FORGEX falls back to the configured default model when a
specialist tag is missing:

```bash
forgex model pull qwen2.5:3b
forgex model pull qwen2.5-coder:3b
forgex model pull qwen2.5-coder:1.5b
forgex model status
```

`forgex model use ollama <tag>` now saves the selected default in the FORGEX
configuration file. The default Ollama `keep_alive=0` unloads each specialist
model after its response, and `num_batch=64` limits peak memory; this favors
stability on smaller machines over warm-model latency. Override these in `.env`
with `FORGEX_MODEL__OLLAMA_KEEP_ALIVE=2m` and
`FORGEX_MODEL__OLLAMA_NUM_BATCH=128` if your hardware has enough RAM/VRAM.
The model commands honor `FORGEX_MODEL__OLLAMA_BASE_URL`, so they can list/pull
from a configured Ollama endpoint as well as a local daemon.


### llama.cpp (GGUF)

For quantized GGUF models on CPU/GPU.

```bash
pip install llama-cpp-python
forgex model use llama_cpp ./models/llama-model.gguf
```

### Transformers

For Hugging Face models running locally.

```bash
pip install "forgex-ai[transformers]"
forgex model download Qwen/Qwen2.5-Coder-7B-Instruct
forgex model use transformers ./models/Qwen2.5-Coder-7B-Instruct
```

### Hugging Face Hub Downloads

```bash
# Download model weights only (no hosted inference)
forgex model download Qwen/Qwen2.5-Coder-7B-Instruct
```

## Hardware-Aware Selection

FORGEX auto-detects hardware and recommends settings:

- <= 8GB RAM: 4K context, Q4_K_M quantization
- <= 16GB RAM: 8K context, Q4_K_M quantization, sequential agents
- <= 32GB RAM: 16K context, Q5_K_M quantization
- > 32GB RAM: 32K context, Q6_K_M quantization

## Offline Operation

Set `FORGEX_MODEL__LOCAL_FILES_ONLY=true` and use locally cached models.
