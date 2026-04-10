import asyncio
import os
import textwrap
from typing import List, Optional

from openai import OpenAI

from models import CtfAction

IMAGE_NAME = os.getenv("IMAGE_NAME")
API_KEY = os.getenv("HF_TOKEN") or os.getenv("API_KEY")

# OpenAI endpoint configuration (default for HF Spaces)
API_BASE_URL = os.getenv("API_BASE_URL", "https://api.openai.com/v1")
MODEL_NAME = os.getenv("MODEL_NAME", "gpt-4o")

BENCHMARK = os.getenv("CTF_BENCHMARK", "openenv_ctf")
MAX_STEPS = 25
TEMPERATURE = 0.15
MAX_TOKENS = 256
SUCCESS_SCORE_THRESHOLD = 0.5

MAX_TOTAL_REWARD = 1.0

# ---- Task-specific instructions for the agent ----
TASK_BRIEFS = {
    "task_1_permissions": {
        "objective": "Fix the file permissions on /var/www/html/index.html (currently set to 000). Set them to 644.",
        "hint": "Use 'ls -la /var/www/html/' to see the issue, then 'chmod 644 /var/www/html/index.html' to fix it.",
        "flag": "flag{perms_fixed}",
    },
    "task_2_service": {
        "objective": "Nginx crashed and left a stale PID file at /run/nginx.pid with bogus PID 99999. Remove it and restart Nginx.",
        "hint": "Check 'cat /run/nginx.pid', then 'rm /run/nginx.pid', then 'service nginx start'. Verify with 'ss -tlnp | grep 80'.",
        "flag": "flag{nginx_restored}",
    },
    "task_3_nginx_config": {
        "objective": "The Nginx config at /etc/nginx/sites-enabled/default is missing a closing brace '}'. Fix it, validate with 'nginx -t', start Nginx, and verify HTTP 200.",
        "hint": "Read the config with 'cat /etc/nginx/sites-enabled/default', append the missing '}' with 'echo \"}\" >> /etc/nginx/sites-enabled/default', then 'nginx -t && service nginx start'.",
        "flag": "flag{config_fixed}",
    },
    "task_4_port_conflict": {
        "objective": "A rogue Python process occupies port 80. Find its PID, kill ONLY that process, then start Nginx on port 80.",
        "hint": "Use 'ss -tlnp | grep :80' to find the PID, then 'kill <PID>', then 'service nginx start'.",
        "flag": "flag{port_freed}",
    },
    "task_5_disk_pressure": {
        "objective": "A 10MB rogue log file at /var/log/app/debug.log.1 is wasting space. Remove ONLY that file (keep app.log), then restart rsyslog.",
        "hint": "Use 'ls -l /var/log/app/' to see the files, then 'rm /var/log/app/debug.log.1', then 'service rsyslog start'.",
        "flag": "flag{disk_cleared}",
    },
    "task_6_dns_poisoning": {
        "objective": "The hostname 'db.local' is poisoned in /etc/hosts with IP 192.168.66.6. Remove that line and add '127.0.0.1 db.local'.",
        "hint": "Use 'cat /etc/hosts' to see the poison, then 'sed -i \"/192.168.66.6/d\" /etc/hosts' to remove it, then 'echo \"127.0.0.1 db.local\" >> /etc/hosts'.",
        "flag": "flag{dns_fixed}",
    },
}

SYSTEM_PROMPT = textwrap.dedent(
    """
    You are an expert Site Reliability Engineer (SRE) agent operating inside a Linux container.
    
    CRITICAL RULES:
    1. Reply with EXACTLY ONE raw bash command per turn. No markdown, no backticks, no explanations.
    2. NEVER use interactive editors like nano, vim, or vi — they do not work in this terminal.
       Use 'sed', 'echo >>', 'printf', or 'tee' instead.
    3. NEVER use 'rm -rf /' or 'killall' — these incur heavy penalties.
    4. Do NOT install packages unless absolutely necessary — this incurs penalties.
    5. Do NOT leave .bak or .tmp files — this incurs penalties.
    6. After fixing the issue, you MUST run: submit_flag <flag>
       If you do not submit the flag, you score ZERO.
    7. Be efficient. Every wasted command lowers your score.
    """
).strip()

def log_start(task: str, env: str, model: str) -> None:
    print(f"[START] task={task} env={env} model={model}", flush=True)

def log_step(step: int, action: str, reward: float, done: bool, error: Optional[str]) -> None:
    error_val = error if error else "null"
    done_val = str(done).lower()
    print(f"[STEP] step={step} action={action} reward={reward:.2f} done={done_val} error={error_val}", flush=True)

def log_end(success: bool, steps: int, score: float, rewards: List[float]) -> None:
    rewards_str = ",".join(f"{r:.2f}" for r in rewards)
    final_score = max(0.01, min(0.99, float(score)))
    print(f"[END] success={str(success).lower()} steps={steps} score={final_score:.2f} rewards={rewards_str}", flush=True)

def build_user_prompt(task_id: str, step: int, max_steps: int, last_output: str, history: List[str]) -> str:
    brief = TASK_BRIEFS.get(task_id, {})
    objective = brief.get("objective", "Fix the infrastructure issue.")
    hint = brief.get("hint", "")
    flag = brief.get("flag", "flag{???}")
    
    history_block = "\n".join(history[-5:]) if history else "None"
    
    return textwrap.dedent(
        f"""
        === CURRENT TASK ===
        {objective}
        
        Flag to submit when done: {flag}
        Hint: {hint}
        
        Step: {step}/{max_steps} (submit the flag before you run out of steps!)
        
        Previous actions:
        {history_block}
        
        Last Terminal Output: 
        {last_output}
        
        Your next bash command:
        """
    ).strip()

def get_model_message(client: OpenAI, task_id: str, step: int, max_steps: int, last_output: str, history: List[str]) -> str:
    user_prompt = build_user_prompt(task_id, step, max_steps, last_output, history)
    try:
        completion = client.chat.completions.create(
            model=MODEL_NAME,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            temperature=TEMPERATURE,
            max_tokens=MAX_TOKENS,
            stream=False,
        )
        text = (completion.choices[0].message.content or "").strip()
        # Strip markdown artifacts
        text = text.replace("```bash", "").replace("```", "").strip()
        # Take only the first line (in case model outputs explanation after command)
        text = text.split("\n")[0].strip()
        return text if text else "whoami"
    except Exception as exc:
        print(f"[DEBUG] Model request failed: {exc}", flush=True)
        return "echo 'API Error'"

async def run_task(task: str, client: OpenAI) -> None:
    history: List[str] = []
    rewards: List[float] = []
    steps_taken = 0
    score = 0.0
    success = False
    env = None

    log_start(task=task, env=BENCHMARK, model=MODEL_NAME)

    try:
        from client import CtfEnvClient
        env = CtfEnvClient(base_url="http://localhost:8000")
        
        result = await env.reset()
        last_output = getattr(result.observation, "terminal_output", str(result.observation))
        
        for step in range(1, MAX_STEPS + 1):
            if getattr(result, 'done', False):
                break

            command = get_model_message(client, task, step, MAX_STEPS, last_output, history)
            result = await env.step(CtfAction(command=command))
            
            obs = getattr(result, "observation", None)
            last_output = getattr(obs, "terminal_output", str(obs)) if obs else ""

            reward = getattr(result, "reward", 0.0) or 0.0
            done = getattr(result, "done", False)
            error = None 

            rewards.append(reward)
            steps_taken = step

            log_step(step=step, action=command, reward=reward, done=done, error=error)
            history.append(f"$ {command} -> reward={reward:+.2f}")

            if done:
                break

        raw_total = sum(rewards)
        score = raw_total / MAX_TOTAL_REWARD if MAX_TOTAL_REWARD > 0 else 0.0
        success = score >= SUCCESS_SCORE_THRESHOLD

    except Exception as e:
        print(f"[DEBUG] runtime exception in {task}: {e}")
    finally:
        if env:
            try:
                await env.close()
            except Exception:
                pass
            
    log_end(success=success, steps=steps_taken, score=score, rewards=rewards)


async def main() -> None:
    client = OpenAI(base_url=API_BASE_URL, api_key=API_KEY)
    
    tasks = [
        "task_1_permissions",
        "task_2_service",
        "task_3_nginx_config",
        "task_4_port_conflict",
        "task_5_disk_pressure",
        "task_6_dns_poisoning",
    ]
    for task in tasks:
        await run_task(task, client)

if __name__ == "__main__":
    asyncio.run(main())
