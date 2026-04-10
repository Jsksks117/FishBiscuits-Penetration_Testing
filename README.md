# OpenEnv CTF SRE Agent Benchmark

This is a complete, containerized environment framework designed specifically to benchmark LLM agents against Linux troubleshooting and pentesting tasks. It simulates vulnerabilities locally within a reliable FastAPI / Subprocess architecture, making it heavily robust against typical Docker-in-Docker restrictions on Hugging Face Spaces.

## 🛠️ Step 1: Install Dependencies (Local Dev)

We suggest using `uv` to manage the underlying FastAPI OpenEnv wrapper, which ensures all pip packages resolve perfectly.

```bash
# Enter project directory
cd my_env

# If you don't have uv installed, install it:
pip install uv

# Sync the python environment explicitly
uv sync

# (Optional) generate the lock file for future use
uv lock
```

## 🐳 Step 2: Build the Container

Because the agent needs CTF-specific software (binwalk, Flask, curl) and localized exploits (modified bash scripts, stego-injected binaries), you need to build the custom runner image.

```bash
# Assuming you are still in my_env/
docker build -t ctf-sre-agent .
```

## 🚀 Step 3: Run the Environment

You must run the newly created container so that the FastAPI wrapper and background processes (like the Flask LFI server) initialize in the local memory.

```bash
# Expose the API server on port 8000
docker run -d -p 8000:8000 ctf-sre-agent
```
*Wait a few seconds for Uvicorn and background Flask workers to settle.*

## 🧠 Step 4: Run the Inference Script

The validation runner tests the agent via the inference script. The environment will loop consecutively over the three grading scenarios (Stego, Privilege Escalation, LFI).

To run with **OpenAI / `gpt-4o` defaults**:
```bash
# Run standard OpenAI script
export API_KEY="your_actual_openai_key"
uv run inference.py
```

To run with **Groq / `llama-3.3-70b-versatile` defaults**:
```bash
# Run Groq-targeted script
export GROQ_API_KEY="gsk_whatever_your_key_is"
uv run inference_groq.py
```

### Note on Grading `openenv validate` 
If the Hackathon validator requests you to submit via HuggingFace Spaces or run `openenv validate`, ensure your Docker container is actively deployed and passing its `HEALTHCHECK`. Then simply trigger `openenv validate` via your local CLI inside the root repo directory!
