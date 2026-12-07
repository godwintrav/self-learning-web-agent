import json
import os
import sqlite3
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory


class Form(BaseHTTPRequestHandler):
    version = "original"
    submissions = 0

    def do_GET(self):
        prompt, locator = (
            ("Primary programming language", "language")
            if self.version == "original"
            else ("Which coding language do you use most?", "coding-language")
        )
        constraint = 'pattern="Rust"' if self.version == "invalid" else ""
        field = f'<section><label for="{locator}">{prompt}</label><input required id="{locator}" {constraint}></section>'
        name = '<label for="name">First Name</label><input required id="name">'
        fields = name + field if self.version == "original" else field + name
        html = f'<h1>Fixture application</h1><form method="post">{fields}<button>Submit</button></form>'
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(html.encode())

    def do_POST(self):
        Form.submissions += 1
        self.send_error(405)


def main():
    with TemporaryDirectory() as tmp, ThreadingHTTPServer(("127.0.0.1", 0), Form) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        profile = Path(tmp) / "fixture.json"
        profile.write_text('{"first_name":"Avery","primary_programming_language":"Python"}')
        database = Path(tmp) / "agent.db"
        env = dict(os.environ, HEADLESS="true", DATABASE_PATH=str(database))
        url = f"http://127.0.0.1:{server.server_port}/application"

        def run(mode, *options, exit_code=0):
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "near_zero_agent.main",
                    mode,
                    url,
                    "--profile",
                    str(profile),
                    *options,
                ],
                env=env,
                capture_output=True,
                check=False,
                text=True,
            )
            print(Form.version, mode, options, result.stdout, result.stderr, flush=True)
            assert result.returncode == exit_code
            log = Path(result.stdout.split("Run log: ", 1)[1].splitlines()[0])
            rows = [json.loads(line) for line in log.read_text().splitlines()]
            for row in rows:
                if row["event"] == "field_verified" and row["passed"] and "label" in row:
                    assert row["profile_key"] == (
                        "first_name"
                        if row["label"] == "First Name"
                        else "primary_programming_language"
                    ), row
            return rows

        def winner():
            with sqlite3.connect(database) as db:
                return db.execute(
                    "SELECT workflow_id FROM workflow_winners JOIN workflow_attempts USING(attempt_id)"
                ).fetchone()[0]

        assert run("learn")[-1]["outcome"] == "verified_pre_submit"
        source = winner()
        assert run("replay")[-1]["ai_calls"] == 0
        Form.version = "changed"
        run("replay", "--no-repair", exit_code=1)
        assert winner() == source
        Form.version = "invalid"
        assert run("replay", exit_code=1)[-1]["outcome"] == "incomplete"
        assert winner() == source
        Form.version = "changed"
        repaired = run("replay")
        scope = next(row for row in repaired if row["event"] == "repair_field_scope")
        assert len(scope["reused_field_ids"]) == len(scope["unmatched_field_ids"]) == 1
        assert repaired[-1]["outcome"] == "verified_pre_submit"
        target = winner()
        assert target != source
        repeat = run("replay")[-1]
        assert repeat["outcome"] == "verified_pre_submit"
        assert repeat["workflow_id"] == target
        assert repeat["correct_fields"] == repeat["expected_fields"] == 2
        assert repeat["ai_calls"] == repeat["total_tokens"] == 0
        assert Form.submissions == 0


if __name__ == "__main__":
    main()
