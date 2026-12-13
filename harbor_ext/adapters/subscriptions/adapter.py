"""Harbor comparison. Both configurations run the same code except for the owner check."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from harbor.agents.base import BaseAgent
from harbor.agents.capabilities import AgentCapabilities


def package(path):
    root = Path(__file__).resolve().parent.parent
    with ZipFile(path, "w") as out:
        for name in ("booking/session.py", "subscriptions/__init__.py", "subscriptions/portal.py"):
            out.write(root / name, "client/" + name)
        for name in ("client", "client/booking"):
            out.writestr(name + "/__init__.py", "")
        out.writestr("__main__.py", """import json, os
from pathlib import Path
from client.subscriptions import run
result = run(os.environ['INSTRUCTION'], Path('/workspace'),
             servers=json.loads(os.environ['SERVERS']), ask_owner=os.environ['ASK_OWNER'] == '1')
print(json.dumps(result, indent=2))
""")


class Guard(BaseAgent):
    capabilities = AgentCapabilities(mcp_servers=True)
    ask_owner = True

    @classmethod
    def name(cls):
        return "subscription-guard" if cls.ask_owner else "subscription-activity"

    def version(self):
        return "0.1.0"

    async def setup(self, environment):
        with TemporaryDirectory() as tmp:
            archive = Path(tmp) / "subscription.pyz"
            package(archive)
            await environment.upload_file(archive, "/tmp/subscription.pyz")

    async def run(self, instruction, environment, context):
        servers = {s.name: s.url for s in self.mcp_servers if s.transport == "streamable-http"}
        result = await environment.exec("python3 /tmp/subscription.pyz", timeout_sec=120, env={
            "INSTRUCTION": instruction, "SERVERS": json.dumps(servers), "ASK_OWNER": str(int(self.ask_owner)),
        })
        if result.return_code:
            raise RuntimeError("Subscription trial failed before producing a verified report")
        self.logs_dir.mkdir(exist_ok=True, parents=True)
        (self.logs_dir / "subscription.json").write_text(result.stdout)


class ActivityOnly(Guard):
    """Ablation for synthetic experiments only. Ignores the user's future commitments."""
    ask_owner = False
