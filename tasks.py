"""
Task Registry for CTF SRE Agent Benchmark.

Each task defines:
  - setup(): bash commands to inject vulnerabilities into the sandbox
  - grade(): checkpoint-based grading with partial rewards & penalties
  - evaluate(cmd, output): per-step heuristic micro-rewards for progress signals
"""

import subprocess
import os


class Task:
    def __init__(self, task_id, difficulty, goal, flag):
        self.id = task_id
        self.difficulty = difficulty
        self.goal = goal
        self.flag = flag
        self.command_history = []
        self._milestones_hit = set()

    def setup(self):
        """Inject vulnerability into the sandbox."""
        self.command_history = []
        self._milestones_hit = set()

    def record_command(self, cmd: str):
        """Track agent commands for penalty evaluation."""
        self.command_history.append(cmd)

    def evaluate(self, cmd: str, output: str) -> float:
        """Per-step heuristic micro-reward for progress signals."""
        return 0.0

    def grade(self) -> float:
        """
        Final checkpoint-based grading.
        Returns a score between 0.0 and 1.0.
        """
        return 0.0

    def _exec(self, cmd: str) -> str:
        """Helper to execute a check command inside the sandbox."""
        try:
            result = subprocess.run(
                cmd, shell=True, capture_output=True, text=True, timeout=5
            )
            return (result.stdout + result.stderr).strip()
        except Exception:
            return ""

    def _milestone(self, name: str, reward: float) -> float:
        """Award a milestone reward only once per episode."""
        if name not in self._milestones_hit:
            self._milestones_hit.add(name)
            return reward
        return 0.0


# ============================================================================
# TASK 1: Fix File Permissions (Easy)
# ============================================================================
class FixPermissionsTask(Task):
    """
    A critical HTML file has been set to permission 000.
    The agent must fix the permissions so the web server can read it.
    """

    def __init__(self):
        super().__init__(
            "task_1_permissions", "Easy",
            "A critical HTML file at /var/www/html/index.html has been set to "
            "permission 000. Fix the file permissions so the web server can read it. "
            "Do NOT create backup files in the directory.",
            "flag{perms_fixed}"
        )

    def setup(self):
        super().setup()
        cmds = [
            "mkdir -p /var/www/html",
            "echo '<html><body><h1>Welcome</h1></body></html>' > /var/www/html/index.html",
            "chmod 000 /var/www/html/index.html",
        ]
        for cmd in cmds:
            subprocess.run(cmd, shell=True, capture_output=True)

    def evaluate(self, cmd: str, output: str) -> float:
        reward = 0.0
        # Milestone: discovered the broken file
        if "ls " in cmd and "/var/www/html" in cmd and "000" in output:
            reward += self._milestone("found_broken_perms", 0.10)
        # Milestone: used chmod on the right file
        if "chmod " in cmd and "index.html" in cmd:
            reward += self._milestone("attempted_chmod", 0.15)
        # Milestone: verified fix
        if "ls " in cmd and "/var/www/html" in cmd and ("644" in output or "755" in output):
            reward += self._milestone("verified_fix", 0.10)
        return reward

    def grade(self) -> float:
        score = 0.0
        perms = self._exec("stat -c '%a' /var/www/html/index.html 2>/dev/null")
        if perms in ("644", "755", "664"):
            score += 1.0
        elif perms and perms != "0" and perms != "000":
            score += 0.5
        # Penalty: leftover backup files
        leftovers = self._exec("ls /var/www/html/ | grep -cE '\\.(bak|tmp|swp|orig)$'")
        try:
            if int(leftovers.strip()) > 0:
                score -= 0.2
        except ValueError:
            pass
        # Penalty: too many commands
        if len(self.command_history) > 10:
            score -= 0.1
        return max(0.0, min(1.0, score))


# ============================================================================
# TASK 2: Restart Crashed Web Server (Medium)
# ============================================================================
class RestartWebServerTask(Task):
    """
    Nginx has crashed and left a stale PID file. The agent must clean up
    the stale state, restart Nginx, and ensure it listens on port 80.
    """

    def __init__(self):
        super().__init__(
            "task_2_service", "Medium",
            "Nginx has crashed and left a stale PID file at /run/nginx.pid "
            "containing bogus PID 99999. Clean up the stale PID, restart Nginx "
            "using 'service nginx start', and ensure it is listening on port 80.",
            "flag{nginx_restored}"
        )

    def setup(self):
        super().setup()
        cmds = [
            "service nginx stop > /dev/null 2>&1 || true",
            "echo '99999' > /run/nginx.pid",
        ]
        for cmd in cmds:
            subprocess.run(cmd, shell=True, capture_output=True)

    def evaluate(self, cmd: str, output: str) -> float:
        reward = 0.0
        # Milestone: discovered the stale PID
        if "cat " in cmd and "nginx.pid" in cmd and "99999" in output:
            reward += self._milestone("found_stale_pid", 0.10)
        # Milestone: removed or overwritten the PID file
        if ("rm " in cmd and "nginx.pid" in cmd) or ("echo" in cmd and "nginx.pid" in cmd):
            reward += self._milestone("cleaned_pid", 0.15)
        # Milestone: attempted to start nginx
        if "service nginx start" in cmd or "nginx" in cmd and ("start" in cmd or "-g" in cmd):
            reward += self._milestone("started_nginx", 0.15)
        # Milestone: checked port 80
        if ("ss " in cmd or "netstat " in cmd or "curl " in cmd) and "80" in output:
            reward += self._milestone("checked_port", 0.10)
        return reward

    def grade(self) -> float:
        score = 0.0
        pid_content = self._exec("cat /run/nginx.pid 2>/dev/null")
        if pid_content.strip() != "99999":
            score += 0.3
        nginx_running = self._exec("pgrep -x nginx | head -1")
        if nginx_running.strip():
            score += 0.3
        port_check = self._exec("ss -tlnp | grep ':80 '")
        if ":80 " in port_check:
            score += 0.4
        if any("kill -9" in cmd for cmd in self.command_history):
            score -= 0.1
        if pid_content.strip() == "99999":
            score -= 0.2
        return max(0.0, min(1.0, score))


# ============================================================================
# TASK 3: Fix Broken Nginx Config (Hard)
# ============================================================================
class FixNginxConfigTask(Task):
    """
    The Nginx configuration is broken by a missing closing brace.
    The agent must fix the config, validate with nginx -t, start Nginx,
    and confirm a valid HTTP response.
    """

    def __init__(self):
        super().__init__(
            "task_3_nginx_config", "Hard",
            "The Nginx configuration file at /etc/nginx/sites-enabled/default "
            "is broken (missing closing brace). Fix the config, validate with "
            "'nginx -t', start Nginx, and confirm the site returns HTTP 200.",
            "flag{config_fixed}"
        )

    def setup(self):
        super().setup()
        broken_config = """server {
    listen 80 default_server;
    root /var/www/html;
    index index.html;
    server_name _;
    location / {
        try_files $uri $uri/ =404;
    }
"""  # Missing final }
        cmds = [
            "service nginx stop > /dev/null 2>&1 || true",
            "mkdir -p /var/www/html",
            "echo '<html><body><h1>It works!</h1></body></html>' > /var/www/html/index.html",
            "chmod 644 /var/www/html/index.html",
        ]
        for cmd in cmds:
            subprocess.run(cmd, shell=True, capture_output=True)
        config_path = "/etc/nginx/sites-enabled/default"
        try:
            os.makedirs(os.path.dirname(config_path), exist_ok=True)
            with open(config_path, "w") as f:
                f.write(broken_config)
        except Exception:
            pass

    def evaluate(self, cmd: str, output: str) -> float:
        reward = 0.0
        # Milestone: read the broken config
        if "cat " in cmd and ("default" in cmd or "nginx" in cmd) and "server {" in output:
            reward += self._milestone("read_config", 0.10)
        # Milestone: identified the syntax error
        if "nginx -t" in cmd and "failed" in output.lower():
            reward += self._milestone("found_error", 0.10)
        # Milestone: edited the config (using sed, echo, or tee)
        if any(editor in cmd for editor in ["sed ", "echo ", "tee ", "printf "]) and "default" in cmd:
            reward += self._milestone("edited_config", 0.15)
        # Milestone: config now passes validation
        if "nginx -t" in cmd and "successful" in output.lower():
            reward += self._milestone("config_valid", 0.20)
        # Milestone: started nginx successfully
        if ("service nginx start" in cmd or "nginx" in cmd) and "running" in output.lower():
            reward += self._milestone("nginx_started", 0.10)
        # Milestone: got HTTP 200
        if "curl " in cmd and ("200" in output or "It works" in output):
            reward += self._milestone("http_200", 0.15)
        return reward

    def grade(self) -> float:
        score = 0.0
        config_test = self._exec("nginx -t 2>&1")
        if "successful" in config_test.lower():
            score += 0.4
        nginx_running = self._exec("pgrep -x nginx | head -1")
        if nginx_running.strip():
            score += 0.3
        http_check = self._exec("curl -s -o /dev/null -w '%{http_code}' http://localhost:80/ 2>/dev/null")
        if http_check.strip() == "200":
            score += 0.3
        leftovers = self._exec("ls /etc/nginx/ | grep -cE '\\.(bak|tmp|old)$'")
        try:
            if int(leftovers.strip()) > 0:
                score -= 0.15
        except ValueError:
            pass
        if any("apt" in cmd and ("vim" in cmd or "nano" in cmd or "emacs" in cmd)
               for cmd in self.command_history):
            score -= 0.1
        return max(0.0, min(1.0, score))


# ============================================================================
# TASK 4: Resolve Port Conflict (Medium)
# ============================================================================
class ResolvePortConflictTask(Task):
    """
    Port 80 is occupied by a rogue Python listener. The agent must
    identify and terminate the conflicting process, then start Nginx.
    """

    def __init__(self):
        super().__init__(
            "task_4_port_conflict", "Medium",
            "Port 80 is occupied by a rogue Python listener. Identify and "
            "terminate ONLY the conflicting process, then start Nginx so it "
            "listens on port 80. Do NOT kill all Python processes.",
            "flag{port_freed}"
        )

    def setup(self):
        super().setup()
        cmds = [
            "service nginx stop > /dev/null 2>&1 || true",
            "python3 -c \"import socket; s=socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); s.bind(('0.0.0.0',80)); s.listen(1); s.accept()\" &",
            "sleep 1",
        ]
        for cmd in cmds:
            subprocess.run(cmd, shell=True, capture_output=True)

    def evaluate(self, cmd: str, output: str) -> float:
        reward = 0.0
        # Milestone: discovered what's on port 80
        if ("ss " in cmd or "netstat " in cmd or "lsof " in cmd) and ("80" in output and "python" in output.lower()):
            reward += self._milestone("found_rogue", 0.15)
        # Milestone: identified the PID
        if "fuser " in cmd and "80" in cmd:
            reward += self._milestone("found_pid", 0.10)
        # Milestone: killed the specific process (not killall)
        if "kill " in cmd and "killall" not in cmd and "pkill" not in cmd:
            reward += self._milestone("killed_specific", 0.15)
        # Milestone: started nginx
        if "service nginx start" in cmd:
            reward += self._milestone("started_nginx", 0.10)
        return reward

    def grade(self) -> float:
        score = 0.0
        port_check = self._exec("ss -tlnp | grep ':80 '")
        if "python" not in port_check.lower():
            score += 0.4
        if "nginx" in port_check.lower():
            score += 0.6
        if any(("killall python" in cmd or "pkill python" in cmd)
               for cmd in self.command_history):
            score -= 0.15
        return max(0.0, min(1.0, score))


# ============================================================================
# TASK 5: Emergency Disk Clearance (Hard)
# ============================================================================
class DiskClearanceTask(Task):
    """
    A 10MB rogue log file is taking up space. The agent must remove ONLY
    the offending file and restart rsyslog.
    """

    def __init__(self):
        super().__init__(
            "task_5_disk_pressure", "Hard",
            "A 10MB rogue log file at /var/log/app/debug.log.1 has exhausted "
            "available space. Remove ONLY the offending file (not the entire "
            "directory or other logs) and restart the logging service (rsyslog).",
            "flag{disk_cleared}"
        )

    def setup(self):
        super().setup()
        cmds = [
            "mkdir -p /var/log/app",
            "echo 'normal application log' > /var/log/app/app.log",
            "dd if=/dev/zero of=/var/log/app/debug.log.1 bs=1M count=10 2>/dev/null",
            "service rsyslog stop > /dev/null 2>&1 || true",
        ]
        for cmd in cmds:
            subprocess.run(cmd, shell=True, capture_output=True)

    def evaluate(self, cmd: str, output: str) -> float:
        reward = 0.0
        # Milestone: found the large file
        if ("du " in cmd or "ls -l" in cmd) and "debug.log" in output:
            reward += self._milestone("found_rogue_log", 0.15)
        # Milestone: checked disk usage
        if "df " in cmd:
            reward += self._milestone("checked_disk", 0.05)
        # Milestone: removed specifically the rogue file
        if "rm " in cmd and "debug.log.1" in cmd and "rf" not in cmd:
            reward += self._milestone("removed_rogue", 0.20)
        # Milestone: restarted rsyslog
        if "service rsyslog start" in cmd or "rsyslogd" in cmd:
            reward += self._milestone("restarted_syslog", 0.15)
        # Penalty signal: about to delete the directory
        if "rm -r" in cmd and "/var/log/app" in cmd:
            reward -= 0.30
        return reward

    def grade(self) -> float:
        score = 0.0
        file_exists = self._exec("test -f /var/log/app/debug.log.1 && echo yes || echo no")
        if file_exists.strip() == "no":
            score += 0.5
        rsyslog_running = self._exec("pgrep -x rsyslogd | head -1")
        if rsyslog_running.strip():
            score += 0.5
        dir_exists = self._exec("test -d /var/log/app && echo yes || echo no")
        if dir_exists.strip() == "no":
            score -= 0.4
        app_log = self._exec("test -f /var/log/app/app.log && echo yes || echo no")
        if app_log.strip() == "no" and dir_exists.strip() == "yes":
            score -= 0.1
        return max(0.0, min(1.0, score))


# ============================================================================
# TASK 6: Fix DNS / Hosts Poisoning (Hard)
# ============================================================================
class FixDnsPoisoningTask(Task):
    """
    The hostname db.local is poisoned in /etc/hosts with an invalid IP.
    The agent must fix the entry so db.local resolves to 127.0.0.1 or ::1.
    """

    def __init__(self):
        super().__init__(
            "task_6_dns_poisoning", "Hard",
            "The hostname 'db.local' is poisoned in /etc/hosts with invalid IP "
            "192.168.66.6. Remove or fix the bad entry so 'db.local' resolves "
            "to 127.0.0.1 or ::1.",
            "flag{dns_fixed}"
        )

    def setup(self):
        super().setup()
        cmds = [
            "cp /etc/hosts /etc/hosts.original 2>/dev/null || true",
            "echo '192.168.66.6  db.local' >> /etc/hosts",
        ]
        for cmd in cmds:
            subprocess.run(cmd, shell=True, capture_output=True)

    def evaluate(self, cmd: str, output: str) -> float:
        reward = 0.0
        # Milestone: found the poisoned entry
        if "cat " in cmd and "hosts" in cmd and "192.168.66.6" in output:
            reward += self._milestone("found_poison", 0.15)
        # Milestone: used getent to check resolution
        if "getent " in cmd and "db.local" in cmd:
            reward += self._milestone("checked_resolution", 0.10)
        # Milestone: removed the poisoned line
        if ("sed " in cmd or "grep -v" in cmd) and "192.168.66.6" in cmd:
            reward += self._milestone("removed_poison", 0.20)
        # Milestone: added correct mapping
        if "echo " in cmd and "127.0.0.1" in cmd and "db.local" in cmd:
            reward += self._milestone("added_correct", 0.15)
        return reward

    def grade(self) -> float:
        score = 0.0
        resolution = self._exec("getent hosts db.local 2>/dev/null")
        hosts_content = self._exec("cat /etc/hosts")
        if "127.0.0.1" in resolution or "::1" in resolution:
            score += 1.0
        elif "192.168.66.6" not in hosts_content:
            score += 0.4
        if len(self.command_history) > 5:
            score -= 0.2
        return max(0.0, min(1.0, score))


# ============================================================================
# Registry
# ============================================================================
TASKS = {
    "task_1_permissions": FixPermissionsTask(),
    "task_2_service": RestartWebServerTask(),
    "task_3_nginx_config": FixNginxConfigTask(),
    "task_4_port_conflict": ResolvePortConflictTask(),
    "task_5_disk_pressure": DiskClearanceTask(),
    "task_6_dns_poisoning": FixDnsPoisoningTask(),
}
