"""Harbor entry point. The client zip contains no simulator code or reference solutions."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from harbor.agents.base import BaseAgent
from harbor.agents.capabilities import AgentCapabilities

PACKAGE = Path(__file__).parent


def package(path):
    with ZipFile(path, "w") as out:
        for name in ("__init__", "session", "dental", "team", "rebook"):
            out.write(PACKAGE / f"{name}.py", f"booking/{name}.py")
        out.writestr("__main__.py", """import json, os
from pathlib import Path
from booking import run
print(json.dumps(run(os.environ["BOOKING_INSTRUCTION"], Path("/workspace"),
                     servers=json.loads(os.environ["BOOKING_SERVERS"])), indent=2))
""")


class BookingAgent(BaseAgent):
    capabilities = AgentCapabilities(mcp_servers=True)

    @staticmethod
    def name():
        return "booking-specialist"

    def version(self):
        return "0.1.0"

    async def setup(self, environment):
        with TemporaryDirectory() as tmp:
            archive = Path(tmp) / "booking.pyz"
            package(archive)
            await environment.upload_file(archive, "/tmp/booking.pyz")

    async def run(self, instruction, environment, context):
        servers = {s.name: s.url for s in self.mcp_servers if s.transport == "streamable-http"}
        result = await environment.exec(
            "python3 /tmp/booking.pyz", timeout_sec=120,
            env={"BOOKING_INSTRUCTION": instruction, "BOOKING_SERVERS": json.dumps(servers)},
        )
        self.logs_dir.mkdir(exist_ok=True, parents=True)
        if result.return_code:
            (self.logs_dir / "booking-error.txt").write_text(result.stderr or "No stderr")
            raise RuntimeError("Booking workflow failed. See booking-error.txt")
        (self.logs_dir / "booking.json").write_text(result.stdout)
